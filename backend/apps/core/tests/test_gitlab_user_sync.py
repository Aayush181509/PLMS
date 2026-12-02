# backend/apps/core/tests/test_gitlab_user_sync.py
import uuid
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabError
from apps.core.gitlab_users import PROVIDER, block_gitlab_user, ensure_gitlab_user
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _identity(**kw):
    data = {"email": f"u{uuid.uuid4().hex[:6]}@kings.edu.np", "name": "Sita Sharma",
            "role": "student", "is_active": True, "account_status": "ACTIVE", "email_verified": True}
    data.update(kw)
    return Identity.objects.create(**data)


@override_settings(GITLAB_SYNC_TOKEN="t")
class EnsureGitLabUserTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        p = patch("apps.core.gitlab_users.get_client", return_value=self.fake)
        p.start()
        self.addCleanup(p.stop)

    def test_creates_user_linked_to_plms_sign_in(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_user_id, user.id)
        self.assertEqual(ident.gitlab_extern_uid, str(ident.id))
        self.assertEqual(ident.gitlab_sync_status, "synced")
        self.assertEqual(self.fake.identities[user.id], (PROVIDER, str(ident.id)))

    def test_reserved_username_gets_suffix(self):
        ident = _identity(email="admin@kings.edu.np", role="admin")
        user = ensure_gitlab_user(ident)
        self.assertEqual(user.username, "admin-user")

    def test_reserved_username_collision_gets_numeric_suffix(self):
        ensure_gitlab_user(_identity(email="admin@a.edu.np", role="admin"))
        user = ensure_gitlab_user(_identity(email="admin@b.edu.np", role="admin"))
        self.assertEqual(user.username, "admin-user2")

    def test_is_idempotent(self):
        ident = _identity()
        first = ensure_gitlab_user(ident)
        second = ensure_gitlab_user(ident)
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.fake.users), 1)

    def test_links_existing_account_found_by_email(self):
        ident = _identity(email="ram@kings.edu.np")
        existing = self.fake.create_user("ram@kings.edu.np", "ram", "Ram")
        user = ensure_gitlab_user(ident)
        self.assertEqual(user.id, existing.id)
        self.assertEqual(self.fake.identities[existing.id], (PROVIDER, str(ident.id)))

    def test_admin_account_with_same_email_is_not_adopted(self):
        ident = _identity(email="root@kings.edu.np")
        admin = self.fake.create_user("root@kings.edu.np", "someadmin", "Admin")
        admin.is_admin = True
        self.assertIsNone(ensure_gitlab_user(ident))
        self.assertNotIn("link_identity", self.fake.calls)
        self.assertNotIn(admin.id, self.fake.identities)
        ident.refresh_from_db()
        self.assertIsNone(ident.gitlab_user_id)
        self.assertEqual(ident.gitlab_sync_status, "conflict")
        self.assertIn("admin", ident.gitlab_last_error)

    def test_bot_account_with_same_email_is_not_adopted(self):
        ident = _identity(email="plms-bot@kings.edu.np")
        bot = self.fake.create_user("plms-bot@kings.edu.np", "somebot", "Bot")
        bot.bot = True
        self.assertIsNone(ensure_gitlab_user(ident))
        self.assertNotIn("link_identity", self.fake.calls)
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "conflict")

    def test_reserved_username_with_same_email_is_not_adopted(self):
        ident = _identity(email="svc@kings.edu.np")
        self.fake.create_user("svc@kings.edu.np", "plms-service", "Old service")
        self.assertIsNone(ensure_gitlab_user(ident))
        self.assertNotIn("link_identity", self.fake.calls)
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "conflict")

    def test_account_linked_to_another_sub_is_not_adopted(self):
        ident = _identity(email="ram@kings.edu.np")
        other = self.fake.create_user("ram@kings.edu.np", "ram", "Ram",
                                      provider=PROVIDER, extern_uid=str(uuid.uuid4()))
        self.assertIsNone(ensure_gitlab_user(ident))
        self.assertNotIn("link_identity", self.fake.calls)
        self.assertNotEqual(self.fake.identities[other.id], (PROVIDER, str(ident.id)))
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "conflict")

    def test_unverified_identity_gets_nothing(self):
        ident = _identity(email_verified=False)
        self.fake.create_user(ident.email, "sita", "Sita")
        self.fake.calls.clear()
        self.assertIsNone(ensure_gitlab_user(ident))
        self.assertEqual(self.fake.calls, [])
        ident.refresh_from_db()
        self.assertIsNone(ident.gitlab_user_id)
        self.assertEqual(ident.gitlab_sync_status, "pending_verification")

    def test_gitlab_states_like_deactivated_are_not_unblocked(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        for state in ("deactivated", "blocked_pending_approval"):
            self.fake.users[user.id].state = state
            self.fake.calls.clear()
            self.assertIsNotNone(ensure_gitlab_user(ident))
            self.assertNotIn("unblock_user", self.fake.calls)

    def test_inactive_identity_with_deactivated_account_is_blocked(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        self.fake.users[user.id].state = "deactivated"
        ident.is_active = False
        ident.save()
        ensure_gitlab_user(ident)
        self.assertEqual(self.fake.users[user.id].state, "blocked")

    def test_previously_linked_admin_account_is_refused(self):
        # A link made before the takeover fix must not keep working.
        ident = _identity()
        bot = self.fake.create_user("plms-bot@plms.invalid", "plms-bot", "Bot",
                                    provider=PROVIDER, extern_uid=str(ident.id))
        bot.is_admin = True
        ident.gitlab_user_id = bot.id
        ident.gitlab_extern_uid = str(ident.id)
        ident.save()
        self.assertIsNone(ensure_gitlab_user(ident))
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "conflict")
        self.assertIsNone(ident.gitlab_user_id)  # the stale link is dropped

    def test_no_link_call_when_extern_uid_match_exists(self):
        ident = _identity()
        existing = self.fake.create_user(
            ident.email, "sita", "Sita", provider=PROVIDER, extern_uid=str(ident.id))
        self.fake.calls.clear()
        user = ensure_gitlab_user(ident)
        self.assertEqual(user.id, existing.id)
        self.assertNotIn("link_identity", self.fake.calls)
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_user_id, existing.id)

    def test_username_collision_gets_suffix(self):
        self.fake.create_user("other@x.np", "sita", "Other")
        user = ensure_gitlab_user(_identity(email="sita@kings.edu.np"))
        self.assertEqual(user.username, "sita2")

    def test_inactive_identity_is_blocked(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        ident.account_status = "DEACTIVATED"
        ident.save()
        ensure_gitlab_user(ident)
        self.assertEqual(self.fake.users[user.id].state, "blocked")

    def test_gitlab_error_is_recorded_not_raised(self):
        ident = _identity()
        self.fake.fail_with(GitLabError("boom", status_code=502))
        self.assertIsNone(ensure_gitlab_user(ident))
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "failed")
        self.assertIn("boom", ident.gitlab_last_error)

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_noop_when_not_configured(self):
        self.assertIsNone(ensure_gitlab_user(_identity()))
        self.assertEqual(self.fake.calls, [])

    def test_block_gitlab_user(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        block_gitlab_user(ident)
        self.assertEqual(self.fake.users[user.id].state, "blocked")

    def test_block_gitlab_user_reports_success(self):
        ident = _identity()
        ensure_gitlab_user(ident)
        self.assertTrue(block_gitlab_user(ident))
        self.assertTrue(block_gitlab_user(_identity()))  # no GitLab account: nothing to do

    def test_block_gitlab_user_reports_failure(self):
        ident = _identity()
        ensure_gitlab_user(ident)
        self.fake.fail_with(GitLabError("Network error calling GitLab: down"))
        self.assertFalse(block_gitlab_user(ident))

    def test_block_gitlab_user_missing_account_counts_as_done(self):
        ident = _identity()
        ensure_gitlab_user(ident)
        self.fake.fail_with(GitLabError("404 Not found", status_code=404))
        self.assertTrue(block_gitlab_user(ident))

    def _link_to_admin(self, ident):
        """An identity linked by older code to the bot/admin account."""
        admin = self.fake.create_user("plms-bot@plms.invalid", "plms-bot", "Bot",
                                      provider=PROVIDER, extern_uid=str(ident.id))
        admin.is_admin = True
        ident.gitlab_user_id = admin.id
        ident.gitlab_extern_uid = str(ident.id)
        ident.save()
        self.fake.calls.clear()
        return admin

    def test_block_gitlab_user_never_blocks_admin_or_bot(self):
        ident = _identity(is_active=False)
        admin = self._link_to_admin(ident)
        self.assertTrue(block_gitlab_user(ident))
        self.assertEqual(self.fake.users[admin.id].state, "active")
        self.assertNotIn("block_user", self.fake.calls)
        self.assertNotIn("revoke_all_personal_access_tokens", self.fake.calls)
        ident.refresh_from_db()
        self.assertIsNone(ident.gitlab_user_id)
        self.assertEqual(ident.gitlab_sync_status, "conflict")
        self.assertIn("admin", ident.gitlab_last_error)

    def test_unverified_leaver_linked_to_admin_does_not_block_it(self):
        ident = _identity(is_active=False, email_verified=False)
        admin = self._link_to_admin(ident)
        self.assertIsNone(ensure_gitlab_user(ident))
        self.assertEqual(self.fake.users[admin.id].state, "active")
        self.assertNotIn("revoke_all_personal_access_tokens", self.fake.calls)
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "conflict")
        self.assertIsNone(ident.gitlab_user_id)
