"""Phase 1 close-out: late revocation (post-code/refresh/token) tests."""

from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token
from apps.oidc.models import OIDCToken
from apps.oidc.tests.oidc_phase1_base import (
    OIDC_TEST_SETTINGS,
    OidcHardeningBaseTest,
    REDIRECT_URI,
)


@override_settings(**OIDC_TEST_SETTINGS)
class OidcLateRevocationTest(OidcHardeningBaseTest):
    def _post_token(self, code=None, refresh_token=None):
        data = {"client_id": "gitlab", "client_secret": "test-secret-123"}
        if code is not None:
            data["grant_type"] = "authorization_code"
            data["code"] = code
            data["redirect_uri"] = REDIRECT_URI
        if refresh_token is not None:
            data["grant_type"] = "refresh_token"
            data["refresh_token"] = refresh_token
        return self.client.post("/oidc/token", data=data)

    def _make_ineligible(self, email, status, verified=True):
        return Identity.objects.create(
            email=email,
            name=email.split("@")[0],
            role="student",
            is_active=(status != "DEACTIVATED"),
            email_verified=verified,
            account_status=status,
        )

    def _issue_refresh(self, user, raw_refresh):
        OIDCToken.objects.create(
            token=OIDCToken.hash_token(raw_refresh),
            token_type="refresh",
            client=self.oidc_client,
            user=user,
            scope="openid profile email",
            expires_at=timezone.now() + timedelta(days=7),
        )
        return self.client.post(
            "/oidc/token",
            data={
                "grant_type": "refresh_token",
                "client_id": "gitlab",
                "client_secret": "test-secret-123",
                "refresh_token": raw_refresh,
            },
        )

    def test_token_rejects_deactivated_user_after_code(self):
        user = self._make_ineligible("late-deact@example.com", "DEACTIVATED")
        self._make_authorization_code("late-deact-code", user=user)
        resp = self._post_token(code="late-deact-code")
        self.assertEqual(resp.status_code, 400)

    def test_token_rejects_locked_user_after_code(self):
        user = self._make_ineligible("late-lock@example.com", "LOCKED")
        self._make_authorization_code("late-lock-code", user=user)
        resp = self._post_token(code="late-lock-code")
        self.assertEqual(resp.status_code, 400)

    def test_token_rejects_unverified_user_after_code(self):
        user = self._make_ineligible("late-unv@example.com", "ACTIVE", verified=False)
        self._make_authorization_code("late-unv-code", user=user)
        resp = self._post_token(code="late-unv-code")
        self.assertEqual(resp.status_code, 400)

    def test_refresh_rejects_ineligible_user(self):
        user = self._make_ineligible("late-refuser@example.com", "DEACTIVATED")
        resp = self._issue_refresh(user, "late-ref-raw-refresh")
        self.assertEqual(resp.status_code, 400)

    def test_userinfo_rejects_ineligible_user(self):
        user = self._make_ineligible("late-userinfo@example.com", "DEACTIVATED")
        session = Session.objects.create(
            identity=user, expires_at=timezone.now() + timezone.timedelta(days=1)
        )
        access_token, _ = create_access_token(user, session.id)
        resp = self.client.get(
            "/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {access_token}"
        )
        self.assertEqual(resp.status_code, 401)

    def test_idp_session_revoked_on_lockout(self):
        raw, idp_session = self._create_idp_session()
        self.client.cookies["__Host-plms_idp"] = raw
        self.client.get("/oidc/authorize", self._auth_params(prompt="none"), **self._auth_header())
        self.user.account_status = "LOCKED"
        self.user.save(update_fields=["account_status"])
        resp = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("error=login_required", resp.url)

    def test_idp_session_revoked_on_role_change(self):
        from apps.auth.tokens import create_access_token, session_expiry
        from apps.auth.models import Session as _S

        admin = Identity.objects.create(
            email="late-admin@example.com",
            name="Late Admin",
            role="admin",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )
        admin_session = _S.objects.create(identity=admin, expires_at=session_expiry())
        admin_token, _ = create_access_token(admin, admin_session.id)
        admin_headers = {"HTTP_AUTHORIZATION": f"Bearer {admin_token}"}

        raw, idp_session = self._create_idp_session()
        self.client.cookies["__Host-plms_idp"] = raw
        resp = self.client.get("/oidc/authorize", self._auth_params(prompt="none"), **self._auth_header())
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"{REDIRECT_URI}?code=", resp.url)

        res = self.client.put(
            f"/api/auth/users/{self.user.id}",
            data={"role": "organization"},
            content_type="application/json",
            **admin_headers,
        )
        self.assertEqual(res.status_code, 200)

        resp2 = self.client.get("/oidc/authorize", self._auth_params(prompt="none"))
        self.assertEqual(resp2.status_code, 302)
        self.assertIn("error=login_required", resp2.url)
