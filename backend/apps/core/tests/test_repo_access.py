"""
Tests for GitLab repository access and provisioning.

Uses an in-memory FakeGitLabClient; no network.
"""

import uuid
from unittest.mock import patch
from django.test import TestCase, Client, override_settings
from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models
from apps.core.gitlab_client import GitLabError
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _use_fake(testcase):
    """Route every module-level get_client to one in-memory fake (no network)."""
    fake = FakeGitLabClient()
    for target in (
        "apps.core.repo_service.get_client",
        "apps.core.gitlab_users.get_client",
        "apps.core.gitlab_client.get_client",
    ):
        p = patch(target, return_value=fake)
        p.start()
        testcase.addCleanup(p.stop)
    return fake


def _identity(**kwargs):
    defaults = {
        "email": f"user_{uuid.uuid4().hex[:6]}@example.com",
        "name": "Test User",
        "role": "student",
        "is_active": True,
        "account_status": "ACTIVE",
        "email_verified": True,
    }
    defaults.update(kwargs)
    return Identity.objects.create(**defaults)


def _auth_header(client, identity):
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token", GITLAB_GROUP_ID="100")
class RepoAccessTest(TestCase):
    def setUp(self):
        self.fake = _use_fake(self)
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

    def test_gitlab_failure_saves_project_with_failed_status(self):
        """GitLab failure still saves the project with repo_status 'failed' and returns 200."""
        self.fake.fail_with(GitLabError("GitLab unavailable", status_code=500))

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



    def test_any_project_member_can_read_commits_outsider_gets_403(self):
        """Any project member can read commits, outsider gets 403."""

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

    def test_set_repo_access_updates_member_and_syncs(self):
        """PUT /repo/access/{member_id} updates repo_access and triggers sync_members."""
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
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(
                "/api/core/projects",
                data=payload,
                content_type="application/json",
                **self.faculty_headers,
            )
        project_id = resp.json()["id"]

        # Change student access to read (the member sync runs after commit)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.put(
                f"/api/core/projects/{project_id}/repo/access/{self.student1.id}",
                data={"access": "read"},
                content_type="application/json",
                **self.faculty_headers,
            )
        self.assertEqual(resp.status_code, 200)
        member = resp.json()["team_members"][0]
        self.assertEqual(member["repo_access"], "read")

        # Student is a Reporter (20) on the fake GitLab repo
        self.student1.refresh_from_db()
        gl_id = models.Project.objects.get(id=project_id).gitlab_project_id
        self.assertEqual(self.fake.members[gl_id][self.student1.gitlab_user_id], 20)

    def test_retry_only_works_when_failed(self):
        """POST /repo/retry only works when repo_status is 'failed'."""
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

        # Once failed, retry provisions the repo on the fake and reports ready
        models.Project.objects.filter(id=project_id).update(
            repo_status=models.RepoStatus.FAILED, gitlab_project_id=None)
        resp = self.client.post(
            f"/api/core/projects/{project_id}/repo/retry",
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["repo_status"], "ready")


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token", GITLAB_GROUP_ID="100")
class GitLabOpenEndpointTest(TestCase):
    """Tests for the /gitlab/open endpoint."""
    
    def setUp(self):
        self.fake = _use_fake(self)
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

    def test_gitlab_open_logged_in_with_access(self):
        """Logged-in user with project access gets redirected to GitLab OIDC."""
        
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

    def test_gitlab_open_logged_out_redirects_to_login(self):
        """Logged-out user gets redirected to PMLS login with return target."""
        
        resp = self.client.get(f"/api/core/gitlab/open?repo={self.project.id}")
        
        # Should redirect to frontend login with returnTo
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.url)
        self.assertIn("returnTo", resp.url)
        self.assertIn("gitlab/open", resp.url)

    def test_gitlab_open_unauthorized_repo_returns_403(self):
        """User without project access gets 403."""
        
        # other_student is not a member of the project
        resp = self.client.get(
            f"/api/core/gitlab/open?repo={self.project.id}",
            **self.other_headers,
        )
        
        self.assertEqual(resp.status_code, 403)
        self.assertIn("access", resp.json()["detail"].lower())

    def test_gitlab_open_invalid_repo_returns_400(self):
        """Invalid/unknown project ID returns 400."""
        
        resp = self.client.get(
            "/api/core/gitlab/open?repo=invalid-uuid",
            **self.student_headers,
        )
        
        self.assertEqual(resp.status_code, 400)
        self.assertIn("invalid", resp.json()["detail"].lower())

    def test_gitlab_open_unprovisioned_repo_returns_400(self):
        """Project without GitLab provisioning returns 400."""
        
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

    def test_gitlab_open_dashboard_logged_in(self):
        """Logged-in user can access dashboard without project membership."""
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

    def test_gitlab_open_dashboard_logged_out(self):
        """Logged-out user accessing dashboard gets redirected to login."""
        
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