"""
Regression tests for role changes via PUT /auth/users/{id} and admin perms.

Problem: update_user copied payload["role"] verbatim, so an organization admin
could promote a member of their org to "admin". The admin-panel effective
permission calculation also had an operator-precedence bug that left revoked
role permissions in the effective set.
"""
import uuid

from django.test import Client, TestCase, override_settings

from apps.auth.models import Identity, Session, UserPermissionOverride
from apps.auth.tokens import create_access_token, session_expiry


def _identity(**kwargs):
    defaults = {
        "email": f"user_{uuid.uuid4().hex[:8]}@example.com",
        "name": "Test User",
        "role": "student",
        "is_active": True,
        "account_status": "ACTIVE",
    }
    defaults.update(kwargs)
    return Identity.objects.create(**defaults)


def _headers(identity):
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


@override_settings(GITLAB_SYNC_TOKEN="", RATE_LIMIT_ENABLED=False)
class RoleEscalationTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org_admin = _identity(role="organization", org_id="org-a")
        self.member = _identity(role="student", org_id="org-a")
        self.admin = _identity(role="admin")

    def _put(self, actor, target, data):
        return self.client.put(
            f"/api/auth/users/{target.id}", data=data,
            content_type="application/json", **_headers(actor),
        )

    def test_org_admin_cannot_promote_to_admin(self):
        res = self._put(self.org_admin, self.member, {"role": "admin"})
        self.assertEqual(res.status_code, 403)
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, "student")

    def test_org_admin_cannot_promote_to_organization(self):
        res = self._put(self.org_admin, self.member, {"role": "organization"})
        self.assertEqual(res.status_code, 403)

    def test_org_admin_can_change_member_role(self):
        res = self._put(self.org_admin, self.member, {"role": "mentor"})
        self.assertEqual(res.status_code, 200)
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, "mentor")

    def test_invalid_role_rejected(self):
        res = self._put(self.admin, self.member, {"role": "superuser"})
        self.assertEqual(res.status_code, 422)

    def test_admin_can_promote(self):
        res = self._put(self.admin, self.member, {"role": "admin"})
        self.assertEqual(res.status_code, 200)

    def test_admin_panel_revoke_removes_role_permission(self):
        UserPermissionOverride.objects.create(identity=self.member, granted=[], revoked=["tasks.view"])
        res = self.client.get(
            f"/api/admin/users/{self.member.id}/permissions", **_headers(self.admin)
        )
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("tasks.view", res.json()["effectivePermissions"])
