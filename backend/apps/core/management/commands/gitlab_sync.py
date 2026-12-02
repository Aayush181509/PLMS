"""Reconcile GitLab with PLMS: create missing repositories, fix members, block leavers.

Safe to run any time (idempotent). Production: run from cron every 15 minutes:
  */15 * * * * cd /srv/plms && docker compose exec -T backend python manage.py gitlab_sync
"""
from django.core.management.base import BaseCommand

from apps.auth.models import Identity
from apps.core import models
from apps.core.gitlab_client import is_configured
from apps.core.gitlab_users import ensure_gitlab_user, is_identity_active
from apps.core.repo_service import provision, sync_members


class Command(BaseCommand):
    help = "Create missing GitLab repositories, sync members, block inactive users."

    def handle(self, *args, **options):
        if not is_configured():
            self.stdout.write("gitlab_sync: GitLab not configured (GITLAB_SYNC_TOKEN empty); nothing to do")
            return
        created = failed = synced = blocked = 0
        projects = models.Project.objects.select_related("org", "classroom", "owner")
        for project in projects:
            if project.gitlab_project_id:
                sync_members(project)
                synced += 1
                continue
            provision(project)
            if project.repo_status == models.RepoStatus.READY:
                created += 1
            else:
                failed += 1
        for identity in Identity.objects.exclude(gitlab_user_id=None):
            if not is_identity_active(identity):
                ensure_gitlab_user(identity)  # blocks the account
                blocked += 1
        self.stdout.write(
            f"gitlab_sync: repos created={created} failed={failed} synced={synced}, users blocked={blocked}"
        )
