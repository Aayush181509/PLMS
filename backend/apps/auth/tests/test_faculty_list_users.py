"""
Tests for faculty role access to GET /auth/users and org scoping.
"""
from django.test import TestCase, Client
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
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


class FacultyListUsersTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org_a = Organization.objects.create(slug="org-a", name="Org A", is_verified=True, firestore_id="org-a")
        self.org_b = Organization.objects.create(slug="org-b", name="Org B", is_verified=True, firestore_id="org-b")

        self.admin = _identity(email="admin@test.local", role="admin")
        self.org_admin_a = _identity(email="orgadmin@orga.local", role="organization", org_id="org-a")
        self.faculty_a = _identity(email="faculty@orga.local", role="faculty", org_id="org-a")
        self.mentor_a = _identity(email="mentor@orga.local", role="mentor", org_id="org-a")
        self.faculty_b = _identity(email="faculty@orgb.local", role="faculty", org_id="org-b")
        self.faculty_no_org = _identity(email="faculty_no_org@test.local", role="faculty", org_id=None)
        self.student_a = _identity(email="student@orga.local", role="student", org_id="org-a")

    def test_faculty_can_list_same_org_users(self):
        headers = _auth_header(self.client, self.faculty_a)
        res = self.client.get("/api/auth/users", **headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        returned_emails = {u["email"] for u in data}
        self.assertIn("faculty@orga.local", returned_emails)
        self.assertIn("mentor@orga.local", returned_emails)
        self.assertIn("orgadmin@orga.local", returned_emails)
        self.assertIn("student@orga.local", returned_emails)
        self.assertNotIn("faculty@orgb.local", returned_emails)
        self.assertNotIn("admin@test.local", returned_emails)

    def test_faculty_without_org_returns_empty_list(self):
        headers = _auth_header(self.client, self.faculty_no_org)
        res = self.client.get("/api/auth/users", **headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), [])

    def test_admin_can_list_all_users(self):
        headers = _auth_header(self.client, self.admin)
        res = self.client.get("/api/auth/users", **headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        returned_emails = {u["email"] for u in data}
        self.assertIn("faculty@orga.local", returned_emails)
        self.assertIn("faculty@orgb.local", returned_emails)
        self.assertIn("admin@test.local", returned_emails)

    def test_org_admin_lists_only_same_org(self):
        headers = _auth_header(self.client, self.org_admin_a)
        res = self.client.get("/api/auth/users", **headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        returned_emails = {u["email"] for u in data}
        self.assertIn("faculty@orga.local", returned_emails)
        self.assertNotIn("faculty@orgb.local", returned_emails)

    def test_student_forbidden(self):
        headers = _auth_header(self.client, self.student_a)
        res = self.client.get("/api/auth/users", **headers)
        self.assertEqual(res.status_code, 403)
