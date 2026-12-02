"""PLMS accounts must never be able to claim GitLab service/admin accounts.

Service accounts use reserved domains (plms-bot@plms.invalid); registration and
invites refuse those domains, and GitLab accounts are only made or linked once
the email is verified.
"""
import hashlib
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry

RESERVED = ["plms-bot@plms.invalid", "root@gitlab.local", "x@host.localhost", "y@example.test",
            "Z@Sub.Domain.INVALID"]


@override_settings(RATE_LIMIT_ENABLED=False)
class ReservedEmailDomainTest(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = Identity.objects.create(email="boss@kings.edu.np", name="A", role="admin",
                                             email_verified=True)
        session = Session.objects.create(identity=self.admin, expires_at=session_expiry())
        token, _ = create_access_token(self.admin, session.id)
        self.headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def test_register_rejects_reserved_domains(self):
        for email in RESERVED:
            resp = self.client.post("/api/auth/register", data={
                "email": email, "password": "Str0ng-Passw0rd!xyz", "name": "X", "role": "student",
            }, content_type="application/json")
            self.assertEqual(resp.status_code, 422, email)
        self.assertFalse(Identity.objects.exclude(pk=self.admin.pk).exists())

    def test_invite_rejects_reserved_domains(self):
        for email in RESERVED:
            for extra in ({}, {"password": "Str0ng-Passw0rd!xyz"}):
                with patch("apps.auth.api.send_invite_email", return_value=True):
                    resp = self.client.post("/api/auth/invite", data={
                        "email": email, "name": "X", "role": "student", **extra,
                    }, content_type="application/json", **self.headers)
                self.assertEqual(resp.status_code, 422, (email, extra))
        self.assertFalse(Identity.objects.exclude(pk=self.admin.pk).exists())

    def test_create_organization_rejects_reserved_domain(self):
        with patch("apps.core.api.send_invite_email", return_value=True):
            resp = self.client.post("/api/core/organizations", data={
                "name": "Evil", "slug": "evil", "email": "plms-bot@plms.invalid",
            }, content_type="application/json", **self.headers)
        self.assertEqual(resp.status_code, 422)
        self.assertFalse(Identity.objects.filter(email="plms-bot@plms.invalid").exists())

    def test_normal_domain_still_allowed(self):
        resp = self.client.post("/api/auth/register", data={
            "email": "student@kings.edu.np", "password": "Str0ng-Passw0rd!xyz", "name": "S", "role": "student",
        }, content_type="application/json")
        self.assertEqual(resp.status_code, 200, resp.content)


@override_settings(RATE_LIMIT_ENABLED=False)
class GitLabAfterVerificationTest(TestCase):
    def test_register_does_not_touch_gitlab_until_email_verified(self):
        with patch("apps.core.gitlab_users.get_client") as get_client, \
                override_settings(GITLAB_SYNC_TOKEN="t"):
            resp = self.client.post("/api/auth/register", data={
                "email": "new@kings.edu.np", "password": "Str0ng-Passw0rd!xyz", "name": "N", "role": "student",
            }, content_type="application/json")
        self.assertEqual(resp.status_code, 200, resp.content)
        get_client.assert_not_called()
        ident = Identity.objects.get(email="new@kings.edu.np")
        self.assertIsNone(ident.gitlab_user_id)

    def test_verify_email_provisions_gitlab_account(self):
        raw = "verify-token"
        ident = Identity.objects.create(
            email="v@kings.edu.np", name="V", role="student", email_verified=False,
            email_verification_token=hashlib.sha256(raw.encode()).hexdigest(),
            email_verification_expires_at=timezone.now() + timezone.timedelta(hours=1))
        with patch("apps.auth.api.ensure_gitlab_user") as mock_ensure:
            resp = self.client.get(f"/api/auth/verify-email?token={raw}")
        self.assertEqual(resp.status_code, 200, resp.content)
        mock_ensure.assert_called_once()
        called_with = mock_ensure.call_args[0][0]
        self.assertEqual(called_with.id, ident.id)
        self.assertTrue(called_with.email_verified)
