"""Phase 1 close-out: OIDC infra/security behaviour tests."""

from django.http import HttpResponse
from django.test import override_settings

from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
    IDP_COOKIE_KEY,
    _set_idp_cookie,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcInfraBehaviourTest(OidcHardeningBaseTest):
    @override_settings(DEBUG=True)
    def test_idp_cookie_flags_debug_mode(self):
        response = HttpResponse()
        response = _set_idp_cookie(response, "raw-idp-value")
        cookie = response.cookies["plms_idp"]
        self.assertTrue(cookie["httponly"])
        self.assertFalse(cookie["secure"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["path"], "/")
        self.assertEqual(int(cookie["max-age"]), 8 * 3600)

    def test_idp_cookie_flags_production_mode(self):
        with self.settings(DEBUG=False):
            response = HttpResponse()
            response = _set_idp_cookie(response, "raw-idp-value")
            cookie = response.cookies["__Host-plms_idp"]
            self.assertTrue(cookie["httponly"])
            self.assertTrue(cookie["secure"])
            self.assertEqual(cookie["samesite"], "Lax")
            self.assertEqual(cookie["path"], "/")
            self.assertEqual(int(cookie["max-age"]), 8 * 3600)

    def test_frame_headers_present_on_consent(self):
        from apps.auth.models import Session
        from apps.auth.tokens import create_access_token
        from django.utils import timezone

        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(self.user, session.id)
        response = self.client.get(
            "/oidc/authorize",
            self._auth_params(),
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(response.headers.get("Content-Security-Policy"), "frame-ancestors 'none'")

    def test_logout_get_is_rejected(self):
        response = self.client.get("/oidc/logout")
        self.assertEqual(response.status_code, 405)

    def test_api_does_not_accept_idp_cookie_as_bearer_auth(self):
        raw_idp, idp_session = self._create_idp_session()
        self.client.cookies["__Host-plms_idp"] = raw_idp
        response = self.client.get("/api/auth/me")
        self.assertEqual(response.status_code, 401)

    def test_trusted_client_auto_submit_consent(self):
        from apps.auth.tokens import create_access_token

        access_token, _ = create_access_token(self.user, self.client_session.id)
        response = self.client.get(
            "/oidc/authorize",
            self._auth_params(client_id="trusted-first-party"),
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("auto-submit", content)
        self.assertIn("allow", content)