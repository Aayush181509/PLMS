"""Phase 1 close-out: rate-limit behaviour tests."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Identity


@override_settings(REDIS_URL="")
class LoginRateLimitTest(TestCase):
    def setUp(self):
        cache.clear()
        self.identity = Identity.objects.create(
            email="ratelimit-plms@example.com",
            name="RL User",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )

    def _login(self, email="ratelimit-plms@example.com", password="WrongPassword123!"):
        return self.client.post(
            "/api/auth/login",
            data={"email": email, "password": password},
            content_type="application/json",
        )

    def test_login_rate_limited_after_configured_attempts(self):
        statuses = []
        for _ in range(6):
            response = self._login()
            statuses.append(response.status_code)
        self.assertEqual(statuses[0], 401)
        self.assertEqual(statuses[-1], 429)

    def test_login_lockout_after_max_failed_attempts(self):
        last_status = None
        for _ in range(5):
            last_status = self._login().status_code
            if last_status == 429:
                break
        self.identity.refresh_from_db()
        self.assertEqual(self.identity.account_status, "LOCKED")