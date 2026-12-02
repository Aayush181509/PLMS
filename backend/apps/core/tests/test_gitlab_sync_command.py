import io
import uuid
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.auth.models import Identity
from apps.core import models
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


@override_settings(GITLAB_SYNC_TOKEN="t")
class GitLabSyncCommandTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        org = models.Organization.objects.create(name="K", slug="kings", is_verified=True, firestore_id="o")
        self.faculty = Identity.objects.create(email="f@kings.edu.np", name="F", role="faculty", org_id="kings")
        self.project = models.Project.objects.create(
            org=org, owner=self.faculty, title="Old", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
            repo_status=models.RepoStatus.FAILED)

    def test_provisions_failed_repos_and_blocks_inactive_users(self):
        gone = Identity.objects.create(email="g@kings.edu.np", name="G", role="student",
                                       org_id="kings", is_active=False)
        user = self.fake.create_user(gone.email, "g", "G")
        gone.gitlab_user_id = user.id
        gone.save()
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        self.assertEqual(self.fake.users[user.id].state, "blocked")
        self.assertIn("repos created=1", out.getvalue())

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_not_configured(self):
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.assertIn("not configured", out.getvalue())
