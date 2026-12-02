"""Repository member sync: one deferred sync per project per transaction, fail fast."""
import uuid
from unittest.mock import patch

from django.db import transaction
from django.test import Client, TestCase, override_settings

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models
from apps.core.gitlab_client import DEVELOPER, GitLabClient
from apps.core.repo_service import provision, sync_members
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _identity(role, org="kings", **kw):
    data = {"email": f"{role}{uuid.uuid4().hex[:6]}@kings.edu.np", "name": role.title(), "role": role,
            "org_id": org, "is_active": True, "account_status": "ACTIVE", "email_verified": True}
    data.update(kw)
    return Identity.objects.create(**data)


@override_settings(GITLAB_SYNC_TOKEN="t", GITLAB_GROUP_ID="100", RATE_LIMIT_ENABLED=False)
class RepoSyncSchedulingTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client",
                       "apps.core.gitlab_client.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        self.org = models.Organization.objects.create(
            name="Kings", slug="kings", is_verified=True, firestore_id=str(uuid.uuid4()))
        self.faculty = _identity("faculty")
        self.project = models.Project.objects.create(
            org=self.org, owner=self.faculty, title="Lib", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()))
        provision(self.project)
        self.project.refresh_from_db()
        self.students = [_identity("student") for _ in range(3)]
        self.fake.calls.clear()

    def _syncs(self):
        return self.fake.calls.count("list_members")

    def test_many_changes_in_one_transaction_sync_once_after_commit(self):
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                for s in self.students:
                    models.ProjectMember.objects.create(project=self.project, member=s, joined_at="2026-01-01")
                models.ProjectMentor.objects.create(project=self.project, mentor=_identity("mentor"))
                self.assertEqual(self._syncs(), 0)  # nothing inside the transaction
        self.assertEqual(self._syncs(), 1)
        members = self.fake.members[self.project.gitlab_project_id]
        for s in self.students:
            s.refresh_from_db()
            self.assertEqual(members[s.gitlab_user_id], DEVELOPER)

    def test_rolled_back_transaction_does_not_block_later_syncs(self):
        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    models.ProjectMember.objects.create(
                        project=self.project, member=self.students[0], joined_at="2026-01-01")
                    raise RuntimeError("rollback")
            except RuntimeError:
                pass
            models.ProjectMember.objects.create(
                project=self.project, member=self.students[1], joined_at="2026-01-01")
        self.assertEqual(self._syncs(), 1)

    def test_add_member_endpoint_syncs_exactly_once(self):
        session = Session.objects.create(identity=self.faculty, expires_at=session_expiry())
        token, _ = create_access_token(self.faculty, session.id)
        with self.captureOnCommitCallbacks(execute=True):
            resp = Client().post(
                f"/api/core/projects/{self.project.id}/members",
                data={"member_id": str(self.students[0].id), "role": "Student"},
                content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self._syncs(), 1)

    def test_deleting_project_does_not_sync_its_members(self):
        for s in self.students:
            models.ProjectMember.objects.create(project=self.project, member=s, joined_at="2026-01-01")
        self.fake.calls.clear()
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                models.ProjectMember.objects.filter(project=self.project).delete()
                models.ProjectMentor.objects.filter(project=self.project).delete()
                self.project.delete()
        self.assertEqual(self._syncs(), 0)

    def test_delete_project_endpoint_removes_people_then_archives(self):
        with self.captureOnCommitCallbacks(execute=True):
            for st in self.students:
                models.ProjectMember.objects.create(project=self.project, member=st, joined_at="2026-01-01")
        gl_id = self.project.gitlab_project_id
        self.assertGreater(len(self.fake.members[gl_id]), 1)
        admin = _identity("admin", org=None)
        session = Session.objects.create(identity=admin, expires_at=session_expiry())
        token, _ = create_access_token(admin, session.id)
        with self.captureOnCommitCallbacks(execute=True):
            resp = Client().delete(f"/api/core/projects/{self.project.id}",
                                   HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self.fake.members[gl_id], {FakeGitLabClient.BOT_ID: 50})
        self.assertTrue(self.fake.projects[gl_id].get("archived"))
        self.assertFalse(models.Project.objects.filter(pk=self.project.pk).exists())

    def test_request_path_uses_stored_account_ids(self):
        sync_members(self.project)
        self.assertNotIn("find_user_by_id", self.fake.calls)
        self.fake.calls.clear()
        sync_members(self.project, ensure_users=True)
        self.assertIn("find_user_by_id", self.fake.calls)

    def test_request_path_still_creates_missing_accounts(self):
        with self.captureOnCommitCallbacks(execute=True):
            models.ProjectMember.objects.create(project=self.project, member=self.students[0], joined_at="2026-01-01")
        self.students[0].refresh_from_db()
        self.assertIsNotNone(self.students[0].gitlab_user_id)

    def test_request_path_never_touches_the_bot_account(self):
        # A link made by older code points a PLMS identity at plms-bot itself.
        s = self.students[0]
        s.gitlab_user_id = FakeGitLabClient.BOT_ID
        s.save()
        models.ProjectMember.objects.create(project=self.project, member=s, joined_at="2026-01-01",
                                            repo_access=models.RepoAccessLevel.READ)
        self.fake.calls.clear()
        sync_members(self.project)
        self.assertEqual(self.fake.members[self.project.gitlab_project_id][FakeGitLabClient.BOT_ID], 50)
        models.ProjectMember.objects.filter(member=s).delete()
        sync_members(self.project)
        self.assertEqual(self.fake.members[self.project.gitlab_project_id][FakeGitLabClient.BOT_ID], 50)

    def test_archive_never_removes_the_bot_account(self):
        from apps.core.repo_service import archive_repo
        _identity("student", gitlab_user_id=FakeGitLabClient.BOT_ID)  # stale link to plms-bot
        archive_repo(self.project)
        self.assertEqual(self.fake.members[self.project.gitlab_project_id], {FakeGitLabClient.BOT_ID: 50})
        self.assertTrue(self.fake.projects[self.project.gitlab_project_id].get("archived"))

    def test_network_error_aborts_sync_after_first_call(self):
        for s in self.students:
            models.ProjectMember.objects.create(project=self.project, member=s, joined_at="2026-01-01")
        self.fake.calls.clear()
        self.fake.down = True
        sync_members(self.project, ensure_users=True)  # must not raise
        self.assertEqual(len(self.fake.calls), 1)

    def test_network_error_while_creating_accounts_aborts(self):
        for s in self.students:
            models.ProjectMember.objects.create(project=self.project, member=s, joined_at="2026-01-01")
        self.fake.calls.clear()
        real_list = self.fake.list_members

        def list_then_down(project_id):
            out = real_list(project_id)
            self.fake.down = True
            return out

        with patch.object(self.fake, "list_members", side_effect=list_then_down):
            sync_members(self.project)
        # list_members, then one failed account lookup, then stop.
        self.assertEqual(len(self.fake.calls), 2)


@override_settings(GITLAB_URL="http://gitlab", GITLAB_SYNC_TOKEN="t")
class ClientTimeoutTest(TestCase):
    def test_connect_timeout_is_short(self):
        self.assertEqual(GitLabClient().timeout, (3, 15))


@override_settings(GITLAB_SYNC_TOKEN="t", GITLAB_GROUP_ID="100", RATE_LIMIT_ENABLED=False)
class IdentityChangeResyncTest(TestCase):
    """PUT /api/auth/users/{id} changes to role, org or isActive update repo members."""

    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        self.org = models.Organization.objects.create(
            name="Kings", slug="kings", is_verified=True, firestore_id=str(uuid.uuid4()))
        models.Organization.objects.create(
            name="Other", slug="other", is_verified=True, firestore_id=str(uuid.uuid4()))
        self.other_org = models.Organization.objects.get(slug="other")
        self.admin = _identity("admin", org=None)
        session = Session.objects.create(identity=self.admin, expires_at=session_expiry())
        token, _ = create_access_token(self.admin, session.id)
        self.headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        self.faculty = _identity("faculty")
        self.student = _identity("student")
        self.project = models.Project.objects.create(
            org=self.org, owner=self.faculty, title="Lib", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()))
        self.other_project = models.Project.objects.create(
            org=self.other_org, owner=_identity("faculty", org="other"), title="Far", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()))
        with self.captureOnCommitCallbacks(execute=True):
            models.ProjectMember.objects.create(project=self.project, member=self.student, joined_at="2026-01-01")
        provision(self.project)
        provision(self.other_project)
        for p in (self.project, self.other_project):
            p.refresh_from_db()
        self.student.refresh_from_db()

    def _put(self, identity, data):
        with self.captureOnCommitCallbacks(execute=True):
            resp = Client().put(f"/api/auth/users/{identity.id}", data=data,
                                content_type="application/json", **self.headers)
        self.assertEqual(resp.status_code, 200, resp.content)
        identity.refresh_from_db()

    def _level(self, project, identity):
        return self.fake.members[project.gitlab_project_id].get(identity.gitlab_user_id)

    def test_new_org_admin_gets_reporter_on_org_repos(self):
        person = _identity("faculty")
        self._put(person, {"role": "organization"})
        self.assertEqual(self._level(self.project, person), 20)
        self.assertIsNone(self._level(self.other_project, person))

    def test_org_admin_moved_to_other_org_switches_repos(self):
        person = _identity("organization")
        provision(self.project)  # gives the org admin access to kings
        person.refresh_from_db()
        self.assertEqual(self._level(self.project, person), 20)
        self._put(person, {"orgId": "other"})
        self.assertIsNone(self._level(self.project, person))
        self.assertEqual(self._level(self.other_project, person), 20)

    def test_new_super_admin_gets_reporter_everywhere(self):
        person = _identity("faculty", org="other")
        self._put(person, {"role": "admin"})
        self.assertEqual(self._level(self.project, person), 20)
        self.assertEqual(self._level(self.other_project, person), 20)

    def test_deactivated_member_loses_access(self):
        self.assertEqual(self._level(self.project, self.student), 30)
        self._put(self.student, {"isActive": False})
        self.assertIsNone(self._level(self.project, self.student))
        self.assertEqual(self.fake.users[self.student.gitlab_user_id].state, "blocked")
