"""Shared fixtures for the Phase 1 OIDC hardening regression tests."""

import hashlib
import secrets
from datetime import timedelta

from django.http import HttpResponse
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.oidc.models import AuthorizationCode, IdPSession, OIDCClient, OIDCToken, OIDCKey
from apps.oidc.views import IDP_COOKIE_KEY, _set_idp_cookie


REDIRECT_URI = "http://localhost:8929/users/auth/openid_connect/callback"
FRONTEND_LOGIN_URL = "http://localhost:5173/login"

OIDC_TEST_SETTINGS = dict(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    FRONTEND_URL="http://localhost:5173",
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[
        {
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "DIRS": ["C:/Users/Dell/bidding/plms/plms-app/backend/templates"],
            "APP_DIRS": True,
            "OPTIONS": {
                "context_processors": [
                    "django.template.context_processors.debug",
                    "django.template.context_processors.request",
                ],
            },
        },
    ],
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcHardeningBaseTest(TestCase):
    """Shared fixtures for the Phase 1 OIDC hardening regression tests."""

    def setUp(self):
        self.client = Client()
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab",
            client_id="gitlab",
            client_secret="test-secret-123",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
            is_trusted=True,
        )
        self.trusted_client = OIDCClient.objects.create(
            name="Trusted First-Party",
            client_id="trusted-first-party",
            client_secret="trusted-secret-123",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
            is_trusted=True,
        )
        self.user = Identity.objects.create(
            email="test@example.com",
            name="Test User",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )
        self.client_session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )

    def _auth_header(self):
        access_token, _ = create_access_token(self.user, self.client_session.id)
        return {"HTTP_AUTHORIZATION": f"Bearer {access_token}"}

    def _auth_params(self, **overrides):
        params = {
            "client_id": "gitlab",
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "test-state",
            "nonce": "test-nonce",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
        }
        params.update(overrides)
        return params

    def _create_idp_session(self, identity=None, idle_minutes=30, absolute_hours=8, revoked=False):
        identity = identity or self.user
        pmls_session = Session.objects.create(
            identity=identity,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        raw = secrets.token_urlsafe(32)
        idp_session = IdPSession.objects.create(
            identity=identity,
            pmls_session=pmls_session,
            token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            expires_at=timezone.now() + timezone.timedelta(minutes=idle_minutes),
            absolute_expires_at=timezone.now() + timezone.timedelta(hours=absolute_hours),
        )
        if revoked:
            idp_session.revoke("SESSION_REVOKED")
        return raw, idp_session

    def _make_authorization_code(self, raw_code, client=None, user=None, redirect_uri=REDIRECT_URI, expires_at=None, is_used=False):
        code = AuthorizationCode.objects.create(
            code=AuthorizationCode.hash_code(raw_code),
            client=client or self.oidc_client,
            user=user or self.user,
            redirect_uri=redirect_uri,
            scope="openid profile email",
            code_challenge="",
            code_challenge_method="",
            nonce="test-nonce",
            expires_at=expires_at or timezone.now() + timezone.timedelta(minutes=10),
            is_used=is_used,
        )
        return code
