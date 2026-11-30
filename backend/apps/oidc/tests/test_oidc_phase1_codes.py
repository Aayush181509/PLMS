"""Phase 1 close-out: authorization-code lifecycle hardening tests."""

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.oidc.models import AuthorizationCode, OIDCClient, OIDCToken
from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
    REDIRECT_URI,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcAuthorizationCodeLifecycleTest(OidcHardeningBaseTest):
    def test_replayed_authorization_code_is_rejected(self):
        self._make_authorization_code("replay-raw-code")
        first = self.client.post(
            "/oidc/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "gitlab",
                "client_secret": "test-secret-123",
                "code": "replay-raw-code",
                "redirect_uri": REDIRECT_URI,
            },
        )
        self.assertEqual(first.status_code, 200)
        second = self.client.post(
            "/oidc/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "gitlab",
                "client_secret": "test-secret-123",
                "code": "replay-raw-code",
                "redirect_uri": REDIRECT_URI,
            },
        )
        self.assertEqual(second.status_code, 400)
        self.assertEqual(second.json()["error"], "invalid_grant")

    def test_expired_authorization_code_is_rejected(self):
        self._make_authorization_code(
            "expired-raw-code", expires_at=timezone.now() - timedelta(minutes=1)
        )
        response = self.client.post(
            "/oidc/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "gitlab",
                "client_secret": "test-secret-123",
                "code": "expired-raw-code",
                "redirect_uri": REDIRECT_URI,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_grant")
        self.assertIn("expired", response.json()["error_description"].lower())

    def test_token_exchange_rejects_wrong_redirect_uri(self):
        self._make_authorization_code("redirect-raw-code")
        response = self.client.post(
            "/oidc/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "gitlab",
                "client_secret": "test-secret-123",
                "code": "redirect-raw-code",
                "redirect_uri": REDIRECT_URI + "/",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_grant")
        self.assertIn("Redirect URI mismatch", response.json()["error_description"])

    def test_token_exchange_rejects_cross_client_code(self):
        other_client = OIDCClient.objects.create(
            name="Other",
            client_id="other-client",
            client_secret="other-secret",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
        )
        self._make_authorization_code("cross-client-raw-code", client=self.oidc_client)
        response = self.client.post(
            "/oidc/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "other-client",
                "client_secret": "other-secret",
                "code": "cross-client-raw-code",
                "redirect_uri": REDIRECT_URI,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_grant")

    def test_stored_codes_and_tokens_are_hashed(self):
        code = self._make_authorization_code("plaintext-should-never-appear")
        self.assertEqual(code.code, AuthorizationCode.hash_code("plaintext-should-never-appear"))
        self.assertNotEqual(code.code, "plaintext-should-never-appear")

        refresh = OIDCToken.objects.create(
            token=OIDCToken.hash_token("refresh-raw-hash-me"),
            token_type="refresh",
            client=self.oidc_client,
            user=self.user,
            scope="openid profile email",
            expires_at=timezone.now() + timedelta(days=7),
        )
        self.assertEqual(refresh.token, OIDCToken.hash_token("refresh-raw-hash-me"))
        self.assertNotEqual(refresh.token, "refresh-raw-hash-me")