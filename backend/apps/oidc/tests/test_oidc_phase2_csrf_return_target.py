"""Phase 2 tests: CSRF on login/consent POST, same-site CSRF, return-target safety."""

from urllib.parse import urlparse, parse_qs

from django.test import Client
from django.test import override_settings

from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
    REDIRECT_URI,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcPhase2CsrfReturnTargetTest(OidcHardeningBaseTest):
    def _consent_post(self):
        return self.client.post(
            "/oidc/authorize",
            data={
                "client_id": "gitlab",
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": "openid profile email",
                "state": "test-state",
                "nonce": "test-nonce",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "prompt": "consent",
            },
        )

    def test_consent_post_requires_csrf_token(self):
        csrf_client = Client(enforce_csrf_checks=True)
        resp = csrf_client.post(
            "/oidc/authorize",
            data={
                "client_id": "gitlab",
                "redirect_uri": REDIRECT_URI,
            },
        )
        self.assertEqual(resp.status_code, 403)

    def test_same_site_csrf_forged_origin_rejected(self):
        csrf_client = Client(enforce_csrf_checks=True)
        resp = csrf_client.post(
            "/oidc/authorize",
            data={
                "client_id": "gitlab",
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": "openid profile email",
                "state": "test-state",
                "nonce": "test-nonce",
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
                "prompt": "consent",
            },
            HTTP_HOST="localhost",
            HTTP_ORIGIN="http://evil.localtest.me",
        )
        self.assertEqual(resp.status_code, 403)

    def test_return_target_is_safe_same_origin_relative(self):
        resp = self.client.get("/oidc/authorize", self._auth_params(prompt="login"))
        self.assertEqual(resp.status_code, 302)
        login_url = resp.url
        parsed = urlparse(login_url)
        self.assertEqual(parsed.netloc, "localhost:5173")
        params = parse_qs(parsed.query)
        return_to = params.get("return_to", [""])[0]
        self.assertTrue(return_to.startswith("/oidc/resume/"))
        self.assertFalse(return_to.startswith("//"))
        self.assertNotIn(chr(92), return_to)
        self.assertNotIn(":", return_to.split("/", 1)[0])
