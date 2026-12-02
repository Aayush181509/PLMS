"""
Regression tests for project/classroom/template RBAC scoping.

Problem: many core endpoints looked records up by id without checking that the
caller could see the owning project/organization, so any authenticated user
could read or modify another organization's data by guessing ids.
"""
import uuid
from unittest.mock import patch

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


def _org(slug):
    return models.Organization.objects.create(
        name=slug, slug=slug, is_verified=True, firestore_id=str(uuid.uuid4())
    )


def _project(org, owner):
    return models.Project.objects.create(
        org=org, owner=owner, title=f"P {org.slug}",
        start_date="2026-01-01", end_date="2026-12-31",
        firestore_id=str(uuid.uuid4()),
    )


@override_settings(GITLAB_SYNC_TOKEN="", RATE_LIMIT_ENABLED=False)
class ProjectScopedEndpointsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org_a = _org("org-a")
        self.org_b = _org("org-b")
        self.faculty_a = _identity(role="faculty", org_id="org-a")
        self.student_a = _identity(role="student", org_id="org-a")
        self.student_a2 = _identity(role="student", org_id="org-a")
        self.outsider = _identity(role="student", org_id="org-b")
        self.org_admin_b = _identity(role="organization", org_id="org-b")
        self.project = _project(self.org_a, self.faculty_a)
        models.ProjectMember.objects.create(project=self.project, member=self.student_a, joined_at="2026-01-01")
        models.ProjectMember.objects.create(project=self.project, member=self.student_a2, joined_at="2026-01-01")
        self.milestone = models.Milestone.objects.create(
            project=self.project, title="M1", deadline="2026-06-01",
            created_by=self.faculty_a, firestore_id=str(uuid.uuid4()),
        )
        self.task = models.Task.objects.create(
            project=self.project, title="T1", deadline="2026-05-01",
            assignee=self.student_a, firestore_id=str(uuid.uuid4()),
        )

    def test_outsider_cannot_list_project_children(self):
        h = _headers(self.outsider)
        pid = self.project.id
        for path in (
            f"/api/core/tasks/by-project/{pid}",
            f"/api/core/milestones/by-project/{pid}",
            f"/api/core/comments/by-project/{pid}",
            f"/api/core/logs/by-project/{pid}",
            f"/api/core/meetings/by-project/{pid}",
            f"/api/core/feedback/by-project/{pid}",
            f"/api/core/evaluations/by-project/{pid}",
            f"/api/core/projects/{pid}/evaluation",
            f"/api/core/tasks/by-milestone/{self.milestone.id}",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path, **h).status_code, 403)

    def test_member_can_list_project_children(self):
        res = self.client.get(f"/api/core/tasks/by-project/{self.project.id}", **_headers(self.student_a))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()), 1)

    def test_malformed_id_is_404_not_500(self):
        res = self.client.get("/api/core/tasks/by-project/not-a-uuid", **_headers(self.student_a))
        self.assertEqual(res.status_code, 404)

    def test_outsider_cannot_comment_or_log(self):
        h = _headers(self.outsider)
        res = self.client.post(
            "/api/core/comments",
            data={"project_id": str(self.project.id), "message": "hi"},
            content_type="application/json", **h,
        )
        self.assertEqual(res.status_code, 403)
        res = self.client.post(
            "/api/core/logs",
            data={"project_id": str(self.project.id), "week_number": 1, "date": "2026-02-01", "content": "x"},
            content_type="application/json", **h,
        )
        self.assertEqual(res.status_code, 403)

    def test_other_org_admin_cannot_delete_project(self):
        res = self.client.delete(f"/api/core/projects/{self.project.id}", **_headers(self.org_admin_b))
        self.assertEqual(res.status_code, 403)
        self.assertTrue(models.Project.objects.filter(id=self.project.id).exists())

    def test_student_cannot_patch_project(self):
        res = self.client.patch(
            f"/api/core/projects/{self.project.id}",
            data={"progress": 100}, content_type="application/json",
            **_headers(self.student_a),
        )
        self.assertEqual(res.status_code, 403)

    def test_student_cannot_update_milestone(self):
        res = self.client.put(
            f"/api/core/milestones/{self.milestone.id}",
            data={"status": "Completed"}, content_type="application/json",
            **_headers(self.student_a),
        )
        self.assertEqual(res.status_code, 403)

    def test_student_cannot_delete_someone_elses_task(self):
        res = self.client.delete(f"/api/core/tasks/{self.task.id}", **_headers(self.student_a2))
        self.assertEqual(res.status_code, 403)
        res = self.client.delete(f"/api/core/tasks/{self.task.id}", **_headers(self.student_a))
        self.assertEqual(res.status_code, 200)

    def test_create_task_rejects_milestone_from_other_project(self):
        other = _project(self.org_a, self.faculty_a)
        other_ms = models.Milestone.objects.create(
            project=other, title="X", deadline="2026-06-01",
            created_by=self.faculty_a, firestore_id=str(uuid.uuid4()),
        )
        res = self.client.post(
            "/api/core/tasks",
            data={"project_id": str(self.project.id), "milestone_id": str(other_ms.id),
                  "title": "t", "deadline": "2026-05-01"},
            content_type="application/json", **_headers(self.faculty_a),
        )
        self.assertEqual(res.status_code, 400)

    def test_project_create_without_gitlab_succeeds(self):
        res = self.client.post(
            "/api/core/projects",
            data={"org_id": str(self.org_a.id), "title": "New", "start_date": "2026-01-01", "end_date": "2026-02-01"},
            content_type="application/json", **_headers(self.faculty_a),
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["repo_status"], "none")

    def test_faculty_cannot_create_project_in_other_org(self):
        res = self.client.post(
            "/api/core/projects",
            data={"org_id": str(self.org_b.id), "title": "New", "start_date": "2026-01-01", "end_date": "2026-02-01"},
            content_type="application/json", **_headers(self.faculty_a),
        )
        self.assertEqual(res.status_code, 403)


@override_settings(GITLAB_SYNC_TOKEN="", RATE_LIMIT_ENABLED=False)
class ClassroomAndTemplateScopingTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org_a = _org("org-a")
        self.org_b = _org("org-b")
        self.org_admin_a = _identity(role="organization", org_id="org-a")
        self.org_admin_b = _identity(role="organization", org_id="org-b")
        self.faculty_a = _identity(role="faculty", org_id="org-a")
        self.other_faculty_a = _identity(role="faculty", org_id="org-a")
        self.student_b = _identity(role="student", org_id="org-b")
        self.classroom = models.Classroom.objects.create(
            org=self.org_a, faculty=self.faculty_a, name="C1", firestore_id=str(uuid.uuid4())
        )

    def test_other_org_admin_cannot_update_or_delete_classroom(self):
        h = _headers(self.org_admin_b)
        res = self.client.put(
            f"/api/core/classrooms/{self.classroom.id}",
            data={"org_id": "org-a", "name": "hacked"}, content_type="application/json", **h,
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.client.delete(f"/api/core/classrooms/{self.classroom.id}", **h).status_code, 403)

    def test_faculty_cannot_enroll_into_other_faculty_classroom(self):
        res = self.client.get(
            f"/api/core/classrooms/{self.classroom.id}/students/available",
            **_headers(self.other_faculty_a),
        )
        self.assertEqual(res.status_code, 403)

    def test_faculty_mentor_sees_but_cannot_manage_other_faculty_classroom(self):
        project = _project(self.org_a, self.faculty_a)
        project.classroom = self.classroom
        project.save()
        models.ProjectMentor.objects.create(project=project, mentor=self.other_faculty_a)
        h = _headers(self.other_faculty_a)
        # Mentoring a project makes it and its classroom visible...
        res = self.client.get("/api/core/projects", **h)
        self.assertEqual(res.status_code, 200)
        self.assertIn(str(project.id), [str(p["id"]) for p in res.json()])
        self.assertEqual(self.client.get(f"/api/core/classrooms/{self.classroom.id}", **h).status_code, 200)
        # ...but does not grant enrollment management of that classroom.
        self.assertEqual(
            self.client.get(f"/api/core/classrooms/{self.classroom.id}/students/available", **h).status_code, 403
        )
        student = _identity(role="student", org_id="org-a")
        res = self.client.post(
            f"/api/core/classrooms/{self.classroom.id}/enroll",
            data={"student_id": str(student.id)}, content_type="application/json", **h,
        )
        self.assertEqual(res.status_code, 403)

    def test_cannot_enroll_student_from_other_org(self):
        res = self.client.post(
            f"/api/core/classrooms/{self.classroom.id}/enroll",
            data={"student_id": str(self.student_b.id)}, content_type="application/json",
            **_headers(self.org_admin_a),
        )
        self.assertEqual(res.status_code, 422)

    def test_template_scoping(self):
        tpl = models.Template.objects.create(org=self.org_a, title="T", firestore_id=str(uuid.uuid4()))
        res = self.client.put(
            f"/api/core/templates/{tpl.id}", data={"title": "x"},
            content_type="application/json", **_headers(self.org_admin_b),
        )
        self.assertEqual(res.status_code, 403)
        res = self.client.put(
            f"/api/core/templates/{tpl.id}", data={"title": "x"},
            content_type="application/json", **_headers(self.faculty_a),
        )
        self.assertEqual(res.status_code, 403)
        res = self.client.put(
            f"/api/core/templates/{tpl.id}", data={"title": "renamed"},
            content_type="application/json", **_headers(self.org_admin_a),
        )
        self.assertEqual(res.status_code, 200)


@override_settings(GITLAB_SYNC_TOKEN="", RATE_LIMIT_ENABLED=False)
class OrganizationInviteTokenTest(TestCase):
    def test_org_invite_link_activates_account(self):
        admin = _identity(role="admin")
        with patch("apps.core.api.send_invite_email", return_value=True) as send:
            res = Client().post(
                "/api/core/organizations",
                data={"name": "Acme", "slug": "acme", "email": "acme@example.com"},
                content_type="application/json", **_headers(admin),
            )
        self.assertEqual(res.status_code, 200)
        link = send.call_args.kwargs["invite_link"]
        raw_token = link.split("token=", 1)[1]
        org_identity = Identity.objects.get(email="acme@example.com")
        self.assertNotEqual(org_identity.invite_token, raw_token)  # stored hashed
        res = Client().post(
            "/api/auth/set-password",
            data={"token": raw_token, "password": "CorrectHorse123!"},
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        org_identity.refresh_from_db()
        self.assertTrue(org_identity.is_active)
