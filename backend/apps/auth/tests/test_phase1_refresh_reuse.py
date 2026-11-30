"""Phase 1 close-out: refresh token rotation + reuse detection tests."""

from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Identity, RefreshToken, Session
from apps.auth.tokens import hash_refresh_token


@override_settings(REDIS_URL="")
class RefreshRotationReuseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.identity = Identity.objects.create(
            email="refresh-plms@example.com",
            name="Refresh User",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )
        self.session = Session.objects.create(
            identity=self.identity,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        self.refresh = RefreshToken.objects.create(
            session=self.session,
            token_hash=hash_refresh_token("refresh-raw-abc"),
            expires_at=timezone.now() + timezone.timedelta(days=7),
        )

    def _refresh(self, token):
        return self.client.post(
            "/api/auth/refresh",
            data={"refreshToken": token},
            content_type="application/json",
        )

    def test_refresh_rotates_and_reuse_within_grace_is_409(self):
        first = self._refresh("refresh-raw-abc")
        self.assertEqual(first.status_code, 200)
        self.assertIn("accessToken", first.json())

        self.client.cookies.clear()
        second = self._refresh("refresh-raw-abc")
        self.assertEqual(second.status_code, 409)