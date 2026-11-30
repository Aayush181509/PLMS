"""Phase 1 close-out: UserInfo token validation tests."""

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.oidc.models import OIDCKey
from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcUserInfoValidationTest(OidcHardeningBaseTest):
    def setUp(self):
        super().setUp()
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        self.key = OIDCKey.objects.create(
            kid="test-key-1",
            private_key_pem=private_pem,
            public_key_pem=public_pem,
            algorithm="RS256",
            is_active=True,
        )

    def _token(self, **overrides):
        import jwt

        now = timezone.now()
        payload = {
            "iss": "http://testserver",
            "sub": str(self.user.id),
            "aud": "gitlab",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "scope": "openid profile email",
            "sid": str(self.client_session.id),
        }
        payload.update(overrides)
        return jwt.encode(payload, self.key.private_key_pem, algorithm="RS256", headers={"kid": self.key.kid})

    def test_userinfo_rejects_wrong_audience(self):
        response = self.client.get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {self._token(aud='evil-client')}")
        self.assertEqual(response.status_code, 401)

    def test_userinfo_rejects_wrong_issuer(self):
        response = self.client.get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {self._token(iss='http://evil.example.com')}")
        self.assertEqual(response.status_code, 401)

    def test_userinfo_rejects_expired_token(self):
        response = self.client.get(
            "/oidc/userinfo",
            HTTP_AUTHORIZATION=f"Bearer {self._token(exp=int((timezone.now() - timedelta(minutes=5)).timestamp()))}",
        )
        self.assertEqual(response.status_code, 401)