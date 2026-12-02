"""End-to-end-ish OIDC tests for the GitLab SSO flow."""
import base64
import hashlib
import re

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Identity, Session
from apps.oidc.models import OIDCClient
from apps.oidc.views import _issue_idp_session, _idp_cookie_name

REDIRECT = "http://localhost:8929/users/auth/openid_connect/callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


@override_settings(OIDC_ISSUER_URL="http://testserver", OIDC_TRUSTED_CLIENTS=["gitlab"], DEBUG=True)
class OidcSsoFlowTest(TestCase):
    def setUp(self):
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab", client_id="gitlab", client_secret="s3cret",
            redirect_uris=[REDIRECT], post_logout_redirect_uris=["http://localhost:8929"],
            grant_types=["authorization_code", "refresh_token"], response_types=["code"],
            is_active=True, is_trusted=True,
        )
        self.user = Identity.objects.create(
            email="sso@example.com", name="SSO User", role="student",
            is_active=True, email_verified=True, account_status="ACTIVE",
        )

    def _login_client(self) -> Client:
        """A browser that is logged in to PLMS (has the IdP session cookie)."""
        c = Client(enforce_csrf_checks=True)
        pmls = Session.objects.create(identity=self.user, expires_at=timezone.now() + timezone.timedelta(days=1))
        raw = _issue_idp_session(self.user, pmls, None)
        c.cookies[_idp_cookie_name()] = raw
        return c

    def _authorize_params(self):
        return {
            "client_id": "gitlab", "redirect_uri": REDIRECT, "response_type": "code",
            "scope": "openid profile email", "state": "st", "nonce": "nn",
            "code_challenge": CHALLENGE, "code_challenge_method": "S256",
        }

    def _get_code(self, c: Client) -> str:
        page = c.get("/oidc/authorize", self._authorize_params())
        self.assertEqual(page.status_code, 200)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode())
        self.assertIsNotNone(token, "auto-consent form must carry a CSRF token")
        resp = c.post("/oidc/authorize", {"action": "allow", "csrfmiddlewaretoken": token.group(1)})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith(REDIRECT))
        return re.search(r"code=([^&]+)", resp["Location"]).group(1)

    def test_trusted_client_auto_consent_issues_code(self):
        self._get_code(self._login_client())
