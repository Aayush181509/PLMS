"""
Regression tests for organization assignment validation.

Problem: the "Organization ID" field in the admin user UI was free text, so a
user could be attached to an arbitrary string (a typo, a non-existent org, or a
revoked/deleted org like 'kings-college'). Editing a user's org was also a no-op
server-side: update_user() ignored org_id entirely.

Fix:
  - /invite validates that an admin-provided orgId exists and is verified/active.
  - PUT /auth/users/{id} persists org_id and rejects unknown/inactive orgs.
"""
from unittest.mock import patch

from django.test import TestCase
from django.test import Client
from django.core.cache import cache

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core.models import Organization


def _identity(**kwargs):
    defaults = {
        "email": "user@example.com",
        "name": "Test User",
        "role": "student",
        "is_active": True,
        "account_status": "ACTIVE",
    }
    defaults.update(kwargs)
    return Identity.objects.create(**defaults)


def _org(slug="org-acme", name="Acme University", verified=True, revoked=False):
    return Organization.objects.create(
        slug=slug,
        name=name,
        is_verified=verified,
        is_revoked=revoked,
        firestore_id=slug,
    )


def _auth_header(client, identity):
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class OrgAssignmentTest(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.admin = _identity(email="admin@plms.local", name="Admin", role="admin")
        self.admin_headers = _auth_header(self.client, self.admin)

    # ---------------------------------------------------------------
    # Invite org validation
    # ---------------------------------------------------------------

    def test_invite_rejects_unknown_org(self):
        res = self.client.post(
            "/api/auth/invite",
            data={"email": "u@example.com", "name": "U", "role": "student", "orgId": "does-not-exist"},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 422)
        self.assertIn("does not exist", res.json()["detail"])
        self.assertFalse(Identity.objects.filter(email="u@example.com").exists())

    def test_invite_rejects_revoked_org(self):
        _org(slug="kings-college", verified=False, revoked=True)
        res = self.client.post(
            "/api/auth/invite",
            data={"email": "u@example.com", "name": "U", "role": "student", "orgId": "kings-college"},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 422)
        self.assertIn("not verified/active", res.json()["detail"])

    def test_invite_accepts_verified_org(self):
        _org(slug="org-acme")
        with patch("apps.auth.api.send_invite_email", return_value=True):
            res = self.client.post(
                "/api/auth/invite",
                data={"email": "u@example.com", "name": "U", "role": "student", "orgId": "org-acme"},
                content_type="application/json",
                **self.admin_headers,
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Identity.objects.get(email="u@example.com").org_id, "org-acme")

    def test_invite_accepts_identity_only_org(self):
        # Seeded orgs like org-acme exist only as org-role identities (no
        # Organization row); the frontend dropdown still offers them, so the
        # server must accept them too.
        _identity(email="acme@plms.local", name="Acme", role="organization", org_id="org-acme", is_active=True)
        with patch("apps.auth.api.send_invite_email", return_value=True):
            res = self.client.post(
                "/api/auth/invite",
                data={"email": "u@example.com", "name": "U", "role": "student", "orgId": "org-acme"},
                content_type="application/json",
                **self.admin_headers,
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Identity.objects.get(email="u@example.com").org_id, "org-acme")

    # ---------------------------------------------------------------
    # update_user org persistence + validation
    # ---------------------------------------------------------------

    def test_update_user_persists_valid_org(self):
        _org(slug="org-acme")
        target = _identity(email="target@example.com", name="T", role="student")
        res = self.client.put(
            f"/api/auth/users/{target.id}",
            data={"orgId": "org-acme"},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["orgId"], "org-acme")
        target.refresh_from_db()
        self.assertEqual(target.org_id, "org-acme")

    def test_update_user_rejects_invalid_org(self):
        target = _identity(email="target@example.com", name="T", role="student", org_id="kings-college")
        res = self.client.put(
            f"/api/auth/users/{target.id}",
            data={"orgId": "kings-college"},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 422)
        self.assertIn("does not exist", res.json()["detail"])
        target.refresh_from_db()
        self.assertEqual(target.org_id, "kings-college")

    def test_update_user_clears_org(self):
        _org(slug="org-acme")
        target = _identity(email="target@example.com", name="T", role="student", org_id="org-acme")
        res = self.client.put(
            f"/api/auth/users/{target.id}",
            data={"orgId": ""},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["orgId"], None)
        target.refresh_from_db()
        self.assertIsNone(target.org_id)

    def test_update_user_org_admin_cannot_reassign(self):
        _org(slug="org-acme")
        org_admin = _identity(email="orgadmin@example.com", name="OA", role="organization", org_id="org-acme")
        target = _identity(email="target@example.com", name="T", role="student", org_id="org-acme")
        headers = _auth_header(self.client, org_admin)
        res = self.client.put(
            f"/api/auth/users/{target.id}",
            data={"orgId": "does-not-exist"},
            content_type="application/json",
            **headers,
        )
        self.assertEqual(res.status_code, 403)
        target.refresh_from_db()
        self.assertEqual(target.org_id, "org-acme")
