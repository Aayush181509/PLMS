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


@override_settings(GITLAB_SYNC_TOKEN="", RATE_LIMIT_ENABLED=False)
class MeetingListEndpointsTest(TestCase):
    """Tests for list_meetings_by_classroom and list_meetings_by_org endpoints."""

    def setUp(self):
        self.client = Client()
        self.org_a = models.Organization.objects.create(
            name="A", slug="org-a", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.org_b = models.Organization.objects.create(
            name="B", slug="org-b", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.classroom_a = models.Classroom.objects.create(
            org=self.org_a, name="Class A", faculty=None, firestore_id=str(uuid.uuid4())
        )
        self.classroom_b = models.Classroom.objects.create(
            org=self.org_b, name="Class B", faculty=None, firestore_id=str(uuid.uuid4())
        )
        self.admin = _identity(role="admin", org_id="org-a")
        self.org_admin_a = _identity(role="organization", org_id="org-a")
        self.org_admin_b = _identity(role="organization", org_id="org-b")
        self.faculty_a = _identity(role="faculty", org_id="org-a")
        self.faculty_b = _identity(role="faculty", org_id="org-b")
        self.mentor_a = _identity(role="mentor", org_id="org-a")
        self.mentor_b = _identity(role="mentor", org_id="org-b")
        self.student_a = _identity(role="student", org_id="org-a")
        self.student_b = _identity(role="student", org_id="org-b")

        self.classroom_a.faculty = self.faculty_a
        self.classroom_a.save()
        self.classroom_b.faculty = self.faculty_b
        self.classroom_b.save()

        models.ClassroomStudent.objects.create(classroom=self.classroom_a, student=self.student_a)
        models.ClassroomStudent.objects.create(classroom=self.classroom_b, student=self.student_b)

        self.project_a1 = models.Project.objects.create(
            org=self.org_a, classroom=self.classroom_a, owner=self.faculty_a, title="P-A1",
            start_date="2026-01-01", end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
        )
        self.project_a2 = models.Project.objects.create(
            org=self.org_a, classroom=self.classroom_a, owner=self.faculty_a, title="P-A2",
            start_date="2026-01-01", end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
        )
        self.project_b1 = models.Project.objects.create(
            org=self.org_b, classroom=self.classroom_b, owner=self.faculty_b, title="P-B1",
            start_date="2026-01-01", end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
        )

        models.ProjectMember.objects.create(project=self.project_a1, member=self.student_a, joined_at="2026-01-01")
        models.ProjectMember.objects.create(project=self.project_a2, member=self.student_a, joined_at="2026-01-01")
        models.ProjectMember.objects.create(project=self.project_b1, member=self.student_b, joined_at="2026-01-01")

        models.ProjectMentor.objects.create(project=self.project_a1, mentor=self.mentor_a)
        models.ProjectMentor.objects.create(project=self.project_b1, mentor=self.mentor_b)

        self.meeting_a1_1 = models.Meeting.objects.create(
            project=self.project_a1, title="Meeting A1-1", date="2026-02-01T10:00Z",
            status="Completed", firestore_id=str(uuid.uuid4()),
        )
        self.meeting_a1_2 = models.Meeting.objects.create(
            project=self.project_a1, title="Meeting A1-2", date="2026-02-15T10:00Z",
            status="Completed", firestore_id=str(uuid.uuid4()),
        )
        self.meeting_a2_1 = models.Meeting.objects.create(
            project=self.project_a2, title="Meeting A2-1", date="2026-03-01T10:00Z",
            status="Completed", firestore_id=str(uuid.uuid4()),
        )
        self.meeting_b1_1 = models.Meeting.objects.create(
            project=self.project_b1, title="Meeting B1-1", date="2026-02-01T10:00Z",
            status="Completed", firestore_id=str(uuid.uuid4()),
        )

        models.MeetingAttendee.objects.create(meeting=self.meeting_a1_1, identity=self.student_a)
        models.MeetingAttendee.objects.create(meeting=self.meeting_a1_2, identity=self.student_a)

    def _get(self, who, path):
        return self.client.get(path, **_headers(who))

    def _put(self, who, path, data):
        return self.client.put(path, data=data, content_type="application/json", **_headers(who))

    def _revoke_meetings_view(self, identity):
        from apps.auth.models import UserPermissionOverride
        UserPermissionOverride.objects.update_or_create(
            identity=identity,
            defaults={"granted": [], "revoked": ["meetings.view"]},
        )

    # -- list_meetings_by_classroom -------------------------------------------

    def test_list_meetings_by_classroom_admin_sees_all(self):
        res = self._get(self.admin, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 3)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2", "Meeting A2-1"})

    def test_list_meetings_by_classroom_org_admin_sees_own_org(self):
        res = self._get(self.org_admin_a, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

        res = self._get(self.org_admin_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_classroom_faculty_sees_own_classroom(self):
        res = self._get(self.faculty_a, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

        res = self._get(self.faculty_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_classroom_mentor_sees_mentored_projects_only(self):
        res = self._get(self.mentor_a, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 2)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2"})

        res = self._get(self.mentor_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_classroom_student_sees_own_projects_only(self):
        res = self._get(self.student_a, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 3)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2", "Meeting A2-1"})

        res = self._get(self.student_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_classroom_faculty_mentor_sees_mentored_projects(self):
        faculty_mentor = _identity(role="faculty", org_id="org-a")
        models.ProjectMentor.objects.create(project=self.project_a1, mentor=faculty_mentor)
        res = self._get(faculty_mentor, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 2)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2"})

    def test_list_meetings_by_classroom_ordering_newest_first(self):
        res = self._get(self.admin, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        dates = [m["date"] for m in data]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_list_meetings_by_classroom_404_on_out_of_scope(self):
        res = self._get(self.org_admin_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)
        res = self._get(self.faculty_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)
        res = self._get(self.mentor_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)
        res = self._get(self.student_b, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_classroom_403_when_permission_revoked(self):
        self._revoke_meetings_view(self.org_admin_a)
        res = self._get(self.org_admin_a, f"/api/core/meetings/by-classroom/{self.classroom_a.id}")
        self.assertEqual(res.status_code, 403)

    # -- list_meetings_by_org -------------------------------------------------

    def test_list_meetings_by_org_admin_sees_all(self):
        res = self._get(self.admin, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

        res = self._get(self.admin, f"/api/core/meetings/by-org/org-b")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 1)

    def test_list_meetings_by_org_org_admin_sees_own_org(self):
        res = self._get(self.org_admin_a, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

        res = self._get(self.org_admin_a, f"/api/core/meetings/by-org/org-b")
        self.assertEqual(res.status_code, 404)

        res = self._get(self.org_admin_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_org_faculty_sees_own_org_projects(self):
        res = self._get(self.faculty_a, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 3)

        res = self._get(self.faculty_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_org_mentor_sees_mentored_projects_only(self):
        res = self._get(self.mentor_a, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 2)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2"})

        res = self._get(self.mentor_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_org_student_sees_own_projects_only(self):
        res = self._get(self.student_a, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 3)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2", "Meeting A2-1"})

        res = self._get(self.student_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_org_faculty_mentor_sees_mentored_projects(self):
        faculty_mentor = _identity(role="faculty", org_id="org-a")
        models.ProjectMentor.objects.create(project=self.project_a1, mentor=faculty_mentor)
        res = self._get(faculty_mentor, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 2)
        titles = {m["title"] for m in data}
        self.assertEqual(titles, {"Meeting A1-1", "Meeting A1-2"})

    def test_list_meetings_by_org_ordering_newest_first(self):
        res = self._get(self.admin, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        dates = [m["date"] for m in data]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_list_meetings_by_org_404_on_out_of_scope(self):
        res = self._get(self.org_admin_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)
        res = self._get(self.faculty_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)
        res = self._get(self.mentor_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)
        res = self._get(self.student_b, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 404)

    def test_list_meetings_by_org_403_when_permission_revoked(self):
        self._revoke_meetings_view(self.org_admin_a)
        res = self._get(self.org_admin_a, f"/api/core/meetings/by-org/org-a")
        self.assertEqual(res.status_code, 403)

    # -- attendee-only student cannot edit ------------------------------------

    def test_attendee_student_cannot_edit_meeting_fields(self):
        res = self._put(self.student_a, f"/api/core/meetings/{self.meeting_a1_1.id}", {"title": "hijacked"})
        self.assertEqual(res.status_code, 403)
        self.meeting_a1_1.refresh_from_db()
        self.assertEqual(self.meeting_a1_1.title, "Meeting A1-1")

    def test_attendee_student_can_update_own_notes(self):
        res = self._put(self.student_a, f"/api/core/meetings/{self.meeting_a1_1.id}", {"student_notes": "my notes"})
        self.assertEqual(res.status_code, 200)
        self.meeting_a1_1.refresh_from_db()
        self.assertEqual(self.meeting_a1_1.student_notes, "my notes")

    def test_non_attendee_student_cannot_update_notes(self):
        res = self._put(self.student_b, f"/api/core/meetings/{self.meeting_a1_1.id}", {"student_notes": "x"})
        self.assertEqual(res.status_code, 403)

    # -- student cannot delete ------------------------------------------------

    def test_student_cannot_delete_meeting(self):
        res = self.client.delete(f"/api/core/meetings/{self.meeting_a1_1.id}", **_headers(self.student_a))
        self.assertEqual(res.status_code, 403)
        self.assertTrue(models.Meeting.objects.filter(id=self.meeting_a1_1.id).exists())
