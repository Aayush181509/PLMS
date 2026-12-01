"""
Tests for PUT /core/classrooms/{id} partial updates (ClassroomUpdateIn).

The frontend sends faculty_id = null to unassign the faculty and omits fields it
is not changing; omitted fields must be left untouched.
"""
import uuid

from django.test import Client, TestCase, override_settings

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models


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
class ClassroomPartialUpdateTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org = models.Organization.objects.create(
            name="Org", slug="org-a", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.org_admin = _identity(role="organization", org_id="org-a")
        self.faculty = _identity(role="faculty", org_id="org-a")
        self.other_faculty = _identity(role="faculty", org_id="org-a")
        self.classroom = models.Classroom.objects.create(
            org=self.org, faculty=self.faculty, name="C1", description="desc",
            firestore_id=str(uuid.uuid4()),
        )

    def _put(self, data):
        return self.client.put(
            f"/api/core/classrooms/{self.classroom.id}", data=data,
            content_type="application/json", **_headers(self.org_admin),
        )

    def test_null_faculty_unassigns(self):
        res = self._put({"name": "C1", "description": "desc", "faculty_id": None, "org_id": "org-a"})
        self.assertEqual(res.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertIsNone(self.classroom.faculty_id)

    def test_empty_faculty_unassigns(self):
        res = self._put({"faculty_id": ""})
        self.assertEqual(res.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertIsNone(self.classroom.faculty_id)

    def test_omitted_fields_are_unchanged(self):
        res = self._put({"name": "Renamed"})
        self.assertEqual(res.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.name, "Renamed")
        self.assertEqual(self.classroom.description, "desc")
        self.assertEqual(self.classroom.faculty_id, self.faculty.id)

    def test_reassign_faculty(self):
        res = self._put({"faculty_id": str(self.other_faculty.id)})
        self.assertEqual(res.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.faculty_id, self.other_faculty.id)

    def test_cannot_assign_non_faculty_or_other_org(self):
        student = _identity(role="student", org_id="org-a")
        outsider = _identity(role="faculty", org_id="org-b")
        for person in (student, outsider):
            with self.subTest(role=person.role, org=person.org_id):
                res = self._put({"faculty_id": str(person.id)})
                self.assertEqual(res.status_code, 422)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.faculty_id, self.faculty.id)
