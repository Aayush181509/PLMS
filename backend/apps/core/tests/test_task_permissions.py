import uuid
from django.test import TestCase, Client
from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
from apps.core import models


def _identity(**kwargs):
    defaults = {
        "email": f"user_{uuid.uuid4().hex[:6]}@example.com",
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


class TaskPermissionsTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.org = models.Organization.objects.create(
            name="Test Org", slug="test-org", is_verified=True, firestore_id=str(uuid.uuid4())
        )
        self.faculty = _identity(email="faculty@example.com", name="Faculty User", role="faculty", org_id=self.org.slug)
        self.student1 = _identity(email="student1@example.com", name="Student One", role="student", org_id=self.org.slug)
        self.student2 = _identity(email="student2@example.com", name="Student Two", role="student", org_id=self.org.slug)

        self.project = models.Project.objects.create(
            org=self.org,
            title="Test Project",
            description="Test Project Description",
            owner=self.faculty,
            status="In Progress",
            start_date="2026-01-01",
            end_date="2026-12-31",
            repo_url="",
            firestore_id=str(uuid.uuid4()),
        )

        models.ProjectMember.objects.create(project=self.project, member=self.student1, role="Student", joined_at="2026-01-01")
        models.ProjectMember.objects.create(project=self.project, member=self.student2, role="Student", joined_at="2026-01-01")

        self.milestone = models.Milestone.objects.create(
            project=self.project,
            title="Milestone 1",
            description="Phase 1",
            deadline="2026-06-30",
            status="In Progress",
            created_by=self.faculty,
            firestore_id=str(uuid.uuid4()),
        )

        self.s1_headers = _auth_header(self.client, self.student1)
        self.s2_headers = _auth_header(self.client, self.student2)
        self.faculty_headers = _auth_header(self.client, self.faculty)

        self.task1 = models.Task.objects.create(
            project=self.project,
            milestone=None,
            assignee=self.student1,
            title="Task 1 Assigned to Student 1",
            description="Description 1",
            priority="Medium",
            deadline="2026-05-01",
            status="To Do",
            firestore_id=str(uuid.uuid4()),
        )

    def test_student_changing_own_task_status_allowed(self):
        """Student changing status of task assigned to themselves is allowed."""
        res = self.client.patch(
            f"/api/core/tasks/{self.task1.id}",
            data={"status": "In Progress"},
            content_type="application/json",
            **self.s1_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.task1.refresh_from_db()
        self.assertEqual(self.task1.status, "In Progress")

    def test_student_changing_another_students_task_status_blocked(self):
        """Student changing status of another student's task is blocked (403)."""
        res = self.client.patch(
            f"/api/core/tasks/{self.task1.id}",
            data={"status": "Completed"},
            content_type="application/json",
            **self.s2_headers,
        )
        self.assertEqual(res.status_code, 403)
        self.task1.refresh_from_db()
        self.assertEqual(self.task1.status, "To Do")

    def test_student_setting_milestone_blocked(self):
        """Student setting milestone_id on creation or update is blocked (403)."""
        # Test creation block
        create_res = self.client.post(
            "/api/core/tasks",
            data={
                "project_id": str(self.project.id),
                "milestone_id": str(self.milestone.id),
                "title": "Student Created Milestone Task",
                "description": "Desc",
                "deadline": "2026-06-01",
            },
            content_type="application/json",
            **self.s1_headers,
        )
        self.assertEqual(create_res.status_code, 403)

        # Test update block
        update_res = self.client.patch(
            f"/api/core/tasks/{self.task1.id}",
            data={"milestone_id": str(self.milestone.id)},
            content_type="application/json",
            **self.s1_headers,
        )
        self.assertEqual(update_res.status_code, 403)

    def test_faculty_overriding_any_task_status_allowed(self):
        """Faculty changing status of any task is allowed."""
        res = self.client.patch(
            f"/api/core/tasks/{self.task1.id}",
            data={"status": "Completed"},
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.task1.refresh_from_db()
        self.assertEqual(self.task1.status, "Completed")

    def test_faculty_setting_milestone_allowed(self):
        """Faculty setting milestone_id on creation or update is allowed."""
        # Test update milestone
        update_res = self.client.patch(
            f"/api/core/tasks/{self.task1.id}",
            data={"milestone_id": str(self.milestone.id)},
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(update_res.status_code, 200)
        self.task1.refresh_from_db()
        self.assertEqual(str(self.task1.milestone_id), str(self.milestone.id))

        # Test create milestone
        create_res = self.client.post(
            "/api/core/tasks",
            data={
                "project_id": str(self.project.id),
                "milestone_id": str(self.milestone.id),
                "title": "Faculty Created Milestone Task",
                "description": "Desc",
                "deadline": "2026-06-01",
            },
            content_type="application/json",
            **self.faculty_headers,
        )
        self.assertEqual(create_res.status_code, 200)
