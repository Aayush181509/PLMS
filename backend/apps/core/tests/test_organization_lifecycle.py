"""
Regression tests for the organization revoke / reinstate / hard-delete flow.

Problem: "Revoke" soft-deactivated an org but left the row in the DB. The org
vanished from the Organizations page, yet its slug stayed reserved — so admins
couldn't recreate it with the same slug.

Fix (Option A + Option C):
  - Revoke is reversible and visible: Organization.is_revoked marks it, and
    /auth/users exposes isRevoked so the UI can show a "Revoked" section with
    a Reinstate action.
  - A separate hard-delete endpoint (DELETE /core/organizations/{slug})
    permanently removes the org row (cascading org-scoped data) and its
    identities, freeing up the slug and emails for reuse.
"""
import uuid

from django.test import TestCase
from django.test import Client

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


def _auth_header(client, identity):
    """Create a session + access token so the test client can call BearerAuth APIs."""
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return client, {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class OrganizationLifecycleTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = _identity(email="admin@plms.local", name="Admin", role="admin")
        _, self.admin_headers = _auth_header(self.client, self.admin)

    def _create_org(self, slug="kings-college", email="org@kings.edu", name="Kings College"):
        org = Organization.objects.create(
            name=name, slug=slug, is_verified=True, firestore_id=str(uuid.uuid4())
        )
        _identity(
            email=email,
            name=name,
            role="organization",
            org_id=slug,
            is_active=True,
        )
        return org

    def test_revoke_sets_is_revoked_and_deactivates_identity(self):
        org = self._create_org()

        res = self.client.put(
            f"/api/core/organizations/{org.slug}/verify",
            data={"verified": False},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 200)

        org.refresh_from_db()
        self.assertFalse(org.is_verified)
        self.assertTrue(org.is_revoked)
        self.assertFalse(Identity.objects.get(org_id=org.slug, role="organization").is_active)

    def test_revoked_org_still_listed_with_is_revoked_flag(self):
        org = self._create_org()
        self.client.put(
            f"/api/core/organizations/{org.slug}/verify",
            data={"verified": False},
            content_type="application/json",
            **self.admin_headers,
        )

        res = self.client.get("/api/auth/users", **self.admin_headers)
        self.assertEqual(res.status_code, 200)
        org_rows = [u for u in res.json() if u["role"] == "organization"]
        self.assertEqual(len(org_rows), 1)
        self.assertTrue(org_rows[0]["isActive"] is False)
        self.assertTrue(org_rows[0]["isRevoked"] is True)

    def test_reinstate_clears_is_revoked_and_reactivates_identity(self):
        org = self._create_org()
        self.client.put(
            f"/api/core/organizations/{org.slug}/verify",
            data={"verified": False},
            content_type="application/json",
            **self.admin_headers,
        )

        res = self.client.put(
            f"/api/core/organizations/{org.slug}/verify",
            data={"verified": True},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 200)

        org.refresh_from_db()
        self.assertTrue(org.is_verified)
        self.assertFalse(org.is_revoked)
        self.assertTrue(Identity.objects.get(org_id=org.slug, role="organization").is_active)

    def test_hard_delete_removes_org_and_identities(self):
        org = self._create_org()

        res = self.client.delete(f"/api/core/organizations/{org.slug}", **self.admin_headers)
        self.assertEqual(res.status_code, 200)

        self.assertFalse(Organization.objects.filter(id=org.id).exists())
        self.assertFalse(Identity.objects.filter(org_id=org.slug).exists())

    def test_hard_delete_frees_slug_for_recreation(self):
        org = self._create_org()
        self.client.delete(f"/api/core/organizations/{org.slug}", **self.admin_headers)

        res = self.client.post(
            "/api/core/organizations",
            data={"name": "Kings College", "slug": "kings-college", "email": "new@kings.edu"},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(Organization.objects.filter(slug="kings-college").exists())

    def test_hard_delete_requires_admin(self):
        org = self._create_org()
        org_user = _identity(
            email="org-user@kings.edu", role="organization", org_id=org.slug, is_active=True
        )
        _, org_headers = _auth_header(self.client, org_user)

        res = self.client.delete(f"/api/core/organizations/{org.slug}", **org_headers)
        self.assertEqual(res.status_code, 403)
        self.assertTrue(Organization.objects.filter(slug=org.slug).exists())

    def test_verify_requires_admin(self):
        org = self._create_org()
        org_user = _identity(
            email="org-user2@kings.edu", role="organization", org_id=org.slug, is_active=True
        )
        _, org_headers = _auth_header(self.client, org_user)

        res = self.client.put(
            f"/api/core/organizations/{org.slug}/verify",
            data={"verified": False},
            content_type="application/json",
            **org_headers,
        )
        self.assertEqual(res.status_code, 403)
        org.refresh_from_db()
        self.assertTrue(org.is_verified)
