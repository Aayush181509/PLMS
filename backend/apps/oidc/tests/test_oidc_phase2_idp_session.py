"""Phase 2: IdP session cookie + trusted-client design tests."""

from datetime import timedelta

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Credential, Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.oidc.models import IdPSession, OIDCClient
from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
    REDIRECT_URI,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcPhase2IdpSessionTest(OidcHardeningBaseTest):
    def test_logged_out_authorize_stores_request_and_resumes(self):
        response = self.client.get("/oidc/authorize", self._auth_params())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.url)
        self.assertIn("return_to", response.url)
        pending = self.client.session.get("oidc_pending_auth_requests")
        self.assertTrue(pending)
        resume_token = next(iter(pending))
        resume = self.client.get(f"/oidc/resume/{resume_token}")
        self.assertEqual(resume.status_code, 302)
        self.assertIn("/oidc/authorize?", resume.url)
        self.assertIn("client_id=gitlab", resume.url)

    def test_revoked_idp_session_blocks_silent_code(self):
        raw, idp_session = self._create_idp_session(revoked=True)
        self.client.cookies["__Host-plms_idp"] = raw
        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=login_required", response.url)

    def test_deactivated_user_gets_no_code(self):
        user = Identity.objects.create(
            email="idp-deactivated@example.com",
            name="Deactivated",
            role="student",
            is_active=False,
            email_verified=True,
            account_status="DEACTIVATED",
        )
        raw, idp_session = self._create_idp_session(identity=user)
        self.client.cookies["__Host-plms_idp"] = raw
        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=login_required", response.url)

    def test_locked_user_gets_no_code(self):
        user = Identity.objects.create(
            email="idp-locked@example.com",
            name="Locked",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="LOCKED",
        )
        raw, idp_session = self._create_idp_session(identity=user)
        self.client.cookies["__Host-plms_idp"] = raw
        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=login_required", response.url)

    def test_idp_session_idle_expiry(self):
        raw, idp_session = self._create_idp_session(idle_minutes=-5)
        self.client.cookies["__Host-plms_idp"] = raw
        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=login_required", response.url)

    def test_idp_session_absolute_expiry(self):
        raw, idp_session = self._create_idp_session(absolute_hours=-1)
        self.client.cookies["__Host-plms_idp"] = raw
        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=login_required", response.url)

    def test_idp_session_rotates_at_login(self):
        user = Identity.objects.create(
            email="idp-rotate@example.com",
            name="Rotate",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )
        Credential.objects.create(
            identity=user,
            credential_type="PASSWORD",
            secret_hash=make_password("Passw0rd!xyz"),
        )
        first_session = Session.objects.create(
            identity=user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        first = self.client.post(
            "/api/auth/login",
            data={"email": "idp-rotate@example.com", "password": "Passw0rd!xyz"},
            content_type="application/json",
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(IdPSession.objects.filter(identity=user, revoked_at__isnull=True).count(), 1)

        second = self.client.post(
            "/api/auth/login",
            data={"email": "idp-rotate@example.com", "password": "Passw0rd!xyz"},
            content_type="application/json",
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(IdPSession.objects.filter(identity=user, revoked_at__isnull=True).count(), 1)
        active = IdPSession.objects.filter(identity=user, revoked_at__isnull=True)
        self.assertEqual(active.count(), 1)
        self.assertNotEqual(str(active.first().pmls_session_id), str(first_session.id))

    def test_untrusted_client_still_shows_consent(self):
        third_party = OIDCClient.objects.create(
            name="Third Party",
            client_id="third-party-client",
            client_secret="third-secret",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
            is_trusted=False,
        )
        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(self.user, session.id)
        response = self.client.get(
            "/oidc/authorize",
            self._auth_params(client_id="third-party-client"),
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("requesting access", response.content.decode())