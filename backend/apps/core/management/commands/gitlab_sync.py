"""Reconcile GitLab with PLMS: create missing repositories, fix members, block leavers.

Safe to run any time (idempotent). Production: run from cron every 15 minutes
(cron's PATH usually lacks docker, hence the explicit PATH):
  */15 * * * * cd $HOME/PLMS && /usr/bin/env PATH=/usr/local/bin:/usr/bin:/bin docker compose exec -T backend python manage.py gitlab_sync >> $HOME/plms-gitlab-sync.log 2>&1
"""
import logging

from django.core.management.base import BaseCommand

from apps.auth.models import Identity
from apps.core import models
from apps.core import gitlab_users
from apps.core.gitlab_client import is_configured
from apps.core.gitlab_users import block_gitlab_user, is_identity_active
from apps.core.repo_service import provision, sync_members

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Create missing GitLab repositories, sync members, block inactive users."

    def handle(self, *args, **options):
        if not is_configured():
            self.stdout.write("gitlab_sync: GitLab not configured (GITLAB_SYNC_TOKEN empty); nothing to do")
            return
        created = failed = synced = blocked = 0
        projects = models.Project.objects.select_related("org", "classroom", "owner")
        for project in projects:
            try:
                if project.gitlab_project_id:
                    sync_members(project, ensure_users=True)
                    synced += 1
                    continue
                provision(project, ensure_users=True)
                if project.repo_status == models.RepoStatus.READY:
                    created += 1
                else:
                    failed += 1
            except Exception:
                logger.exception("gitlab_sync failed for project %s", project.pk)
                failed += 1
        client = gitlab_users.get_client()
        for identity in Identity.objects.exclude(gitlab_user_id=None):
            if is_identity_active(identity):
                continue
            try:
                user = client.find_user_by_id(identity.gitlab_user_id)
                if user is not None and user.state in ("active", "deactivated"):
                    block_gitlab_user(identity)
                    blocked += 1
            except Exception:
                logger.exception("gitlab_sync failed to block identity %s", identity.pk)
        self.stdout.write(
            f"gitlab_sync: repos created={created} failed={failed} synced={synced}, users blocked={blocked}"
        )
