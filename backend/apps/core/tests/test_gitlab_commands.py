"""
Tests for GitLab management commands: backfill, reconcile, process_gitlab_outbox.
"""

import uuid
from unittest.mock import patch, MagicMock
from django.test import TestCase, override_settings
from django.core.management import call_command
from io import StringIO

from apps.auth.models import Identity
from apps.core.models import GitLabOutbox, GitLabOutboxEvent
from apps.core.gitlab_client import GitLabError, GitLabUser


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
class GitLabBackfillCommandTest(TestCase):
    """Tests for gitlab_backfill management command."""

    def setUp(self):
        self.org = _identity(email="org@test.com", name="Org User", role="organization")

    @patch("apps.core.gitlab_users.get_client")
    def test_backfill_dry_run_shows_what_would_be_done(self, mock_get_client):
        """--dry-run shows what would be done without making changes."""
        mock_client = MagicMock()
        mock_client.find_user_by_email.return_value = None
        mock_client.find_user_by_id.return_value = None
        mock_client.find_user_by_username.return_value = None
        mock_client.create_user.return_value = GitLabUser(
            999, "testuser", "user@test.com", "Test User", "active", "http://localhost:8929/testuser"
        )
        mock_get_client.return_value = mock_client

        # Create identities without GitLab users
        user1 = _identity(email="user1@test.com", name="User One")
        user2 = _identity(email="user2@test.com", name="User Two")

        out = StringIO()
        call_command("gitlab_backfill", dry_run=True, stdout=out)

        output = out.getvalue()
        self.assertIn("DRY RUN", output)
        self.assertIn("user1@test.com", output)
        self.assertIn("user2@test.com", output)

        # No users should be created in dry-run
        user1.refresh_from_db()
        user2.refresh_from_db()
        self.assertIsNone(user1.gitlab_user_id)
        self.assertIsNone(user2.gitlab_user_id)

    @patch("apps.core.gitlab_users.get_client")
    def test_backfill_apply_creates_users(self, mock_get_client):
        """--apply actually creates GitLab users."""
        mock_client = MagicMock()
        mock_client.find_user_by_email.return_value = None
        mock_client.find_user_by_id.return_value = None
        mock_client.find_user_by_username.return_value = None
        mock_client.create_user.return_value = GitLabUser(
            999, "testuser", "user@test.com", "Test User", "active", "http://localhost:8929/testuser"
        )
        mock_get_client.return_value = mock_client

        user = _identity(email="apply@test.com", name="Apply User")

        out = StringIO()
        call_command("gitlab_backfill", apply=True, dry_run=False, stdout=out)

        output = out.getvalue()
        self.assertIn("APPLY", output)
        self.assertIn("Created:", output)

        user.refresh_from_db()
        self.assertIsNotNone(user.gitlab_user_id)
        self.assertEqual(user.gitlab_user_id, 999)

    @patch("apps.core.gitlab_users.get_client")
    def test_backfill_skips_already_linked(self, mock_get_client):
        """Backfill skips users already linked to GitLab."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        user = _identity(email="linked@test.com", name="Linked User")
        user.gitlab_user_id = 123
        user.gitlab_username = "existinguser"
        user.save()

        out = StringIO()
        call_command("gitlab_backfill", apply=True, dry_run=False, stdout=out)

        output = out.getvalue()
        self.assertIn("Skipped (already linked): 1", output)

        # Should not call create_user
        mock_client.create_user.assert_not_called()

    @patch("apps.core.gitlab_users.get_client")
    def test_backfill_handles_gitlab_error_gracefully(self, mock_get_client):
        """Backfill handles GitLab errors without crashing."""
        mock_client = MagicMock()
        mock_client.find_user_by_email.side_effect = GitLabError("GitLab down", status_code=500)
        mock_get_client.return_value = mock_client

        user = _identity(email="error@test.com", name="Error User")

        out = StringIO()
        call_command("gitlab_backfill", apply=True, dry_run=False, stdout=out)

        output = out.getvalue()
        self.assertIn("Failed:", output)
        self.assertIn("Error:", output)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class GitLabReconcileCommandTest(TestCase):
    """Tests for gitlab_reconcile management command."""

    def setUp(self):
        self.org = _identity(email="org@test.com", name="Org User", role="organization")

    @patch("apps.core.gitlab_users.get_client")
    def test_reconcile_requires_at_least_one_fix_flag(self, mock_get_client):
        """Reconcile requires at least one of --fix-blocks, --fix-memberships, --fix-failed."""
        mock_get_client.return_value = MagicMock()

        out = StringIO()
        # Should fail without any fix flags
        with self.assertRaises(SystemExit):
            call_command("gitlab_reconcile", apply=True, dry_run=False, stdout=out)

    @patch("apps.core.gitlab_users.get_client")
    def test_reconcile_fix_blocks_unblocks_active_users(self, mock_get_client):
        """--fix-blocks unblocks active users and blocks inactive ones."""
        mock_client = MagicMock()
        mock_client.find_user_by_id.side_effect = [
            GitLabUser(1, "activeuser", "active@test.com", "Active User", "blocked", "http://localhost:8929/activeuser"),
            GitLabUser(2, "inactiveuser", "inactive@test.com", "Inactive User", "active", "http://localhost:8929/inactiveuser"),
        ]
        mock_get_client.return_value = mock_client

        active_user = _identity(email="active@test.com", name="Active User", is_active=True, account_status="ACTIVE")
        active_user.gitlab_user_id = 1
        active_user.save()

        inactive_user = _identity(email="inactive@test.com", name="Inactive User", is_active=False, account_status="DEACTIVATED")
        inactive_user.gitlab_user_id = 2
        inactive_user.save()

        out = StringIO()
        call_command("gitlab_reconcile", apply=True, dry_run=False, fix_blocks=True, stdout=out)

        output = out.getvalue()
        self.assertIn("Fixed stale blocks: 2", output)
        mock_client.unblock_user.assert_called_once_with(1)
        mock_client.block_user.assert_called_once_with(2)

    @patch("apps.core.gitlab_users.get_client")
    def test_reconcile_fix_memberships_syncs_project_members(self, mock_get_client):
        """--fix-memberships syncs project memberships with GitLab."""
        from apps.core import models

        mock_client = MagicMock()
        mock_client._call.return_value = []  # No existing members
        mock_get_client.return_value = mock_client

        org = models.Organization.objects.create(
            name="Test Org", slug="test-org", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        faculty = _identity(email="faculty@test.com", name="Faculty", role="faculty", org_id=org.slug)
        student = _identity(email="student@test.com", name="Student", role="student", org_id=org.slug)

        project = models.Project.objects.create(
            org=org,
            title="Test Project",
            owner=faculty,
            start_date="2026-01-01",
            end_date="2026-12-31",
            repo_status=models.RepoStatus.READY,
            gitlab_project_id=12345,
            firestore_id=str(uuid.uuid4()),
        )
        models.ProjectMember.objects.create(
            project=project,
            member=student,
            role=models.ProjectMemberRole.DEVELOPER,
            repo_access=models.RepoAccessLevel.WRITE,
            joined_at="2026-01-01",
        )

        out = StringIO()
        call_command("gitlab_reconcile", apply=True, dry_run=False, fix_memberships=True, stdout=out)

        output = out.getvalue()
        self.assertIn("Fixed membership drift", output)
        mock_client.set_member.assert_called()

    @patch("apps.core.gitlab_users.get_client")
    def test_reconcile_fix_failed_retries_dead_letter(self, mock_get_client):
        """--fix-failed retries dead_letter outbox events."""
        mock_get_client.return_value = MagicMock()

        # Create a dead_letter outbox event
        event = GitLabOutbox.objects.create(
            event_type=GitLabOutboxEvent.CREATE_USER,
            payload={"identity_id": "test"},
            status="dead_letter",
            attempts=5,
            last_error="Previous error",
        )

        out = StringIO()
        call_command("gitlab_reconcile", apply=True, dry_run=False, fix_failed=True, stdout=out)

        output = out.getvalue()
        self.assertIn("Retried failed syncs:", output)

        event.refresh_from_db()
        self.assertEqual(event.status, "pending")
        self.assertEqual(event.attempts, 0)


@override_settings(GITLAB_SYNC_TOKEN="test-sync-token")
class ProcessGitLabOutboxCommandTest(TestCase):
    """Tests for process_gitlab_outbox management command."""

    def setUp(self):
        self.identity = _identity(email="outbox@test.com", name="Outbox User")

    @patch("apps.core.management.commands.process_gitlab_outbox.get_client")
    def test_process_outbox_processes_pending_events(self, mock_get_client):
        """Outbox processor processes pending events."""
        mock_client = MagicMock()
        mock_client.create_user.return_value = GitLabUser(
            999, "testuser", "outbox@test.com", "Outbox User", "active", "http://localhost:8929/testuser"
        )
        mock_get_client.return_value = mock_client

        # Create a pending outbox event
        event = GitLabOutbox.objects.create(
            event_type=GitLabOutboxEvent.CREATE_USER,
            payload={
                "identity_id": str(self.identity.id),
                "email": self.identity.email,
                "username": "outboxuser",
                "name": "Outbox User",
                "extern_uid": f"openid_connect:{self.identity.id}",
            },
            status="pending",
        )

        out = StringIO()
        call_command("process_gitlab_outbox", batch_size=10, once=True, stdout=out)

        output = out.getvalue()
        self.assertIn("Completed outbox event", output)

        event.refresh_from_db()
        self.assertEqual(event.status, "completed")

    @patch("apps.core.management.commands.process_gitlab_outbox.get_client")
    def test_process_outbox_retries_on_failure(self, mock_get_client):
        """Outbox processor retries failed events with exponential backoff."""
        mock_client = MagicMock()
        mock_client.create_user.side_effect = GitLabError("GitLab down", status_code=500)
        mock_get_client.return_value = mock_client

        event = GitLabOutbox.objects.create(
            event_type=GitLabOutboxEvent.CREATE_USER,
            payload={
                "identity_id": str(self.identity.id),
                "email": self.identity.email,
                "username": "outboxuser",
                "name": "Outbox User",
                "extern_uid": f"openid_connect:{self.identity.id}",
            },
            status="pending",
            max_attempts=3,
        )

        out = StringIO()
        call_command("process_gitlab_outbox", batch_size=10, once=True, stdout=out)

        event.refresh_from_db()
        self.assertEqual(event.status, "failed")
        self.assertEqual(event.attempts, 1)
        self.assertIsNotNone(event.next_retry_at)

    @patch("apps.core.management.commands.process_gitlab_outbox.get_client")
    def test_process_outbox_dead_letter_after_max_attempts(self, mock_get_client):
        """Outbox processor moves to dead_letter after max attempts."""
        mock_client = MagicMock()
        mock_client.create_user.side_effect = GitLabError("GitLab down", status_code=500)
        mock_get_client.return_value = mock_client

        event = GitLabOutbox.objects.create(
            event_type=GitLabOutboxEvent.CREATE_USER,
            payload={
                "identity_id": str(self.identity.id),
                "email": self.identity.email,
                "username": "outboxuser",
                "name": "Outbox User",
                "extern_uid": f"openid_connect:{self.identity.id}",
            },
            status="pending",
            max_attempts=1,  # Only 1 attempt allowed
        )

        out = StringIO()
        call_command("process_gitlab_outbox", batch_size=10, once=True, stdout=out)

        event.refresh_from_db()
        self.assertEqual(event.status, "dead_letter")
        self.assertEqual(event.attempts, 1)

    @patch("apps.core.management.commands.process_gitlab_outbox.get_client")
    def test_process_outbox_skips_completed_events(self, mock_get_client):
        """Outbox processor skips already completed events."""
        mock_get_client.return_value = MagicMock()

        GitLabOutbox.objects.create(
            event_type=GitLabOutboxEvent.CREATE_USER,
            payload={"identity_id": str(self.identity.id)},
            status="completed",
        )

        out = StringIO()
        call_command("process_gitlab_outbox", batch_size=10, once=True, stdout=out)

        output = out.getvalue()
        # Should not process completed events, so no "Completed outbox event" in output
        # The output should just show startup message
        self.assertIn("Starting GitLab outbox processor", output)
        self.assertNotIn("Completed outbox event", output)