"""
Integration tests for GitLab user sync on identity creation.

Tests that sync_identity is called from:
- /api/auth/register (self-registration)
- /api/auth/invite with password (admin direct create)
- /api/core/organizations (create organization)
- seed_accounts management command
"""

import uuid
from unittest.mock import patch, MagicMock
from django.test import TestCase, Client, override_settings
from django.core.cache import cache
from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core.gitlab_client import GitLabUser, GitLabError
from apps.core.models import Organization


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


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class RegisterGitLabSyncTest(TestCase):
    """Tests for GitLab sync on self-registration."""

    def setUp(self):
        cache.clear()
        self.client = Client()

    def _make_mock_client(self):
        mock_client = MagicMock()
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "testuser", "newuser@example.com", "New User", "active", "http://localhost:8929/testuser"))
        mock_client._call = MagicMock()
        return mock_client

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_register_creates_gitlab_user(self, mock_client_class):
        """Self-registration creates a GitLab user."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        resp = self.client.post(
            "/api/auth/register",
            data={"email": "newuser@example.com", "name": "New User", "password": "ValidPass12345!", "role": "student"},
            content_type="application/json",
        )

        self.assertEqual(resp.status_code, 200)
        identity = Identity.objects.get(email="newuser@example.com")
        self.assertEqual(identity.gitlab_user_id, 999)
        self.assertEqual(identity.gitlab_username, "testuser")
        mock_client.create_user.assert_called_once()

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_register_links_existing_gitlab_user(self, mock_client_class):
        """Self-registration links to existing GitLab user by email."""
        mock_client = self._make_mock_client()
        mock_client.find_user_by_email = MagicMock(return_value=GitLabUser(42, "existinguser", "newuser@example.com", "Existing User", "active", "http://localhost:8929/existinguser"))
        mock_client_class.return_value = mock_client

        resp = self.client.post(
            "/api/auth/register",
            data={"email": "newuser@example.com", "name": "New User", "password": "ValidPass12345!", "role": "student"},
            content_type="application/json",
        )

        self.assertEqual(resp.status_code, 200)
        identity = Identity.objects.get(email="newuser@example.com")
        self.assertEqual(identity.gitlab_user_id, 42)
        self.assertEqual(identity.gitlab_username, "existinguser")
        mock_client.create_user.assert_not_called()

    @override_settings(GITLAB_SYNC_ENABLED=False)
    def test_register_works_without_gitlab_sync(self):
        """Self-registration works when GitLab sync is disabled."""
        resp = self.client.post(
            "/api/auth/register",
            data={"email": "newuser@example.com", "name": "New User", "password": "ValidPass12345!", "role": "student"},
            content_type="application/json",
        )

        self.assertEqual(resp.status_code, 200)
        identity = Identity.objects.get(email="newuser@example.com")
        self.assertIsNone(identity.gitlab_user_id)
        self.assertEqual(identity.gitlab_username, "")

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_register_gitlab_failure_does_not_break_signup(self, mock_client_class):
        """GitLab failure during registration does not break PLMS signup."""
        mock_client = MagicMock()
        mock_client.find_user_by_email = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client.find_user_by_id = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(side_effect=GitLabError("GitLab down", status_code=500))
        mock_client._call = MagicMock()
        mock_client_class.return_value = mock_client

        resp = self.client.post(
            "/api/auth/register",
            data={"email": "newuser@example.com", "name": "New User", "password": "ValidPass12345!", "role": "student"},
            content_type="application/json",
        )

        # Registration should still succeed
        self.assertEqual(resp.status_code, 200)
        identity = Identity.objects.get(email="newuser@example.com")
        self.assertIsNone(identity.gitlab_user_id)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class InviteDirectCreateGitLabSyncTest(TestCase):
    """Tests for GitLab sync on admin direct create (invite with password)."""

    def setUp(self):
        cache.clear()
        self.client = Client()
        self.admin = _identity(email="admin@plms.local", name="Admin", role="admin")
        self.admin_headers = _auth_header(self.client, self.admin)

    def _make_mock_client(self):
        mock_client = MagicMock()
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "inviteduser", "invited@example.com", "Invited User", "active", "http://localhost:8929/inviteduser"))
        mock_client._call = MagicMock()
        return mock_client

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_invite_with_password_creates_gitlab_user(self, mock_client_class):
        """Admin invite with password creates GitLab user immediately."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        resp = self.client.post(
            "/api/auth/invite",
            data={"email": "invited@example.com", "name": "Invited User", "role": "student", "password": "ValidPass12345!"},
            content_type="application/json",
            **self.admin_headers,
        )

        self.assertEqual(resp.status_code, 200)
        identity = Identity.objects.get(email="invited@example.com")
        self.assertEqual(identity.gitlab_user_id, 999)
        self.assertEqual(identity.gitlab_username, "inviteduser")
        mock_client.create_user.assert_called_once()

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_invite_without_password_defers_gitlab_sync(self, mock_client_class):
        """Admin invite WITHOUT password defers GitLab sync until set-password."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        with patch("apps.auth.api.send_invite_email", return_value=True):
            resp = self.client.post(
                "/api/auth/invite",
                data={"email": "invited@example.com", "name": "Invited User", "role": "student"},
                content_type="application/json",
                **self.admin_headers,
            )

        self.assertEqual(resp.status_code, 200)
        identity = Identity.objects.get(email="invited@example.com")
        # User is not active yet, GitLab sync happens at set-password
        self.assertFalse(identity.is_active)
        # But sync_identity is NOT called yet (will be called at set-password)
        # The invite flow without password creates inactive user
        # We just verify the user was created
        self.assertIsNotNone(identity.id)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class OrganizationCreateGitLabSyncTest(TestCase):
    """Tests for GitLab sync on organization creation."""

    def setUp(self):
        cache.clear()
        self.client = Client()
        self.admin = _identity(email="admin@plms.local", name="Admin", role="admin")
        self.admin_headers = _auth_header(self.client, self.admin)

    def _make_mock_client(self):
        mock_client = MagicMock()
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "orguser", "org@example.com", "Test Org", "active", "http://localhost:8929/orguser"))
        mock_client._call = MagicMock()
        return mock_client

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_create_organization_creates_gitlab_user_for_org_identity(self, mock_client_class):
        """Creating an organization creates GitLab user for the org identity."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        resp = self.client.post(
            "/api/core/organizations",
            data={"name": "Test Org", "slug": "test-org", "email": "org@example.com", "is_verified": True},
            content_type="application/json",
            **self.admin_headers,
        )

        self.assertEqual(resp.status_code, 200)
        org_identity = Identity.objects.get(email="org@example.com", role="organization")
        self.assertEqual(org_identity.gitlab_user_id, 999)
        self.assertEqual(org_identity.gitlab_username, "orguser")
        mock_client.create_user.assert_called_once()

    @override_settings(GITLAB_SYNC_ENABLED=False)
    def test_create_organization_works_without_gitlab_sync(self):
        """Organization creation works when GitLab sync is disabled."""
        resp = self.client.post(
            "/api/core/organizations",
            data={"name": "Test Org", "slug": "test-org", "email": "org@example.com", "is_verified": True},
            content_type="application/json",
            **self.admin_headers,
        )

        self.assertEqual(resp.status_code, 200)
        org_identity = Identity.objects.get(email="org@example.com", role="organization")
        self.assertIsNone(org_identity.gitlab_user_id)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class SeedAccountsGitLabSyncTest(TestCase):
    """Tests for GitLab sync in seed_accounts management command."""

    def _make_mock_client(self):
        mock_client = MagicMock()
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(return_value=GitLabUser(999, "adminuser", "admin@plms.edu", "Superadmin", "active", "http://localhost:8929/adminuser"))
        mock_client._call = MagicMock()
        return mock_client

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.auth.gitlab_sync.GitLabClient")
    def test_seed_accounts_creates_gitlab_users(self, mock_client_class):
        """seed_accounts command creates GitLab users for seeded accounts."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        from django.core.management import call_command
        from io import StringIO

        out = StringIO()
        call_command("seed_accounts", "--password", "testpass123", stdout=out)

        output = out.getvalue()
        self.assertIn("OK    admin@plms.edu", output)
        self.assertIn("OK    faculty@plms.edu", output)

        admin_identity = Identity.objects.get(email="admin@plms.edu")
        self.assertEqual(admin_identity.gitlab_user_id, 999)

    @override_settings(GITLAB_SYNC_ENABLED=False)
    def test_seed_accounts_works_without_gitlab_sync(self):
        """seed_accounts works when GitLab sync is disabled."""
        from django.core.management import call_command
        from io import StringIO

        out = StringIO()
        call_command("seed_accounts", "--password", "testpass123", stdout=out)

        admin_identity = Identity.objects.get(email="admin@plms.edu")
        self.assertIsNone(admin_identity.gitlab_user_id)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class SyncGitLabUsersCommandTest(TestCase):
    """Tests for sync_gitlab_users management command."""

    def setUp(self):
        self.identity1 = _identity(email="user1@example.com", name="User One", role="student")
        self.identity2 = _identity(email="user2@example.com", name="User Two", role="faculty")

    def _make_mock_client(self):
        mock_client = MagicMock()
        mock_client.find_user_by_email = MagicMock(return_value=None)
        mock_client.find_user_by_id = MagicMock(return_value=None)
        mock_client.find_user_by_username = MagicMock(return_value=None)
        mock_client.create_user = MagicMock(side_effect=[
            GitLabUser(100, "userone", "user1@example.com", "User One", "active", "http://localhost:8929/userone"),
            GitLabUser(101, "usertwo", "user2@example.com", "User Two", "active", "http://localhost:8929/usertwo"),
        ])
        mock_client._call = MagicMock()
        return mock_client

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.core.gitlab_client.GitLabClient")
    def test_sync_gitlab_users_command_creates_users(self, mock_client_class):
        """sync_gitlab_users command creates GitLab users for unlinked identities."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        from django.core.management import call_command
        from io import StringIO

        out = StringIO()
        call_command("sync_gitlab_users", stdout=out)

        output = out.getvalue()
        self.assertIn("created (id=100)", output)
        self.assertIn("created (id=101)", output)

        self.identity1.refresh_from_db()
        self.identity2.refresh_from_db()
        self.assertEqual(self.identity1.gitlab_user_id, 100)
        self.assertEqual(self.identity2.gitlab_user_id, 101)

    @override_settings(GITLAB_SYNC_ENABLED=True, GITLAB_ADMIN_TOKEN="test-admin-token")
    @patch("apps.core.gitlab_client.GitLabClient")
    def test_sync_gitlab_users_command_dry_run(self, mock_client_class):
        """sync_gitlab_users --dry-run lists identities without making changes."""
        mock_client = self._make_mock_client()
        mock_client_class.return_value = mock_client

        from django.core.management import call_command
        from io import StringIO

        out = StringIO()
        call_command("sync_gitlab_users", "--dry-run", stdout=out)

        output = out.getvalue()
        self.assertIn("Dry run - no changes made", output)
        self.identity1.refresh_from_db()
        self.assertIsNone(self.identity1.gitlab_user_id)

    @override_settings(GITLAB_SYNC_ENABLED=False)
    def test_sync_gitlab_users_command_respects_disabled_flag(self):
        """sync_gitlab_users exits early when GITLAB_SYNC_ENABLED=False."""
        from django.core.management import call_command
        from io import StringIO

        out = StringIO()
        call_command("sync_gitlab_users", stdout=out)

        output = out.getvalue()
        self.assertIn("GitLab sync is disabled", output)
        self.identity1.refresh_from_db()
        self.assertIsNone(self.identity1.gitlab_user_id)