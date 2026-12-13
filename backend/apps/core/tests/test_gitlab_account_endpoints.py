"""
Tests for GitLab account management endpoints (/api/core/auth/gitlab/*).
"""

import uuid
from unittest.mock import patch, MagicMock
from django.test import TestCase, Client, override_settings
from django.core.cache import cache
from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models
from apps.core.gitlab_client import GitLabUser
from apps.core.gitlab_users import create_gitlab_push_token, set_gitlab_web_password
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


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


@override_settings(GITLAB_SYNC_TOKEN="t")
class GitLabAccountEndpointsTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for uid, name in ((123, "testuser"), (456, "otheruser")):
            self.fake.users[uid] = GitLabUser(uid, name, f"{name}@example.com", name, "active", "")
        p = patch("apps.core.gitlab_users.get_client", return_value=self.fake)
        p.start()
        self.addCleanup(p.stop)
        self.client = Client()
        self.org = models.Organization.objects.create(
            name="Test Org", slug="test-org", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.student = _identity(email="student@example.com", name="Student User", role="student", org_id=self.org.slug)
        self.student_headers = _auth_header(self.client, self.student)
        # Clear rate limit cache
        cache.clear()

    def tearDown(self):
        cache.clear()

    @patch("apps.core.gitlab_users.create_gitlab_push_token")
    def test_gitlab_token_endpoint_requires_auth(self, mock_create_token):
        """GET /auth/gitlab/token requires authentication."""
        resp = self.client.post("/api/core/auth/gitlab/token")
        self.assertEqual(resp.status_code, 401)

    @patch("apps.core.gitlab_users.create_gitlab_push_token")
    def test_gitlab_token_endpoint_requires_linked_account(self, mock_create_token):
        """Token endpoint returns 400 when no GitLab account linked."""
        self.student.gitlab_user_id = None
        self.student.save()

        resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("No GitLab account linked", resp.json().get("detail", ""))

    @patch("apps.core.gitlab_users.create_gitlab_push_token")
    def test_gitlab_token_endpoint_returns_token_once(self, mock_create_token):
        """Token endpoint returns token and warning."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_create_token.return_value = "glpat-test123"

        resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["token"], "glpat-test123")
        self.assertIn("warning", data)
        self.assertIn("not be shown again", data["warning"])

    @patch("apps.core.gitlab_users.set_gitlab_web_password")
    def test_gitlab_password_endpoint_requires_auth(self, mock_set_password):
        """Password endpoint requires authentication."""
        resp = self.client.post("/api/core/auth/gitlab/password")
        self.assertEqual(resp.status_code, 401)

    @patch("apps.core.gitlab_users.set_gitlab_web_password")
    def test_gitlab_password_endpoint_requires_linked_account(self, mock_set_password):
        """Password endpoint returns 400 when no GitLab account linked."""
        self.student.gitlab_user_id = None
        self.student.save()

        resp = self.client.post("/api/core/auth/gitlab/password", **self.student_headers)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("No GitLab account linked", resp.json().get("detail", ""))

    @patch("apps.core.gitlab_users.set_gitlab_web_password")
    def test_gitlab_password_endpoint_returns_password_once(self, mock_set_password):
        """Password endpoint returns password and warning."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_set_password.return_value = "new-random-password-123"

        resp = self.client.post("/api/core/auth/gitlab/password", **self.student_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["password"], "new-random-password-123")
        self.assertIn("warning", data)
        self.assertIn("not be shown again", data["warning"])

    @patch("apps.core.gitlab_users.ensure_gitlab_user")
    def test_gitlab_status_endpoint_returns_linked_status(self, mock_ensure):
        """Status endpoint returns linked status and username."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        resp = self.client.get("/api/core/auth/gitlab/status", **self.student_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["linked"])
        self.assertEqual(data["username"], "testuser")
        self.assertIn("public_url", data)

    @patch("apps.core.gitlab_users.ensure_gitlab_user")
    def test_gitlab_status_endpoint_returns_unlinked_status(self, mock_ensure):
        """Status endpoint returns unlinked status when no GitLab account."""
        self.student.gitlab_user_id = None
        self.student.save()

        resp = self.client.get("/api/core/auth/gitlab/status", **self.student_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["linked"])
        self.assertEqual(data["username"], "")

    @patch("apps.core.gitlab_users.create_gitlab_push_token")
    def test_gitlab_token_endpoint_rate_limited(self, mock_create_token):
        """Token endpoint is rate limited (5/h per account)."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_create_token.return_value = "glpat-test123"
        # Make 5 requests (should succeed)
        for i in range(5):
            resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
            self.assertEqual(resp.status_code, 200, f"Request {i+1} failed: {resp.content}")
        
        # 6th request should be rate limited
        resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
        self.assertEqual(resp.status_code, 429)

    @patch("apps.core.gitlab_users.set_gitlab_web_password")
    def test_gitlab_password_endpoint_rate_limited(self, mock_set_password):
        """Password endpoint is rate limited (5/h per account)."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_set_password.return_value = "new-pass"
        # Make 5 requests (should succeed)
        for i in range(5):
            resp = self.client.post("/api/core/auth/gitlab/password", **self.student_headers)
            self.assertEqual(resp.status_code, 200, f"Request {i+1} failed: {resp.content}")
        
        # 6th request should be rate limited
        resp = self.client.post("/api/core/auth/gitlab/password", **self.student_headers)
        self.assertEqual(resp.status_code, 429)

    @patch("apps.core.gitlab_users.create_gitlab_push_token")
    def test_gitlab_token_audit_logged(self, mock_create_token):
        """Token creation is audited."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_create_token.return_value = "glpat-test123"

        with patch("apps.auth.audit.log_security_event") as mock_log:
            resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
            self.assertEqual(resp.status_code, 200)

            # Verify audit log was called
            mock_log.assert_called_once()
            call_args = mock_log.call_args
            # call_args[0] = positional args (event_type), call_args[1] = keyword args (identity, metadata)
            self.assertEqual(call_args[0][0], "gitlab_token_created")
            self.assertEqual(call_args[1].get("identity"), self.student)
            self.assertEqual(call_args[1].get("metadata", {}).get("gitlab_user_id"), 123)

    @patch("apps.core.gitlab_users.set_gitlab_web_password")
    def test_gitlab_password_audit_logged(self, mock_set_password):
        """Password reset is audited."""
        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_set_password.return_value = "new-pass"

        with patch("apps.auth.audit.log_security_event") as mock_log:
            resp = self.client.post("/api/core/auth/gitlab/password", **self.student_headers)
            self.assertEqual(resp.status_code, 200)

            # Verify audit log was called
            mock_log.assert_called_once()
            call_args = mock_log.call_args
            self.assertEqual(call_args[0][0], "gitlab_password_reset")
            self.assertEqual(call_args[1].get("identity"), self.student)
            self.assertEqual(call_args[1].get("metadata", {}).get("gitlab_user_id"), 123)

    @patch("apps.core.gitlab_users.create_gitlab_push_token")
    def test_gitlab_token_own_account_only(self, mock_create_token):
        """User can only create token for their own account."""
        # Create another student
        other_student = _identity(email="other@example.com", name="Other Student", role="student", org_id=self.org.slug)
        other_headers = _auth_header(self.client, other_student)
        other_student.gitlab_user_id = 456
        other_student.gitlab_username = "otheruser"
        other_student.save()

        self.student.gitlab_user_id = 123
        self.student.gitlab_username = "testuser"
        self.student.save()

        mock_create_token.return_value = "glpat-test123"

        # Each user creates their own token
        resp1 = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
        resp2 = self.client.post("/api/core/auth/gitlab/token", **other_headers)
        
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp2.status_code, 200)
        
        # Verify mock was called twice (once per user)
        self.assertEqual(mock_create_token.call_count, 2)
    def _link(self, gitlab_id=123):
        self.student.gitlab_user_id = gitlab_id
        self.student.gitlab_username = "testuser"
        self.student.save()

    @patch("apps.core.gitlab_users.set_gitlab_web_password", return_value="pw")
    @patch("apps.core.gitlab_users.create_gitlab_push_token", return_value="glpat-x")
    def test_unverified_identity_gets_403(self, mock_token, mock_pw):
        self._link()
        self.student.email_verified = False
        self.student.save()
        for path in ("/api/core/auth/gitlab/token", "/api/core/auth/gitlab/password"):
            resp = self.client.post(path, **self.student_headers)
            self.assertEqual(resp.status_code, 403, path)
        mock_token.assert_not_called()
        mock_pw.assert_not_called()

    @patch("apps.core.gitlab_users.set_gitlab_web_password", return_value="pw")
    @patch("apps.core.gitlab_users.create_gitlab_push_token", return_value="glpat-x")
    def test_admin_or_bot_linked_account_gets_403(self, mock_token, mock_pw):
        self._link()
        for flag in ("is_admin", "bot"):
            setattr(self.fake.users[123], flag, True)
            for path in ("/api/core/auth/gitlab/token", "/api/core/auth/gitlab/password"):
                cache.clear()
                resp = self.client.post(path, **self.student_headers)
                self.assertEqual(resp.status_code, 403, (flag, path))
            setattr(self.fake.users[123], flag, False)
        mock_token.assert_not_called()
        mock_pw.assert_not_called()

    @patch("apps.core.gitlab_users.create_gitlab_push_token", return_value="glpat-x")
    def test_account_linked_to_another_sub_gets_403(self, mock_token):
        self._link()
        self.fake.identities[123] = ("openid_connect", str(uuid.uuid4()))
        resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
        self.assertEqual(resp.status_code, 403)
        mock_token.assert_not_called()

    @patch("apps.core.gitlab_users.create_gitlab_push_token", return_value="glpat-x")
    def test_gitlab_down_gets_503(self, mock_token):
        from apps.core.gitlab_client import GitLabError
        self._link()
        self.fake.fail_with(GitLabError("down"))
        resp = self.client.post("/api/core/auth/gitlab/token", **self.student_headers)
        self.assertEqual(resp.status_code, 503)
        mock_token.assert_not_called()
