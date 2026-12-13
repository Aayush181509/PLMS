# backend/apps/core/tests/test_repo_provisioning.py
import uuid
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.auth.models import Identity
from apps.core import models
from apps.core.gitlab_client import DEVELOPER, MAINTAINER, REPORTER, GitLabError
from apps.core.repo_service import desired_access, provision, sync_members
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _identity(role, org="kings", **kw):
    data = {"email": f"{role}{uuid.uuid4().hex[:6]}@kings.edu.np", "name": role.title(),
            "role": role, "org_id": org, "is_active": True, "account_status": "ACTIVE",
            "email_verified": True}
    data.update(kw)
    return Identity.objects.create(**data)


@override_settings(GITLAB_SYNC_TOKEN="t", GITLAB_GROUP_ID="100")
class RepoProvisioningTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        self.org = models.Organization.objects.create(
            name="Kings College", slug="kings", is_verified=True, firestore_id=str(uuid.uuid4()))
        self.faculty = _identity("faculty")
        self.classroom = models.Classroom.objects.create(
            org=self.org, faculty=self.faculty, name="Project Mentorship", firestore_id=str(uuid.uuid4()))
        self.student = _identity("student")
        self.mentor = _identity("mentor")
        self.org_admin = _identity("organization")
        self.super_admin = _identity("admin", org="")
        self.other_org_admin = _identity("organization", org="other")
        self.project = models.Project.objects.create(
            org=self.org, classroom=self.classroom, owner=self.faculty, title="Library System",
            start_date="2026-01-01", end_date="2026-12-31", firestore_id=str(uuid.uuid4()))
        # Member signals defer a sync to commit; run them now (no repo yet, so a no-op)
        # so later changes in a test schedule their own.
        with self.captureOnCommitCallbacks(execute=True):
            models.ProjectMember.objects.create(project=self.project, member=self.student, joined_at="2026-01-01")
            models.ProjectMentor.objects.create(project=self.project, mentor=self.mentor)

    def _levels(self):
        self.project.refresh_from_db()
        by_gitlab_id = self.fake.members[self.project.gitlab_project_id]
        return {i.id: by_gitlab_id.get(i.gitlab_user_id)
                for i in Identity.objects.exclude(gitlab_user_id=None)}

    def test_repo_created_in_group_per_classroom(self):
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        full = self.fake.projects[self.project.gitlab_project_id]["full_path"]
        cls = f"project-mentorship-{self.classroom.id.hex[:6]}"
        self.assertEqual(full, f"plms/kings/{cls}/library-system-{self.project.id.hex[:6]}")
        self.assertTrue(self.project.repo_url.endswith(full))

    def test_awkward_title_and_long_description_are_made_valid_for_gitlab(self):
        self.project.title = "CareSathi \u2014 Elder Care (Team Marvels)"
        self.project.description = "x" * 5000
        self.project.save()
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        repo = self.fake.projects[self.project.gitlab_project_id]
        self.assertEqual(repo["name"], "CareSathi Elder Care Team Marvels")
        self.assertEqual(len(repo["description"]), 2000)

    def test_group_names_are_made_valid_for_gitlab(self):
        self.org.name = "Kings & Co"
        self.org.save()
        self.classroom.name = "Capstone: 2026 & AI \u2014 Lab"
        self.classroom.save()
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        names = [g["name"] for g in self.fake.groups.values() if "name" in g]
        self.assertIn("Kings Co", names)
        self.assertIn("Capstone 2026 AI Lab", names)
        for n in names:
            self.assertRegex(n, r"^[\w.()\- ]+$")

    def test_role_mapping(self):
        provision(self.project)
        levels = self._levels()
        self.assertEqual(levels[self.faculty.id], MAINTAINER)
        self.assertEqual(levels[self.student.id], DEVELOPER)
        self.assertEqual(levels[self.mentor.id], REPORTER)
        self.assertEqual(levels[self.org_admin.id], REPORTER)
        self.assertEqual(levels[self.super_admin.id], REPORTER)
        self.assertNotIn(self.other_org_admin.id, levels)

    def test_frozen_and_read_and_none(self):
        provision(self.project)
        pm = models.ProjectMember.objects.get(project=self.project, member=self.student)
        pm.repo_access = models.RepoAccessLevel.READ
        pm.save()
        sync_members(self.project)
        self.assertEqual(self._levels()[self.student.id], REPORTER)
        pm.repo_access = models.RepoAccessLevel.NONE
        pm.save()
        sync_members(self.project)
        self.assertIsNone(self._levels()[self.student.id])
        pm.repo_access = models.RepoAccessLevel.WRITE
        pm.save()
        self.project.repo_frozen = True
        self.project.save()
        sync_members(self.project)
        self.assertEqual(self._levels()[self.student.id], REPORTER)

    def test_removed_member_loses_access_but_bot_stays(self):
        provision(self.project)
        models.ProjectMentor.objects.filter(project=self.project).delete()
        sync_members(self.project)
        self.assertIsNone(self._levels()[self.mentor.id])
        self.assertEqual(self.fake.members[self.project.gitlab_project_id][FakeGitLabClient.BOT_ID], 50)

    def test_highest_role_wins(self):
        models.ProjectMember.objects.create(project=self.project, member=self.mentor, joined_at="2026-01-01")
        self.assertEqual(desired_access(self.project)[self.mentor.id], DEVELOPER)

    def test_inactive_identity_has_no_access(self):
        self.student.is_active = False
        self.student.save()
        self.assertNotIn(self.student.id, desired_access(self.project))

    def test_project_without_classroom(self):
        self.project.classroom = None
        self.project.save()
        provision(self.project)
        full = self.fake.projects[self.project.gitlab_project_id]["full_path"]
        self.assertTrue(full.startswith("plms/kings/no-classroom/"))

    def test_failure_marks_failed_and_does_not_raise(self):
        self.fake.fail_with(GitLabError("down", status_code=502))
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.FAILED)

    def test_classroom_faculty_change_resyncs(self):
        provision(self.project)
        new_faculty = _identity("faculty")
        self.classroom.faculty = new_faculty
        with self.captureOnCommitCallbacks(execute=True):
            self.classroom.save()
        levels = self._levels()
        self.assertEqual(levels[new_faculty.id], MAINTAINER)

    def test_transient_error_keeps_existing_member(self):
        from apps.core.repo_service import ensure_gitlab_user as real_ensure
        provision(self.project)
        student_id = self.student.id

        def flaky(identity, client=None, **kw):
            if identity.id == student_id:
                return None  # transient GitLab failure for the student only
            return real_ensure(identity, client, **kw)

        with patch("apps.core.repo_service.ensure_gitlab_user", side_effect=flaky):
            sync_members(self.project, ensure_users=True)
        self.assertEqual(self._levels()[student_id], DEVELOPER)

    def test_moving_project_to_other_classroom_resyncs(self):
        provision(self.project)
        old_faculty = self.faculty
        new_faculty = _identity("faculty")
        other_owner = _identity("faculty")
        classroom2 = models.Classroom.objects.create(
            org=self.org, faculty=new_faculty, name="Other", firestore_id=str(uuid.uuid4()))
        self.project.classroom = classroom2
        self.project.owner = other_owner
        with self.captureOnCommitCallbacks(execute=True):
            self.project.save()
        levels = self._levels()
        self.assertEqual(levels[new_faculty.id], MAINTAINER)
        self.assertEqual(levels[other_owner.id], MAINTAINER)
        self.assertIsNone(levels[old_faculty.id])

    def _expected_full_path(self):
        cls = f"project-mentorship-{self.classroom.id.hex[:6]}"
        return f"plms/kings/{cls}/library-system-{self.project.id.hex[:6]}"

    def test_existing_repo_at_path_is_adopted(self):
        provision(self.project)
        self.project.refresh_from_db()
        first_id = self.project.gitlab_project_id
        # Simulate PLMS having lost track of it (e.g. a timed-out create).
        models.Project.objects.filter(pk=self.project.pk).update(
            gitlab_project_id=None, repo_url="", repo_status=models.RepoStatus.FAILED)
        self.project.refresh_from_db()
        self.fake.calls.clear()
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        self.assertEqual(self.project.gitlab_project_id, first_id)
        self.assertNotIn("create_repo", self.fake.calls)

    def test_timed_out_create_is_adopted(self):
        real_create = self.fake.create_repo

        def create_then_time_out(*args, **kwargs):
            real_create(*args, **kwargs)
            raise GitLabError("Network error calling GitLab: read timeout")

        with patch.object(self.fake, "create_repo", side_effect=create_then_time_out):
            provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        self.assertEqual(self.fake.projects[self.project.gitlab_project_id]["full_path"],
                         self._expected_full_path())
        self.assertEqual(len(self.fake.projects), 1)

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_not_configured_is_noop(self):
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.NONE)
