"""Phase 1 close-out: password validator enforcement tests."""

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from django.contrib.auth.hashers import make_password

from apps.auth.models import Credential, Identity, Session
from apps.auth.tokens import create_access_token, session_expiry


@override_settings(REDIS_URL="")
class PasswordValidatorEnforcementTest(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = Identity.objects.create(
            email="admin-plms.local",
            name="Admin",
            role="admin",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )
        self.admin_session = Session.objects.create(
            identity=self.admin,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        self.admin_token, _ = create_access_token(self.admin, self.admin_session.id)
        self.admin_headers = {"HTTP_AUTHORIZATION": f"Bearer {self.admin_token}"}

    def test_register_rejects_weak_password(self):
        response = self.client.post(
            "/api/auth/register",
            data={
                "email": "new-user-plms@example.com",
                "password": "weakpass",
                "name": "New User",
                "role": "student",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_change_password_rejects_weak_password(self):
        identity = Identity.objects.create(
            email="changepw-plms@example.com",
            name="Change PW",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )
        credential = Credential.objects.create(
            identity=identity,
            credential_type="PASSWORD",
            secret_hash=make_password("OldPassword12345!"),
        )
        session = Session.objects.create(
            identity=identity,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        token, _ = create_access_token(identity, session.id)
        response = self.client.post(
            "/api/auth/change-password",
            data={"currentPassword": "OldPassword12345!", "newPassword": "weakpass"},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        self.assertEqual(response.status_code, 400)
        credential.refresh_from_db()
        self.assertNotEqual(credential.secret_hash, "weakpass")