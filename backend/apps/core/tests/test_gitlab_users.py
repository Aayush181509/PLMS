"""
Tests for GitLab user synchronization (gitlab_users.py).

Mocks apps.core.gitlab_client._call to avoid real network calls.
"""

import uuid
from unittest.mock import patch, MagicMock
from django.test import TestCase, override_settings
from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabError, GitLabUser
from apps.core.gitlab_users import (
    ensure_gitlab_user,
    sync_gitlab_user_on_identity_change,
    block_gitlab_user_on_deletion,
    create_gitlab_push_token,
    set_gitlab_web_password,
)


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


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class GitLabUsersTest(TestCase):
    def setUp(self):
        self.identity = _identity(email="test@example.com", name="Test User", role="student")

    def _make_mock_client(self, responses: dict):
        """Create a mock GitLabClient with predefined responses."""
        mock_client = MagicMock()
        
        def side_effect(method, path, **kwargs):
            key = f"{method}:{path}"
            if key in responses:
                return responses[key]
            # Default responses for common calls
            if method == "GET" and path == "/users":
                return []
            if method == "GET" and path.startswith("/users/"):
                return {"id": 1, "username": "testuser", "email": "test@example.com", "name": "Test User", "state": "active", "web_url": "http://localhost:8929/testuser"}
            if method == "POST" and path == "/users":
                return {"id": 999, "username": "testuser", "email": "test@example.com", "name": "Test User", "state": "active", "web_url": "http://localhost:8929/testuser"}
            if method == "PUT" and path.startswith("/users/"):
                return {"id": 1, "username": "testuser", "email": "test@example.com", "name": "Test User", "state": "active", "web_url": "http://localhost:8929/testuser"}
            if method == "POST" and path.endswith("/block"):
                return {}
            if method == "POST" and path.endswith("/unblock"):
                return {}
            if method == "POST" and path == "/personal_access_tokens":
                return {"token": "glpat-test123"}
            raise GitLabError(f"Unhandled mock: {method} {path}", status_code=404)
        
        mock_client._call = MagicMock(side_effect=side_effect)
        # Also mock the individual methods to return proper values
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "testuser", "test@example.com", "Test User", "active", "http://localhost:8929/testuser"))
        mock_client.block_user = MagicMock(return_value=None)
        mock_client.unblock_user = MagicMock(return_value=None)
        mock_client.create_personal_access_token = MagicMock(return_value="glpat-test123")
        mock_client.set_user_password = MagicMock(return_value=None)
        return mock_client

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_creates_new_user(self, mock_get_client):
        """ensure_gitlab_user creates a new GitLab user when none exists."""
        mock_client = self._make_mock_client({})
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNotNone(result)
        self.assertEqual(result.email, "test@example.com")
        self.assertEqual(result.username, "testuser")
        self.identity.refresh_from_db()
        self.assertEqual(self.identity.gitlab_user_id, 999)
        self.assertEqual(self.identity.gitlab_username, "testuser")

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_idempotent_on_existing_by_email(self, mock_get_client):
        """ensure_gitlab_user links existing GitLab user by email (idempotent)."""
        mock_client = self._make_mock_client({})
        mock_client.find_user_by_email = MagicMock(return_value=GitLabUser(42, "existinguser", "test@example.com", "Test User", "active", "http://localhost:8929/existinguser"))
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNotNone(result)
        self.assertEqual(result.id, 42)
        self.assertEqual(result.username, "existinguser")
        self.identity.refresh_from_db()
        self.assertEqual(self.identity.gitlab_user_id, 42)
        self.assertEqual(self.identity.gitlab_username, "existinguser")

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_idempotent_on_existing_by_id(self, mock_get_client):
        """ensure_gitlab_user uses stored gitlab_user_id if present."""
        self.identity.gitlab_user_id = 123
        self.identity.gitlab_username = "olduser"
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(123, "currentuser", "test@example.com", "Test User", "active", "http://localhost:8929/currentuser"))
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNotNone(result)
        self.assertEqual(result.id, 123)
        self.assertEqual(result.username, "currentuser")
        self.identity.refresh_from_db()
        self.assertEqual(self.identity.gitlab_user_id, 123)
        self.assertEqual(self.identity.gitlab_username, "currentuser")

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_handles_username_collision(self, mock_get_client):
        """ensure_gitlab_user appends numeric suffix on username collision."""
        call_count = {"count": 0}
        
        def find_user_by_username_side_effect(username):
            call_count["count"] += 1
            if call_count["count"] == 1:
                return GitLabUser(1, "testuser", "other@example.com", "Other", "active", "http://localhost:8929/testuser")
            return None
        
        mock_client = self._make_mock_client({})
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(side_effect=find_user_by_username_side_effect)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "testuser1", "test@example.com", "Test User", "active", "http://localhost:8929/testuser1"))
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNotNone(result)
        self.assertEqual(result.username, "testuser1")

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_unblocks_active_identity(self, mock_get_client):
        """ensure_gitlab_user unblocks GitLab user when PLMS identity is active."""
        self.identity.gitlab_user_id = 100
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(100, "testuser", "test@example.com", "Test User", "blocked", "http://localhost:8929/testuser"))
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNotNone(result)
        mock_client.unblock_user.assert_called_once_with(100)

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_blocks_inactive_identity(self, mock_get_client):
        """ensure_gitlab_user blocks GitLab user when PLMS identity is inactive."""
        self.identity.gitlab_user_id = 100
        self.identity.is_active = False
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(100, "testuser", "test@example.com", "Test User", "active", "http://localhost:8929/testuser"))
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNotNone(result)
        mock_client.block_user.assert_called_once_with(100)

    @patch("apps.core.gitlab_users.get_client")
    def test_sync_gitlab_user_on_identity_change_syncs_state(self, mock_get_client):
        """sync_gitlab_user_on_identity_change syncs blocked state."""
        self.identity.gitlab_user_id = 100
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(100, "testuser", "test@example.com", "Test User", "blocked", "http://localhost:8929/testuser"))
        mock_get_client.return_value = mock_client

        sync_gitlab_user_on_identity_change(self.identity)
        mock_client.unblock_user.assert_called_once_with(100)

    @patch("apps.core.gitlab_users.get_client")
    def test_sync_gitlab_user_on_identity_change_no_op_when_no_gitlab_user(self, mock_get_client):
        """sync_gitlab_user_on_identity_change is no-op when no gitlab_user_id."""
        self.identity.gitlab_user_id = None
        self.identity.save()

        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        sync_gitlab_user_on_identity_change(self.identity)
        mock_client._call.assert_not_called()

    @patch("apps.core.gitlab_users.get_client")
    def test_block_gitlab_user_on_deletion_blocks_user(self, mock_get_client):
        """block_gitlab_user_on_deletion blocks the GitLab user."""
        self.identity.gitlab_user_id = 100
        self.identity.gitlab_username = "testuser"
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_get_client.return_value = mock_client

        block_gitlab_user_on_deletion(self.identity)
        mock_client.block_user.assert_called_once_with(100)

    @patch("apps.core.gitlab_users.get_client")
    def test_block_gitlab_user_on_deletion_no_op_when_no_gitlab_user(self, mock_get_client):
        """block_gitlab_user_on_deletion is no-op when no gitlab_user_id."""
        self.identity.gitlab_user_id = None
        self.identity.save()

        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        block_gitlab_user_on_deletion(self.identity)
        mock_client._call.assert_not_called()

    @patch("apps.core.gitlab_users.get_client")
    def test_create_gitlab_push_token_returns_token(self, mock_get_client):
        """create_gitlab_push_token creates and returns a token."""
        self.identity.gitlab_user_id = 100
        self.identity.gitlab_username = "testuser"
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_get_client.return_value = mock_client

        token = create_gitlab_push_token(self.identity)

        self.assertEqual(token, "glpat-test123")
        mock_client.create_personal_access_token.assert_called_once()
        call_args = mock_client.create_personal_access_token.call_args
        self.assertIn("read_repository", call_args[1]["scopes"])
        self.assertIn("write_repository", call_args[1]["scopes"])

    @patch("apps.core.gitlab_users.get_client")
    def test_create_gitlab_push_token_none_when_no_gitlab_user(self, mock_get_client):
        """create_gitlab_push_token returns None when no gitlab_user_id."""
        self.identity.gitlab_user_id = None
        self.identity.save()

        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        token = create_gitlab_push_token(self.identity)
        self.assertIsNone(token)
        mock_client._call.assert_not_called()

    @patch("apps.core.gitlab_users.get_client")
    def test_set_gitlab_web_password_returns_password(self, mock_get_client):
        """set_gitlab_web_password sets and returns a new password."""
        self.identity.gitlab_user_id = 100
        self.identity.gitlab_username = "testuser"
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_get_client.return_value = mock_client

        password = set_gitlab_web_password(self.identity)

        self.assertIsNotNone(password)
        self.assertEqual(len(password), 24)
        mock_client.set_user_password.assert_called_once_with(100, password)

    @patch("apps.core.gitlab_users.get_client")
    def test_set_gitlab_web_password_none_when_no_gitlab_user(self, mock_get_client):
        """set_gitlab_web_password returns None when no gitlab_user_id."""
        self.identity.gitlab_user_id = None
        self.identity.save()

        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        password = set_gitlab_web_password(self.identity)
        self.assertIsNone(password)
        mock_client._call.assert_not_called()

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_handles_gitlab_error_gracefully(self, mock_get_client):
        """ensure_gitlab_user returns None and logs error on GitLab failure."""
        mock_client = MagicMock()
        # Mock the methods to raise GitLabError
        mock_client.find_user_by_id = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client.find_user_by_email = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_get_client.return_value = mock_client

        result = ensure_gitlab_user(self.identity)

        self.assertIsNone(result)
        self.identity.refresh_from_db()
        self.assertIsNone(self.identity.gitlab_user_id)

    @patch("apps.core.gitlab_users.get_client")
    def test_ensure_gitlab_user_skips_when_no_email(self, mock_get_client):
        """ensure_gitlab_user returns None when identity has no email."""
        identity_no_email = _identity(email="", name="No Email User")
        
        result = ensure_gitlab_user(identity_no_email)
        self.assertIsNone(result)
        mock_get_client.assert_not_called()