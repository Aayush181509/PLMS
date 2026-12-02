"""
Permission rules for meetings and Minutes of Meeting (MoM).

- Every action is limited to meetings of projects the caller can see.
- Students may create meetings, but when editing an existing meeting they can
  only change their own notes (student_notes) on meetings they attended.
- MoM can be written by staff on the project, or by students who attended.
- POST /mom creates minutes; it refuses to overwrite existing ones (use PUT).
"""
import uuid

from django.test import Client, TestCase, override_settings

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models


def _identity(**kwargs):
    defaults = {
        "email": f"u_{uuid.uuid4().hex[:8]}@example.com",
        "name": "U",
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
class MeetingPermissionsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org_a = models.Organization.objects.create(
            name="A", slug="org-a", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        models.Organization.objects.create(
            name="B", slug="org-b", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.faculty = _identity(role="faculty", org_id="org-a")
        self.mentor = _identity(role="mentor", org_id="org-a")
        self.attendee = _identity(role="student", org_id="org-a")
        self.non_attendee = _identity(role="student", org_id="org-a")
        self.org_admin_a = _identity(role="organization", org_id="org-a")
        self.org_admin_b = _identity(role="organization", org_id="org-b")
        self.project = models.Project.objects.create(
            org=self.org_a, owner=self.faculty, title="P",
            start_date="2026-01-01", end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
        )
        for s in (self.attendee, self.non_attendee):
            models.ProjectMember.objects.create(project=self.project, member=s, joined_at="2026-01-01")
        models.ProjectMentor.objects.create(project=self.project, mentor=self.mentor)
        self.meeting = models.Meeting.objects.create(
            project=self.project, title="Weekly", date="2026-02-01T10:00Z",
            status="Completed", firestore_id=str(uuid.uuid4()),
        )
        models.MeetingAttendee.objects.create(meeting=self.meeting, identity=self.attendee)

    # -- helpers -------------------------------------------------------------

    def _put(self, who, path, data):
        return self.client.put(path, data=data, content_type="application/json", **_headers(who))

    def _post(self, who, path, data):
        return self.client.post(path, data=data, content_type="application/json", **_headers(who))

    @property
    def url(self):
        return f"/api/core/meetings/{self.meeting.id}"

    # -- project scoping -----------------------------------------------------

    def test_other_org_admin_cannot_edit_or_delete(self):
        self.assertEqual(self._put(self.org_admin_b, self.url, {"title": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(self.url, **_headers(self.org_admin_b)).status_code, 403)
        self.assertTrue(models.Meeting.objects.filter(id=self.meeting.id).exists())

    def test_own_org_admin_can_edit_and_delete(self):
        self.assertEqual(self._put(self.org_admin_a, self.url, {"title": "Renamed"}).status_code, 200)
        self.assertEqual(self.client.delete(self.url, **_headers(self.org_admin_a)).status_code, 200)

    def test_other_org_admin_cannot_write_mom(self):
        res = self._put(self.org_admin_b, f"{self.url}/mom", {"minutes": "x"})
        self.assertEqual(res.status_code, 403)

    # -- students ------------------------------------------------------------

    def test_student_can_create_meeting(self):
        res = self._post(self.attendee, "/api/core/meetings", {
            "project_id": str(self.project.id), "title": "Student sync", "date": "2026-03-01T10:00",
        })
        self.assertEqual(res.status_code, 200)

    def test_student_cannot_rewrite_meeting_fields(self):
        res = self._put(self.attendee, self.url, {"title": "hijacked", "status": "Cancelled"})
        self.assertEqual(res.status_code, 403)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.title, "Weekly")

    def test_student_attendee_can_update_own_notes(self):
        res = self._put(self.attendee, self.url, {"student_notes": "my notes"})
        self.assertEqual(res.status_code, 200)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.student_notes, "my notes")

    def test_student_non_attendee_cannot_update_notes(self):
        res = self._put(self.non_attendee, self.url, {"student_notes": "x"})
        self.assertEqual(res.status_code, 403)

    def test_student_cannot_delete(self):
        self.assertEqual(self.client.delete(self.url, **_headers(self.attendee)).status_code, 403)

    # -- minutes of meeting --------------------------------------------------

    def test_non_attendee_student_cannot_write_mom(self):
        res = self._put(self.non_attendee, f"{self.url}/mom", {"minutes": "overwritten"})
        self.assertEqual(res.status_code, 403)

    def test_attendee_student_can_write_mom(self):
        res = self._put(self.attendee, f"{self.url}/mom", {"minutes": "agreed"})
        self.assertEqual(res.status_code, 200)

    def test_mentor_can_create_mom(self):
        res = self._post(self.mentor, f"{self.url}/mom", {"minutes": "summary"})
        self.assertEqual(res.status_code, 200)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.minutes, "summary")

    def test_create_mom_refuses_to_overwrite(self):
        self.meeting.minutes = "existing"
        self.meeting.save()
        res = self._post(self.mentor, f"{self.url}/mom", {"minutes": "new"})
        self.assertEqual(res.status_code, 409)
        self.meeting.refresh_from_db()
        self.assertEqual(self.meeting.minutes, "existing")

    def test_mom_only_for_completed_meetings(self):
        self.meeting.status = "Scheduled"
        self.meeting.save()
        res = self._post(self.mentor, f"{self.url}/mom", {"minutes": "early"})
        self.assertEqual(res.status_code, 400)
