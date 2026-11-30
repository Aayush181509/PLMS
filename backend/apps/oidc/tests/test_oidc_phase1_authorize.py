"""Phase 1 close-out: authorize-parameter hardening tests."""

from django.test import override_settings

from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
    REDIRECT_URI,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcAuthorizeParameterHardeningTest(OidcHardeningBaseTest):
    def _authorized_params(self, **overrides):
        params = self._auth_params(**overrides)
        from apps.auth.models import Session
        from apps.auth.tokens import create_access_token
        from django.utils import timezone

        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(self.user, session.id)
        return self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )

    def test_missing_state_is_rejected(self):
        response = self._authorized_params(state="")
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=invalid_request", response.url)

    def test_missing_nonce_is_rejected(self):
        response = self._authorized_params(nonce="")
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=invalid_request", response.url)

    def test_missing_pkce_challenge_is_rejected(self):
        response = self._authorized_params(code_challenge="", code_challenge_method="")
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=invalid_request", response.url)

    def test_unsupported_response_type_is_rejected(self):
        response = self._authorized_params(response_type="token")
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=unsupported_response_type", response.url)

    def test_prompt_none_when_logged_out_returns_login_required(self):
        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=login_required", response.url)

    def test_prompt_none_silent_redirect_when_logged_in_and_trusted(self):
        import hashlib
        import secrets

        from apps.oidc.models import IdPSession

        raw = secrets.token_urlsafe(32)
        IdPSession.objects.create(
            identity=self.user,
            pmls_session=self.client_session,
            token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            expires_at=self.client_session.expires_at,
            absolute_expires_at=self.client_session.expires_at,
        )
        self.client.cookies["__Host-plms_idp"] = raw

        response = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"{REDIRECT_URI}?code=", response.url)
        self.assertIn("state=test-state", response.url)