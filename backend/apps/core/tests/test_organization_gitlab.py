"""Organization delete / revoke / reinstate keep GitLab in step with PLMS."""
import uuid
from unittest.mock import patch

from django.test import Client, TestCase, override_settings

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models
from apps.core.gitlab_client import REPORTER
from apps.core.repo_service import provision
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _identity(role, org="kings", **kw):
    data = {"email": f"{role}{uuid.uuid4().hex[:6]}@kings.edu.np", "name": role.title(), "role": role,
            "org_id": org, "is_active": True, "account_status": "ACTIVE", "email_verified": True}
    data.update(kw)
    return Identity.objects.create(**data)


@override_settings(GITLAB_SYNC_TOKEN="t", RATE_LIMIT_ENABLED=False)
class OrganizationGitLabTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        self.org = models.Organization.objects.create(
            name="Kings", slug="kings", is_verified=True, firestore_id=str(uuid.uuid4()))
        self.admin = _identity("admin", org=None)
        session = Session.objects.create(identity=self.admin, expires_at=session_expiry())
        token, _ = create_access_token(self.admin, session.id)
        self.headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        self.org_admin = _identity("organization")
        self.faculty = _identity("faculty")
        self.student = _identity("student")
        self.project = models.Project.objects.create(
            org=self.org, owner=self.faculty, title="Lib", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()))
        with self.captureOnCommitCallbacks(execute=True):
            models.ProjectMember.objects.create(project=self.project, member=self.student, joined_at="2026-01-01")
        provision(self.project)
        self.project.refresh_from_db()
        for i in (self.org_admin, self.faculty, self.student):
            i.refresh_from_db()
        self.gl_id = self.project.gitlab_project_id

    def _members(self):
        return self.fake.members[self.gl_id]

    # Finding 2: hard delete
    def test_delete_blocks_members_and_archives_repositories(self):
        self.assertEqual(self._members()[self.org_admin.gitlab_user_id], REPORTER)
        resp = Client().delete(f"/api/core/organizations/{self.org.slug}", **self.headers)
        self.assertEqual(resp.status_code, 200, resp.content)
        for i in (self.org_admin, self.faculty, self.student):
            self.assertEqual(self.fake.users[i.gitlab_user_id].state, "blocked")
        self.assertEqual(self._members(), {FakeGitLabClient.BOT_ID: 50})  # every PLMS person removed
        self.assertTrue(self.fake.projects[self.gl_id].get("archived"))
        self.assertFalse(Identity.objects.filter(org_id="kings").exists())
        self.assertFalse(models.Organization.objects.filter(pk=self.org.pk).exists())

    def test_delete_refused_while_gitlab_down(self):
        self.fake.down = True
        resp = Client().delete(f"/api/core/organizations/{self.org.slug}", **self.headers)
        self.assertEqual(resp.status_code, 503)
        self.assertTrue(models.Organization.objects.filter(pk=self.org.pk).exists())
        self.assertEqual(Identity.objects.filter(org_id="kings").count(), 3)
        self.assertTrue(models.Project.objects.filter(pk=self.project.pk).exists())
        self.assertFalse(self.fake.projects[self.gl_id].get("archived"))

    # Finding 3: revoke / reinstate
    def _verify(self, verified):
        with self.captureOnCommitCallbacks(execute=True):
            resp = Client().put(f"/api/core/organizations/{self.org.slug}/verify",
                                data={"verified": verified}, content_type="application/json", **self.headers)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.org_admin.refresh_from_db()

    def test_revoke_blocks_org_admin_and_removes_repo_access(self):
        self._verify(False)
        self.assertFalse(self.org_admin.is_active)
        self.assertEqual(self.fake.users[self.org_admin.gitlab_user_id].state, "blocked")
        self.assertNotIn(self.org_admin.gitlab_user_id, self._members())

    def test_reinstate_unblocks_org_admin_and_restores_repo_access(self):
        self._verify(False)
        self._verify(True)
        self.assertTrue(self.org_admin.is_active)
        self.assertEqual(self.fake.users[self.org_admin.gitlab_user_id].state, "active")
        self.assertEqual(self._members()[self.org_admin.gitlab_user_id], REPORTER)
