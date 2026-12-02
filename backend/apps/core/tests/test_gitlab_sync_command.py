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
        self.faculty = Identity.objects.create(email="f@kings.edu.np", name="F", role="faculty", org_id="kings",
                                               email_verified=True)
        self.project = models.Project.objects.create(
            org=org, owner=self.faculty, title="Old", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
            repo_status=models.RepoStatus.FAILED)

    def test_provisions_failed_repos_and_blocks_inactive_users(self):
        gone = Identity.objects.create(email="g@kings.edu.np", name="G", role="student",
                                       org_id="kings", is_active=False, email_verified=True)
        user = self.fake.create_user(gone.email, "g", "G")
        gone.gitlab_user_id = user.id
        gone.save()
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        self.assertEqual(self.fake.users[user.id].state, "blocked")
        self.assertIn("repos created=1", out.getvalue())
        self.assertIn("users blocked=1", out.getvalue())
        self.faculty.refresh_from_db()
        members = self.fake.members[self.project.gitlab_project_id]
        self.assertEqual(members[self.faculty.gitlab_user_id], 40)
        # Second run is a no-op for users and counts the repo as synced.
        out2 = io.StringIO()
        call_command("gitlab_sync", stdout=out2)
        self.assertIn("users blocked=0", out2.getvalue())
        self.assertIn("synced=1", out2.getvalue())

    def test_inactive_identity_with_missing_gitlab_user_is_not_recreated(self):
        gone = Identity.objects.create(email="h@kings.edu.np", name="H", role="student",
                                       org_id="kings", is_active=False, gitlab_user_id=99999,
                                       email_verified=True)
        before = len(self.fake.users)
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.assertEqual(len(self.fake.users), before + self._created_for_faculty())
        self.assertIn("users blocked=0", out.getvalue())
        gone.refresh_from_db()
        self.assertEqual(gone.gitlab_user_id, 99999)

    def test_deactivated_gitlab_account_of_leaver_is_blocked(self):
        gone = Identity.objects.create(email="d@kings.edu.np", name="D", role="student",
                                       org_id="kings", is_active=False, email_verified=True)
        user = self.fake.create_user(gone.email, "d", "D")
        user.state = "deactivated"
        gone.gitlab_user_id = user.id
        gone.save()
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.assertEqual(self.fake.users[user.id].state, "blocked")
        self.assertIn("users blocked=1", out.getvalue())

    def _created_for_faculty(self):
        # Provisioning the project creates the faculty owner's account.
        return 1

    def test_one_project_failing_does_not_stop_others(self):
        other = models.Project.objects.create(
            org=self.project.org, owner=self.faculty, title="Other", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
            repo_status=models.RepoStatus.FAILED)
        from apps.core.repo_service import provision as real_provision

        def flaky(project, **kw):
            if project.pk == self.project.pk:
                raise RuntimeError("boom")
            return real_provision(project, **kw)

        out = io.StringIO()
        with patch("apps.core.management.commands.gitlab_sync.provision", side_effect=flaky):
            call_command("gitlab_sync", stdout=out)
        other.refresh_from_db()
        self.assertEqual(other.repo_status, models.RepoStatus.READY)
        self.assertIn("created=1 failed=1", out.getvalue())

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_not_configured(self):
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.assertIn("not configured", out.getvalue())

    def test_leaver_linked_to_admin_account_is_not_blocked(self):
        gone = Identity.objects.create(email="x@kings.edu.np", name="X", role="student",
                                       org_id="kings", is_active=False, email_verified=True)
        admin = self.fake.create_user("root@plms.invalid", "root", "Root",
                                      provider="openid_connect", extern_uid=str(gone.id))
        admin.is_admin = True
        gone.gitlab_user_id = admin.id
        gone.save()
        call_command("gitlab_sync", stdout=io.StringIO())
        self.assertEqual(self.fake.users[admin.id].state, "active")
        self.assertNotIn("revoke_all_personal_access_tokens", self.fake.calls)
        gone.refresh_from_db()
        self.assertEqual(gone.gitlab_sync_status, "conflict")
        self.assertIsNone(gone.gitlab_user_id)
