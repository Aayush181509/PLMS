"""
Tests for GitLab user synchronization (gitlab_sync.py).

Mocks apps.core.gitlab_client._call to avoid real network calls.
"""

import uuid
from unittest.mock import patch, MagicMock
from django.test import TestCase, override_settings
from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabError, GitLabUser
from apps.auth.gitlab_sync import sync_identity, _get_admin_client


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
class GitLabSyncTest(TestCase):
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
            raise GitLabError(f"Unhandled mock: {method} {path}", status_code=404)

        mock_client._call = MagicMock(side_effect=side_effect)
        # Also mock the individual methods to return proper values
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "testuser", "test@example.com", "Test User", "active", "http://localhost:8929/testuser"))
        mock_client.block_user = MagicMock(return_value=None)
        mock_client.unblock_user = MagicMock(return_value=None)
        return mock_client

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_creates_new_user(self, mock_client_class):
        """sync_identity creates a new GitLab user when none exists."""
        mock_client = self._make_mock_client({})
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        self.identity.refresh_from_db()
        self.assertEqual(self.identity.gitlab_user_id, 999)
        self.assertEqual(self.identity.gitlab_username, "testuser")
        mock_client.create_user.assert_called_once()

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_idempotent_on_existing_by_email(self, mock_client_class):
        """sync_identity links existing GitLab user by email (idempotent)."""
        mock_client = self._make_mock_client({})
        mock_client.find_user_by_email = MagicMock(return_value=GitLabUser(42, "existinguser", "test@example.com", "Test User", "active", "http://localhost:8929/existinguser"))
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        self.assertEqual(self.identity.gitlab_user_id, 42)
        self.assertEqual(self.identity.gitlab_username, "existinguser")

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_idempotent_on_existing_by_id(self, mock_client_class):
        """sync_identity uses stored gitlab_user_id if present."""
        self.identity.gitlab_user_id = 123
        self.identity.gitlab_username = "olduser"
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(123, "currentuser", "test@example.com", "Test User", "active", "http://localhost:8929/currentuser"))
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        self.assertEqual(self.identity.gitlab_user_id, 123)
        self.assertEqual(self.identity.gitlab_username, "currentuser")

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_handles_username_collision(self, mock_client_class):
        """sync_identity appends numeric suffix on username collision."""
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
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        self.assertEqual(self.identity.gitlab_username, "testuser1")

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_unblocks_active_identity(self, mock_client_class):
        """sync_identity unblocks GitLab user when PLMS identity is active."""
        self.identity.gitlab_user_id = 100
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(100, "testuser", "test@example.com", "Test User", "blocked", "http://localhost:8929/testuser"))
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        mock_client.unblock_user.assert_called_once_with(100)

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_blocks_inactive_identity(self, mock_client_class):
        """sync_identity blocks GitLab user when PLMS identity is inactive."""
        self.identity.gitlab_user_id = 100
        self.identity.is_active = False
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(100, "testuser", "test@example.com", "Test User", "active", "http://localhost:8929/testuser"))
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        mock_client.block_user.assert_called_once_with(100)

    @override_settings(GITLAB_SYNC_ENABLED=False)
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_returns_false_when_disabled(self, mock_client_class):
        """sync_identity returns False when GITLAB_SYNC_ENABLED=False."""
        result = sync_identity(self.identity)
        self.assertFalse(result)
        mock_client_class.assert_not_called()

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="", GITLAB_TOKEN="")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_returns_false_when_no_token(self, mock_client_class):
        """sync_identity returns False when no admin token configured."""
        result = sync_identity(self.identity)
        self.assertFalse(result)
        mock_client_class.assert_not_called()

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_handles_gitlab_error_gracefully(self, mock_client_class):
        """sync_identity returns False and logs error on GitLab failure."""
        mock_client = MagicMock()
        mock_client.find_user_by_id = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client.find_user_by_email = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertFalse(result)
        self.identity.refresh_from_db()
        self.assertIsNone(self.identity.gitlab_user_id)

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_skips_when_no_email(self, mock_client_class):
        """sync_identity returns False when identity has no email."""
        identity_no_email = _identity(email="", name="No Email User")

        result = sync_identity(identity_no_email)
        self.assertFalse(result)
        mock_client_class.assert_not_called()

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_sync_identity_updates_username_if_changed(self, mock_client_class):
        """sync_identity updates gitlab_username if it changed in GitLab."""
        self.identity.gitlab_user_id = 100
        self.identity.gitlab_username = "oldusername"
        self.identity.save()

        mock_client = self._make_mock_client({})
        mock_client.find_user_by_id = MagicMock(return_value=GitLabUser(100, "newusername", "test@example.com", "Test User", "active", "http://localhost:8929/newusername"))
        mock_client_class.return_value = mock_client

        result = sync_identity(self.identity)

        self.assertTrue(result)
        self.identity.refresh_from_db()
        self.assertEqual(self.identity.gitlab_username, "newusername")


class GetAdminClientTest(TestCase):
    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_get_admin_client_uses_sync_token(self, mock_client_class):
        """_get_admin_client uses GITLAB_SYNC_TOKEN."""
        mock_client = MagicMock()
        mock_client.token = "admin-token"
        mock_client.session.headers = {"PRIVATE-TOKEN": "admin-token"}
        mock_client_class.return_value = mock_client

        from apps.auth.gitlab_sync import _get_admin_client
        client = _get_admin_client()

        self.assertIsNotNone(client)
        self.assertEqual(client.token, "admin-token")
        self.assertEqual(client.session.headers["PRIVATE-TOKEN"], "admin-token")

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_SYNC_TOKEN="")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_get_admin_client_returns_none_when_no_token(self, mock_client_class):
        """_get_admin_client returns None when GITLAB_SYNC_TOKEN is not set."""
        from apps.auth.gitlab_sync import _get_admin_client
        client = _get_admin_client()
        self.assertIsNone(client)
        mock_client_class.assert_not_called()

    @override_settings(GITLAB_SYNC_ENABLED=False)
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_get_admin_client_returns_none_when_disabled(self, mock_client_class):
        """_get_admin_client returns None when sync is disabled."""
        from apps.auth.gitlab_sync import _get_admin_client
        client = _get_admin_client()
        self.assertIsNone(client)
        mock_client_class.assert_not_called()
