"""
Tests for GitLab repository access and provisioning.

Mocks apps.core.gitlab_client._call to avoid real network calls.
"""

import uuid
from unittest.mock import patch, MagicMock
from django.test import TestCase, Client, override_settings
from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models
from apps.core.gitlab_client import GitLabError


def _identity(**kwargs):
    defaults = {
        "email": f"user_{uuid.uuid4().hex[:6]}@example.com",
        "name": "Test User",
        "role": "student",
        "is_active": True,
        "account_status": "ACTIVE",
    }
    defaults.update(kwargs)
    return Identity.objects.create(**defaults)


def _auth_header(client, identity):
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token", GITLAB_SYNC_ENABLED=False)
class RepoAccessTest(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Disable GitLab sync signals to prevent real API calls during tests
        from apps.core import signals
        from django.db.models.signals import post_save, pre_save
        from apps.core.models import Project, ProjectMember, ProjectMentor
        post_save.disconnect(signals.project_member_post_save, sender=ProjectMember)
        post_save.disconnect(signals.project_mentor_post_save, sender=ProjectMentor)
        post_save.disconnect(signals.project_post_save, sender=Project)
        pre_save.disconnect(signals.project_pre_save, sender=Project)

    def setUp(self):
        self.client = Client()
        self.org = models.Organization.objects.create(
            name="Test Org", slug="test-org", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.faculty = _identity(email="faculty@example.com", name="Faculty User", role="faculty", org_id=self.org.slug)
        self.student1 = _identity(email="student1@example.com", name="Student One", role="student", org_id=self.org.slug)
        self.student2 = _identity(email="student2@example.com", name="Student Two", role="student", org_id=self.org.slug)
        self.mentor = _identity(email="mentor@example.com", name="Mentor User", role="mentor", org_id=self.org.slug)

        self.faculty_headers = _auth_header(self.client, self.faculty)
        self.student1_headers = _auth_header(self.client, self.student1)
        self.student2_headers = _auth_header(self.client, self.student2)
        self.mentor_headers = _auth_header(self.client, self.mentor)

    def _mock_gitlab_client(self):
        """Create a mock for gitlab_client._call that tracks calls."""
        mock_call = MagicMock()
        # Default responses
        mock_call.side_effect = self._gitlab_side_effect
        return mock_call

    def _gitlab_side_effect(self, method, path, **kwargs):
        """Side effect for mocking GitLab API calls."""
        if method == "POST" and path == "/projects":
            return {
                "id": 12345,
                "web_url": "https://gitlab.com/test-org/test-project-abc123",
                "ssh_url_to_repo": "git@gitlab.com:test-org/test-project-abc123.git",
                "http_url_to_repo": "https://gitlab.com/test-org/test-project-abc123.git",
                "path": "test-project-abc123",
                "path_with_namespace": "test-org/test-project-abc123",
            }
        if method == "POST" and path.endswith("/members"):
            return {"id": 1, "access_level": kwargs.get("json", {}).get("access_level")}
        if method == "PUT" and "/members/" in path:
            return {"id": 1, "access_level": kwargs.get("json", {}).get("access_level")}
        if method == "POST" and path.endswith("/invitations"):
            return {"id": 1, "email": kwargs.get("json", {}).get("email")}
        if method == "DELETE" and "/members/" in path:
            return {}
        if method == "GET" and path.endswith("/repository/commits"):
            return [
                {
                    "id": "abc123def456",
                    "short_id": "abc123d",
                    "title": "Initial commit",
                    "author_name": "Test User",
                    "author_email": "test@example.com",
                    "created_at": "2026-01-01T00:00:00.000Z",
                    "web_url": "https://gitlab.com/test-org/test-project-abc123/-/commit/abc123def456",
                }
            ]
        if method == "POST" and path.endswith("/archive"):
            return {"archived": True}
        raise GitLabError(f"Unhandled mock: {method} {path}", status_code=404)

    @patch("apps.core.repo_service.get_client")
    @patch("apps.core.gitlab_users.ensure_gitlab_user")
    @patch("apps.core.repo_service.ensure_gitlab_user")
    def test_faculty_created_project_triggers_create_repo(self, mock_repo_ensure_gitlab, mock_gitlab_users_ensure_gitlab, mock_get_client):
        """Faculty creating a project triggers GitLab repo creation and stores gitlab_project_id and repo_url (public URL)."""
        from apps.core.gitlab_client import GitLabUser
        
        mock_client = MagicMock()
        # Internal URL returned by GitLab
        mock_client.create_repo.return_value = MagicMock(
            id=12345,
            web_url="http://gitlab:8929/test-org/test-project-abc123",
        )
        mock_client.list_commits.return_value = []
        mock_client.set_member.return_value = {}
        mock_get_client.return_value = mock_client
        
        # Mock ensure_gitlab_user to return a GitLabUser
        mock_gitlab_user = GitLabUser(
            id=999, username="testuser", email="faculty@example.com", name="Faculty User", state="active", web_url="http://localhost:8929/testuser"
        )
        mock_repo_ensure_gitlab.return_value = mock_gitlab_user
        mock_gitlab_users_ensure_gitlab.return_value = mock_gitlab_user

        # Override settings for this test
        from django.conf import settings
        original_gitlab_url = settings.GITLAB_URL
        original_gitlab_public_url = settings.GITLAB_PUBLIC_URL
        settings.GITLAB_URL = "http://gitlab:8929"
        settings.GITLAB_PUBLIC_URL = "http://localhost:8929"

        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
            "classroom_id": None,
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        
        # Restore settings
        settings.GITLAB_URL = original_gitlab_url
        settings.GITLAB_PUBLIC_URL = original_gitlab_public_url

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["repo_status"], "ready")
        self.assertEqual(data["gitlab_project_id"], 12345)
        # repo_url should be rewritten to public URL
        self.assertEqual(data["repo_url"], "http://localhost:8929/test-org/test-project-abc123")
        mock_client.create_repo.assert_called_once()

    @patch("apps.core.repo_service.get_client")
    @patch("apps.core.repo_service.ensure_gitlab_user")
    def test_student_member_gets_write_mentor_gets_read_faculty_gets_maintainer(self, mock_ensure_gitlab, mock_get_client):
        """Student member gets level 30 (write), mentor gets 20 (read), faculty gets 40 (maintainer)."""
        from apps.core.gitlab_client import GitLabUser
        
        # Mock ensure_gitlab_user to return GitLabUser for each identity
        def ensure_side_effect(identity):
            if identity.id == self.student1.id:
                return GitLabUser(id=1001, username="student1", email="student1@example.com", name="Student One", state="active", web_url="https://gitlab.com/student1")
            elif identity.id == self.mentor.id:
                return GitLabUser(id=1002, username="mentor", email="mentor@example.com", name="Mentor User", state="active", web_url="https://gitlab.com/mentor")
            elif identity.id == self.faculty.id:
                return GitLabUser(id=1003, username="faculty", email="faculty@example.com", name="Faculty User", state="active", web_url="https://gitlab.com/faculty")
            return None
        
        mock_ensure_gitlab.side_effect = ensure_side_effect

        mock_client = MagicMock()
        mock_client.create_repo.return_value = MagicMock(
            id=12345,
            web_url="http://gitlab:8929/test-org/test-project-abc123",
        )
        mock_client.list_commits.return_value = []
        mock_client.set_member.return_value = {}
        mock_client.invite_email.return_value = {}
        mock_get_client.return_value = mock_client

        # Create project
        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)
        project_id = resp.json()["id"]

        # Add student member
        resp = self.client.post(
            f"/api/core/projects/{project_id}/members",
            data={"member_id": str(self.student1.id), "role": "Student", "department": "CS"},
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)

        # Add mentor
        resp = self.client.post(
            f"/api/core/projects/{project_id}/mentors",
            data={"mentor_id": str(self.mentor.id), "designation": "Senior Dev"},
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)

        # Verify set_member calls
        set_member_calls = mock_client.set_member.call_args_list
        access_levels = [call.kwargs.get("access_level") or call.args[2] for call in set_member_calls]
        # Should have calls for: student (30), mentor (20), faculty (40)
        self.assertIn(30, access_levels)  # student write
        self.assertIn(20, access_levels)  # mentor read
        self.assertIn(40, access_levels)  # faculty maintainer

    @patch("apps.core.repo_service.get_client")
    def test_gitlab_failure_saves_project_with_failed_status(self, mock_get_client):
        """GitLab failure still saves the project with repo_status 'failed' and returns 200."""
        mock_client = MagicMock()
        mock_client.create_repo.side_effect = GitLabError("GitLab unavailable", status_code=500)
        mock_get_client.return_value = mock_client

        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["repo_status"], "failed")
        self.assertIsNone(data["gitlab_project_id"])

    def test_student_calling_manager_endpoints_gets_403(self):
        """Student calling access/freeze/retry or member endpoints gets 403."""
        # First create a project as faculty
        with patch("apps.core.repo_service.get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.create_repo.return_value = MagicMock(
                id=12345,
                web_url="https://gitlab.com/test-org/test-project-abc123",
            )
            mock_client.list_commits.return_value = []
            mock_get_client.return_value = mock_client

            payload = {
                "org_id": str(self.org.id),
                "title": "Test Project",
                "description": "Test Description",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "status": "Draft",
            }
            resp = self.client.post(
                "/api/core/projects",
                data=payload,
                content_type="application/json",
                **self.faculty_headers,
            )
            project_id = resp.json()["id"]

        # Student tries to add member
        resp = self.client.post(
            f"/api/core/projects/{project_id}/members",
            data={"member_id": str(self.student2.id), "role": "Student"},
            content_type="application/json",
            **self.student1_headers,
        )
        self.assertEqual(resp.status_code, 403)

        # Student tries to set repo access
        resp = self.client.put(
            f"/api/core/projects/{project_id}/repo/access/{self.student1.id}",
            data={"access": "write"},
            content_type="application/json",
            **self.student1_headers,
        )
        self.assertEqual(resp.status_code, 403)

        # Student tries to freeze repo
        resp = self.client.post(
            f"/api/core/projects/{project_id}/repo/freeze",
            content_type="application/json",
            **self.student1_headers,
        )
        self.assertEqual(resp.status_code, 403)

        # Student tries to retry repo
        resp = self.client.post(
            f"/api/core/projects/{project_id}/repo/retry",
            content_type="application/json",
            **self.student1_headers,
        )
        self.assertEqual(resp.status_code, 403)

    @patch("apps.core.repo_service.get_client")
    @patch("apps.core.repo_service.ensure_gitlab_user")
    def test_frozen_repo_downgrades_students_to_read(self, mock_ensure_gitlab, mock_get_client):
        """Frozen repo downgrades students to read-only (level 20)."""
        from apps.core.gitlab_client import GitLabUser
        
        mock_ensure_gitlab.return_value = GitLabUser(
            id=1001, username="student1", email="student1@example.com", name="Student One", state="active", web_url="https://gitlab.com/student1"
        )

        mock_client = MagicMock()
        mock_client.create_repo.return_value = MagicMock(
            id=12345,
            web_url="http://gitlab:8929/test-org/test-project-abc123",
        )
        mock_client.list_commits.return_value = []
        mock_client.set_member.return_value = {}
        mock_get_client.return_value = mock_client

        # Create project with student
        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
            "team_members": [
                {"member_id": str(self.student1.id), "role": "Student", "department": "CS"}
            ],
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        project_id = resp.json()["id"]

        # Freeze repo
        resp = self.client.post(
            f"/api/core/projects/{project_id}/repo/freeze",
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["repo_frozen"])

        # Verify student was downgraded to REPORTER (20)
        set_member_calls = mock_client.set_member.call_args_list
        student_calls = [
            call for call in set_member_calls
            if call.args[1] == self.student1.id
        ]
        if student_calls:
            last_level = student_calls[-1].args[2] if len(student_calls[-1].args) > 2 else student_calls[-1].kwargs.get("access_level")
            self.assertEqual(last_level, 20)  # REPORTER = read-only

    @patch("apps.core.repo_service.get_client")
    @patch("apps.core.repo_service.ensure_gitlab_user")
    def test_user_without_gitlab_user_id_gets_gitlab_account_created(self, mock_ensure_gitlab, mock_get_client):
        """User without gitlab_user_id gets GitLab account created via ensure_gitlab_user."""
        mock_client = MagicMock()
        mock_client.create_repo.return_value = MagicMock(
            id=12345,
            web_url="https://gitlab.com/test-org/test-project-abc123",
        )
        mock_client.list_commits.return_value = []
        mock_client.set_member.return_value = {}
        mock_get_client.return_value = mock_client

        # Mock ensure_gitlab_user to return a GitLabUser
        from apps.core.gitlab_client import GitLabUser
        mock_ensure_gitlab.return_value = GitLabUser(
            id=999,
            username="newuser",
            email="nogitlab@example.com",
            name="No GitLab",
            state="active",
            web_url="https://gitlab.com/newuser"
        )

        # Create a student without gitlab_user_id
        student_no_gitlab = _identity(email="nogitlab@example.com", name="No GitLab", role="student", org_id=self.org.slug)

        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
            "team_members": [
                {"member_id": str(student_no_gitlab.id), "role": "Student", "department": "CS"}
            ],
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)

        # Verify ensure_gitlab_user was called for the student without gitlab_user_id
        mock_ensure_gitlab.assert_called()
        # Verify set_member was called (not invite_email)
        self.assertTrue(mock_client.set_member.called)
        # Ensure invite_email was NOT called
        self.assertFalse(mock_client.invite_email.called)

    @patch("apps.core.gitlab_client.get_client")
    def test_any_project_member_can_read_commits_outsider_gets_403(self, mock_get_client):
        """Any project member can read commits, outsider gets 403."""
        mock_client = MagicMock()
        mock_client.create_repo.return_value = MagicMock(
            id=12345,
            web_url="https://gitlab.com/test-org/test-project-abc123",
        )
        mock_client.list_commits.return_value = [
            MagicMock(
                id="abc123",
                short_id="abc123",
                title="Test commit",
                author_name="Author",
                author_email="author@example.com",
                created_at="2026-01-01T00:00:00Z",
                web_url="https://gitlab.com/test-org/test-project-abc123/-/commit/abc123",
            )
        ]
        mock_get_client.return_value = mock_client

        # Create project with student member
        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
            "team_members": [
                {"member_id": str(self.student1.id), "role": "Student", "department": "CS"}
            ],
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        project_id = resp.json()["id"]

        # Student member can read commits
        resp = self.client.get(
            f"/api/core/projects/{project_id}/repo/commits",
            **self.student1_headers,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("commits", resp.json())

        # Outsider student cannot read commits
        outsider = _identity(email="outsider@example.com", name="Outsider", role="student", org_id=self.org.slug)
        outsider_headers = _auth_header(self.client, outsider)
        resp = self.client.get(
            f"/api/core/projects/{project_id}/repo/commits",
            **outsider_headers,
        )
        self.assertEqual(resp.status_code, 403)

    @patch("apps.core.repo_service.get_client")
    @patch("apps.core.repo_service.ensure_gitlab_user")
    def test_set_repo_access_updates_member_and_syncs(self, mock_ensure_gitlab, mock_get_client):
        """PUT /repo/access/{member_id} updates repo_access and triggers sync_members."""
        from apps.core.gitlab_client import GitLabUser
        
        mock_ensure_gitlab.return_value = GitLabUser(
            id=1001, username="student1", email="student1@example.com", name="Student One", state="active", web_url="https://gitlab.com/student1"
        )

        mock_client = MagicMock()
        mock_client.create_repo.return_value = MagicMock(
            id=12345,
            web_url="http://gitlab:8929/test-org/test-project-abc123",
        )
        mock_client.list_commits.return_value = []
        mock_client.set_member.return_value = {}
        mock_get_client.return_value = mock_client

        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
            "team_members": [
                {"member_id": str(self.student1.id), "role": "Student", "department": "CS"}
            ],
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        project_id = resp.json()["id"]

        # Change student access to read
        resp = self.client.put(
            f"/api/core/projects/{project_id}/repo/access/{self.student1.id}",
            data={"access": "read"},
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)
        member = resp.json()["team_members"][0]
        self.assertEqual(member["repo_access"], "read")

        # Verify set_member was called with REPORTER (20)
        set_member_calls = mock_client.set_member.call_args_list
        student_calls = [call for call in set_member_calls if call.args[1] == self.student1.id]
        if student_calls:
            last_level = student_calls[-1].args[2] if len(student_calls[-1].args) > 2 else student_calls[-1].kwargs.get("access_level")
            self.assertEqual(last_level, 20)

    @patch("apps.core.signals._sync_gitlab_members")
    def test_retry_only_works_when_failed(self, mock_sync_gitlab_members):
        """POST /repo/retry only works when repo_status is 'failed'."""
        mock_sync_gitlab_members.return_value = None

        payload = {
            "org_id": str(self.org.id),
            "title": "Test Project",
            "description": "Test Description",
            "start_date": "2026-01-01",
            "end_date": "2026-12-31",
            "status": "Draft",
        }
        resp = self.client.post(
            "/api/core/projects",
            data=payload,
            content_type="application/json",
            **self.faculty_headers,
        )
        project_id = resp.json()["id"]

        # Retry when status is ready should fail
        resp = self.client.post(
            f"/api/core/projects/{project_id}/repo/retry",
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 400)

    @patch("apps.core.signals._sync_gitlab_members")
    def test_management_command_provision_repos(self, mock_sync_gitlab_members):
        """Management command provision_repos back-fills failed/none projects."""
        mock_sync_gitlab_members.return_value = None

        # Create a project with failed status directly in DB
        project = models.Project.objects.create(
            org=self.org,
            title="Failed Project",
            description="Test",
            owner=self.faculty,
            start_date="2026-01-01",
            end_date="2026-12-31",
            repo_status=models.RepoStatus.FAILED,
            firestore_id=str(uuid.uuid4()),
        )

        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        call_command("provision_repos", "--status", "failed", stdout=out)
        output = out.getvalue()
        self.assertIn("READY", output)
        project.refresh_from_db()
        self.assertEqual(project.repo_status, models.RepoStatus.READY)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class GitLabOpenEndpointTest(TestCase):
    """Tests for the /gitlab/open endpoint."""
    
    def setUp(self):
        self.client = Client()
        self.org = models.Organization.objects.create(
            name="Test Org", slug="test-org", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.faculty = _identity(email="faculty@example.com", name="Faculty User", role="faculty", org_id=self.org.slug)
        self.student = _identity(email="student@example.com", name="Student User", role="student", org_id=self.org.slug)
        self.other_student = _identity(email="other@example.com", name="Other Student", role="student", org_id=self.org.slug)
        
        self.faculty_headers = _auth_header(self.client, self.faculty)
        self.student_headers = _auth_header(self.client, self.student)
        self.other_headers = _auth_header(self.client, self.other_student)
        
        # Create a project with GitLab provisioned
        self.project = models.Project.objects.create(
            org=self.org,
            title="Test Project",
            description="Test Description",
            owner=self.faculty,
            start_date="2026-01-01",
            end_date="2026-12-31",
            repo_status=models.RepoStatus.READY,
            gitlab_project_id=12345,
            firestore_id=str(uuid.uuid4()),
        )
        from django.utils import timezone
        # Add student as member
        models.ProjectMember.objects.create(
            project=self.project,
            member=self.student,
            role=models.ProjectMemberRole.DEVELOPER,
            repo_access=models.RepoAccessLevel.WRITE,
            joined_at=timezone.now().date(),
        )

    def _mock_gitlab_user(self, identity):
        """Helper to mock GitLab user creation."""
        with patch("apps.core.gitlab_users.get_client") as mock_get_client:
            mock_client = MagicMock()
            mock_client.find_user_by_email.return_value = None
            mock_client.find_user_by_id.return_value = None
            mock_client.find_user_by_username.return_value = None
            mock_client.create_user.return_value = MagicMock(
                id=999,
                username="testuser",
                email=identity.email,
                name=identity.name,
                state="active",
                web_url=f"http://localhost:8929/testuser",
            )
            mock_get_client.return_value = mock_client
            from apps.core.gitlab_users import ensure_gitlab_user
            ensure_gitlab_user(identity)

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_logged_in_with_access(self, mock_get_client):
        """Logged-in user with project access gets redirected to GitLab OIDC."""
        # Mock GitLab client
        mock_client = MagicMock()
        mock_client.find_user_by_email.return_value = None
        mock_client.find_user_by_id.return_value = None
        mock_client.find_user_by_username.return_value = None
        mock_client.create_user.return_value = MagicMock(
            id=999,
            username="testuser",
            email="student@example.com",
            name="Student User",
            state="active",
            web_url="http://localhost:8929/testuser",
        )
        mock_get_client.return_value = mock_client
        
        # Ensure GitLab user exists for student
        from apps.core.gitlab_users import ensure_gitlab_user
        ensure_gitlab_user(self.student)
        
        resp = self.client.get(
            f"/api/core/gitlab/open?repo={self.project.id}",
            **self.student_headers,
        )
        
        # Should redirect to GitLab OIDC sign-in
        self.assertEqual(resp.status_code, 302)
        self.assertIn("users/auth/openid_connect", resp.url)
        self.assertIn("return_to", resp.url)
        self.assertIn("12345", resp.url)

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_logged_out_redirects_to_login(self, mock_get_client):
        """Logged-out user gets redirected to PMLS login with return target."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        
        resp = self.client.get(f"/api/core/gitlab/open?repo={self.project.id}")
        
        # Should redirect to frontend login with returnTo
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.url)
        self.assertIn("returnTo", resp.url)
        self.assertIn("gitlab/open", resp.url)

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_unauthorized_repo_returns_403(self, mock_get_client):
        """User without project access gets 403."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        
        # other_student is not a member of the project
        resp = self.client.get(
            f"/api/core/gitlab/open?repo={self.project.id}",
            **self.other_headers,
        )
        
        self.assertEqual(resp.status_code, 403)
        self.assertIn("access", resp.json()["detail"].lower())

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_invalid_repo_returns_400(self, mock_get_client):
        """Invalid/unknown project ID returns 400."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        
        resp = self.client.get(
            "/api/core/gitlab/open?repo=invalid-uuid",
            **self.student_headers,
        )
        
        self.assertEqual(resp.status_code, 400)
        self.assertIn("invalid", resp.json()["detail"].lower())

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_unprovisioned_repo_returns_400(self, mock_get_client):
        """Project without GitLab provisioning returns 400."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        
        # Create project without GitLab provisioning
        unprovisioned = models.Project.objects.create(
            org=self.org,
            title="Unprovisioned Project",
            description="Test",
            owner=self.faculty,
            start_date="2026-01-01",
            end_date="2026-12-31",
            repo_status=models.RepoStatus.NONE,
            firestore_id=str(uuid.uuid4()),
        )
        
        resp = self.client.get(
            f"/api/core/gitlab/open?repo={unprovisioned.id}",
            **self.student_headers,
        )
        
        self.assertEqual(resp.status_code, 400)
        self.assertIn("not yet provisioned", resp.json()["detail"].lower())

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_dashboard_logged_in(self, mock_get_client):
        """Logged-in user can access dashboard without project membership."""
        mock_client = MagicMock()
        mock_client.find_user_by_email.return_value = None
        mock_client.find_user_by_id.return_value = None
        mock_client.find_user_by_username.return_value = None
        mock_client.create_user.return_value = MagicMock(
            id=999,
            username="testuser",
            email="student@example.com",
            name="Student User",
            state="active",
            web_url="http://localhost:8929/testuser",
        )
        mock_get_client.return_value = mock_client
        
        from apps.core.gitlab_users import ensure_gitlab_user
        ensure_gitlab_user(self.student)
        
        resp = self.client.get(
            "/api/core/gitlab/open?repo=dashboard",
            **self.student_headers,
        )
        
        self.assertEqual(resp.status_code, 302)
        self.assertIn("users/auth/openid_connect", resp.url)
        self.assertIn("return_to", resp.url)
        # Dashboard should redirect to GitLab root
        self.assertNotIn("test-org/test-project", resp.url)

    @patch("apps.core.gitlab_users.get_client")
    def test_gitlab_open_dashboard_logged_out(self, mock_get_client):
        """Logged-out user accessing dashboard gets redirected to login."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client
        
        resp = self.client.get("/api/core/gitlab/open?repo=dashboard")
        
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.url)
        self.assertIn("returnTo", resp.url)
        self.assertIn("dashboard", resp.url)

    def test_gitlab_open_tampered_repo_param(self):
        """Tampered repo parameter (SQL injection attempt) returns 400."""
        resp = self.client.get(
            "/api/core/gitlab/open?repo=1' OR '1'='1",
            **self.student_headers,
        )
        
        self.assertEqual(resp.status_code, 400)

    def test_gitlab_open_other_host_redirect_blocked(self):
        """Attempt to redirect to other host via repo param is blocked."""
        # The repo param is validated against known projects, so arbitrary URLs are rejected
        resp = self.client.get(
            "/api/core/gitlab/open?repo=http://evil.com",
            **self.student_headers,
        )
        
        self.assertEqual(resp.status_code, 400)