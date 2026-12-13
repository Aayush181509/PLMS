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

    # -- Task 2: client authentication at the token endpoint ------------------

    def _token(self, code: str, basic: bool):
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": VERIFIER}
        headers = {}
        if basic:
            headers["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"gitlab:s3cret").decode()
        else:
            data.update(client_id="gitlab", client_secret="s3cret")
        return Client().post("/oidc/token", data, **headers)

    def test_token_with_basic_auth(self):
        resp = self._token(self._get_code(self._login_client()), basic=True)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIn("id_token", body)
        info = Client().get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {body['access_token']}")
        self.assertEqual(info.json()["email"], "sso@example.com")

    def test_token_with_post_body_still_works(self):
        resp = self._token(self._get_code(self._login_client()), basic=False)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_token_rejects_wrong_basic_secret(self):
        code = self._get_code(self._login_client())
        resp = Client().post(
            "/oidc/token",
            {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": VERIFIER},
            HTTP_AUTHORIZATION="Basic " + base64.b64encode(b"gitlab:wrong").decode(),
        )
        self.assertEqual(resp.status_code, 401)

    # -- Task 3: logout redirect allow-list ------------------------------------

    def test_logout_redirects_to_registered_uri(self):
        resp = Client().post("/oidc/logout", {"post_logout_redirect_uri": "http://localhost:8929"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith("http://localhost:8929"))

    def test_logout_ignores_unregistered_uri(self):
        resp = Client().post("/oidc/logout", {"post_logout_redirect_uri": "https://evil.example"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("evil.example", resp.content.decode())
