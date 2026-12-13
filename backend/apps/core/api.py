"""
Django Ninja routers for all PLMS domain data.

Every endpoint uses BearerAuth (JWT) and enforces queryset-level RBAC:
  - Admin:       sees everything
  - Organization: sees own org only (org__slug = identity.org_id)
  - Faculty:     sees own classroom projects + assigned projects
  - Mentor:      sees assigned projects only
  - Student:     sees enrolled projects only
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import secrets
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import quote

logger = logging.getLogger(__name__)

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.db.models import Q, QuerySet
from django.http import FileResponse
from django.utils import timezone
from ninja import Router, Schema, FilterSchema, Field, Body, File
from ninja.errors import HttpError
from ninja.files import UploadedFile

from apps.auth.auth import BearerAuth
from apps.auth.audit import log_security_event
from apps.auth.email import send_invite_email
from apps.auth.models import Identity
from apps.auth.permissions import get_effective_permissions, Permission
from apps.auth.ratelimit import ratelimit
from apps.core.gitlab_users import block_gitlab_user, ensure_gitlab_user, is_reserved_email
from apps.core import models
from apps.core.repo_service import archive_repo, provision
from apps.core.signals import _recalculate_milestone, schedule_identity_resync


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  RBAC helper                                                            ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

def _resolve_org(identity: Identity):
    """Return the Organization row for this identity, or None for super-admin."""
    if not identity.org_id:
        return None
    return models.Organization.objects.filter(slug=identity.org_id).first()


def _filter_projects(qs: QuerySet, identity: Identity) -> QuerySet:
    """Apply RBAC to a Project queryset.

    Visibility is relationship-based: a user can see a project if ANY apply:
    - they own or are a member of the project
    - they are the project's mentor
    - they are the assigned faculty of the project's classroom
    - they are in the same organization (Org role) or are Admin
    """
    role = identity.role
    if role == "admin":
        return qs
    org = _resolve_org(identity)
    if role == "organization":
        return qs.filter(org=org)
    if role == "faculty":
        classroom_ids = models.Classroom.objects.filter(
            faculty=identity
        ).values_list("id", flat=True)
        mentor_project_ids = models.ProjectMentor.objects.filter(
            mentor=identity
        ).values_list("project_id", flat=True)
        return qs.filter(
            Q(classroom_id__in=classroom_ids)
            | Q(owner=identity)
            | Q(id__in=mentor_project_ids)
        ).distinct()
    if role == "mentor":
        project_ids = models.ProjectMentor.objects.filter(
            mentor=identity
        ).values_list("project_id", flat=True)
        return qs.filter(id__in=project_ids)
    if role == "student":
        project_ids = models.ProjectMember.objects.filter(
            member=identity
        ).values_list("project_id", flat=True)
        return qs.filter(id__in=project_ids)
    return qs.none()


def _filter_classrooms(qs: QuerySet, identity: Identity) -> QuerySet:
    role = identity.role
    if role == "admin":
        return qs
    org = _resolve_org(identity)
    if role in ("organization",):
        return qs.filter(org=org)
    if role == "faculty":
        faculty_classroom_ids = models.Classroom.objects.filter(
            faculty=identity
        ).values_list("id", flat=True)
        mentor_project_ids = models.ProjectMentor.objects.filter(
            mentor=identity
        ).values_list("project_id", flat=True)
        mentor_classroom_ids = models.Project.objects.filter(
            id__in=mentor_project_ids
        ).exclude(classroom__isnull=True).values_list("classroom_id", flat=True)
        return qs.filter(
            Q(id__in=faculty_classroom_ids) | Q(id__in=mentor_classroom_ids)
        ).distinct()
    if role == "mentor":
        project_ids = models.ProjectMentor.objects.filter(
            mentor=identity
        ).values_list("project_id", flat=True)
        classroom_ids = models.Project.objects.filter(
            id__in=project_ids
        ).exclude(classroom__isnull=True).values_list("classroom_id", flat=True)
        return qs.filter(id__in=classroom_ids)
    if role == "student":
        return qs.filter(enrollments__student=identity)
    return qs.none()


def _filter_by_org(qs: QuerySet, identity: Identity) -> QuerySet:
    """Generic org-scoped filter for models with an `org` FK."""
    role = identity.role
    if role == "admin":
        return qs
    org = _resolve_org(identity)
    return qs.filter(org=org)


def _require_identity(request) -> Identity:
    identity = getattr(request, "auth", None)
    if identity is None:
        raise HttpError(401, "Authentication required.")
    return identity


def _require_faculty(request) -> Identity:
    """Permission gate for faculty-only writes.

    Evaluation grading is restricted to faculty: every other role (student,
    mentor, organization, admin) is read-only.  The check lives on the server so
    it holds regardless of what the UI renders.
    """
    identity = _require_identity(request)
    if identity.role != "faculty":
        raise HttpError(403, "Only faculty members can modify project evaluations.")
    return identity


def _require_project_manager(request, project: models.Project) -> Identity:
    """
    Permission gate for project repository management.

    Allows:
    - admin / organization (org-scoped)
    - faculty who owns the classroom (faculty_id == project.classroom.faculty_id)
    - faculty who owns the project (project.owner == faculty)

    Returns the identity on success, raises 403 otherwise.
    """
    identity = _require_identity(request)
    if identity.role in ("admin", "organization"):
        return identity
    if identity.role == "faculty":
        # Check classroom faculty - load classroom if not already loaded
        classroom = project.classroom
        if classroom is None and project.classroom_id:
            classroom = models.Classroom.objects.filter(id=project.classroom_id).first()
        if classroom and classroom.faculty_id == identity.id:
            return identity
        # Also allow project owner (if faculty)
        if project.owner_id == identity.id:
            return identity
    raise HttpError(403, "Only the classroom faculty, project owner, or admin can manage repository settings.")


def _get_or_404(model, obj_id, label: str):
    """Fetch by primary key; malformed ids are treated as not-found, not 500s."""
    try:
        obj = model.objects.filter(id=obj_id).first()
    except (ValidationError, ValueError):
        obj = None
    if obj is None:
        raise HttpError(404, f"{label} not found.")
    return obj


def _ensure_project_access(identity: Identity, project: models.Project) -> None:
    """Raise 403 unless the project is inside the caller's RBAC scope."""
    if not _filter_projects(models.Project.objects.filter(id=project.id), identity).exists():
        raise HttpError(403, "Access denied.")


def _get_accessible_project(identity: Identity, project_id) -> models.Project:
    project = _get_or_404(models.Project, project_id, "Project")
    _ensure_project_access(identity, project)
    return project


def _ensure_classroom_access(identity: Identity, classroom: models.Classroom) -> None:
    if not _filter_classrooms(models.Classroom.objects.filter(id=classroom.id), identity).exists():
        raise HttpError(403, "Access denied.")


def _ensure_classroom_manager(identity: Identity, classroom: models.Classroom) -> None:
    """Enrollment changes: admin, same-org organization, or the classroom's own faculty.

    Mentoring a project in a classroom makes the classroom visible, but does
    not let a faculty member manage its enrollment.
    """
    _ensure_classroom_access(identity, classroom)
    if identity.role == "faculty" and classroom.faculty_id != identity.id:
        raise HttpError(403, "Only the classroom faculty can manage enrollment.")


def _ensure_same_org(identity: Identity, org: Optional[models.Organization]) -> None:
    """Non-admins may only act on their own organization's records."""
    if identity.role == "admin":
        return
    own = _resolve_org(identity)
    if own is None or org is None or own.id != org.id:
        raise HttpError(403, "Access denied.")


def _require_permission(identity: Identity, perm: str) -> None:
    """Raise 403 if the identity doesn't have the required permission."""
    perms = get_effective_permissions(identity)
    if perm not in perms:
        raise HttpError(403, f"Permission denied: {perm} required.")


def _require_meeting_permission(identity: Identity, perm: str, meeting: models.Meeting) -> None:
    """Permission + project scope for acting on an existing meeting.

    Everyone is limited to meetings of projects they can see (same scoping as
    every other project resource). Students must also have attended.
    """
    _require_permission(identity, perm)
    _ensure_project_access(identity, meeting.project)
    if identity.role == "student" and not models.MeetingAttendee.objects.filter(
        meeting=meeting, identity=identity
    ).exists():
        raise HttpError(403, "You must be a participant of this meeting.")


def _ensure_can_write_mom(identity: Identity, meeting: models.Meeting) -> None:
    """Staff on the project may write minutes; students only if they attended."""
    _ensure_project_access(identity, meeting.project)
    if identity.role == "student" and not models.MeetingAttendee.objects.filter(
        meeting=meeting, identity=identity
    ).exists():
        raise HttpError(403, "You must be a participant of this meeting.")


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Project evaluation validation                                          ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

# Section key -> (score field, remarks field).  Order defines display order and
# the shape of both the write payload and the response.
EVALUATION_SECTIONS = [
    ("project", "project_score", "project_remarks"),
    ("attendance", "attendance_score", "attendance_remarks"),
    ("weekly_log", "weekly_log_score", "weekly_log_remarks"),
    ("git_commits", "git_commits_score", "git_commits_remarks"),
    ("contribution", "contribution_score", "contribution_remarks"),
    ("milestones", "milestones_score", "milestones_remarks"),
    ("objectives", "objectives_score", "objectives_remarks"),
]
EVALUATION_SECTION_MAX = models.EVALUATION_SECTION_MAX
EVALUATION_TOTAL_MAX = models.EVALUATION_TOTAL_MAX
EVALUATION_REMARK_MAX_LENGTH = models.EVALUATION_REMARK_MAX_LENGTH


def _validate_evaluation_payload(payload: dict) -> dict:
    """Validate and normalise a project-evaluation write body.

    Returns a dict of model field -> value, ready to pass to
    ``ProjectEvaluation.objects.create`` / ``setattr``.  Raises HttpError(400)
    with a human-readable message the frontend can surface verbatim.
    """
    if not isinstance(payload, dict):
        raise HttpError(400, "Request body must be a JSON object.")

    known_fields = {f for _, s, r in EVALUATION_SECTIONS for f in (s, r)}
    unknown = set(payload) - known_fields
    if unknown:
        raise HttpError(400, f"Unknown field(s): {', '.join(sorted(unknown))}.")

    cleaned: dict = {}
    errors: list[str] = []

    for section, score_field, remarks_field in EVALUATION_SECTIONS:
        section_max = EVALUATION_SECTION_MAX[section]
        label = section.replace("_", " ").title()

        if score_field in payload:
            raw = payload[score_field]
            # bool is a subclass of int — reject it explicitly so True != 1.
            if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
                errors.append(f"{label} score must be a number.")
            else:
                try:
                    value = float(str(raw).strip())
                except (TypeError, ValueError):
                    errors.append(f"{label} score must be a number.")
                else:
                    if not math.isfinite(value):
                        errors.append(f"{label} score must be a number.")
                    elif not value.is_integer():
                        errors.append(f"{label} score must be a whole number.")
                    elif not 0 <= value <= section_max:
                        errors.append(
                            f"{label} score must be between 0 and {section_max}."
                        )
                    else:
                        cleaned[score_field] = int(value)

        if remarks_field in payload:
            raw = payload[remarks_field]
            if raw is None:
                cleaned[remarks_field] = ""
            elif not isinstance(raw, str):
                errors.append(f"{label} remarks must be text.")
            elif len(raw) > EVALUATION_REMARK_MAX_LENGTH:
                errors.append(
                    f"{label} remarks must be {EVALUATION_REMARK_MAX_LENGTH} "
                    "characters or fewer."
                )
            else:
                cleaned[remarks_field] = raw.strip()

    if errors:
        raise HttpError(400, " ".join(errors))
    return cleaned


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Schemas                                                                ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

# --- Organization ---

class OrganizationOut(Schema):
    id: str
    name: str
    slug: str
    is_verified: bool
    is_revoked: bool = False
    created_at: str
    updated_at: str


class OrganizationCreateIn(Schema):
    name: str
    slug: str
    email: str
    is_verified: bool = True


class OrganizationVerifyIn(Schema):
    verified: bool


# --- Classroom ---

class ClassroomStudentIn(Schema):
    student_id: str

class ClassroomEnrollIn(Schema):
    student_id: Optional[str] = None
    email: Optional[str] = None

class ClassroomEnrollBatchIn(Schema):
    students: list[ClassroomEnrollIn]

class ClassroomEnrollResultOut(Schema):
    email: str
    success: bool
    error: Optional[str] = None
    alreadyEnrolled: bool = False

class EnrollableStudentOut(Schema):
    id: str
    email: str
    name: str
    role: str
    orgId: Optional[str] = None

class ClassroomIn(Schema):
    org_id: str
    faculty_id: Optional[str] = None
    name: str
    description: str = ""
    status: str = "Active"


class ClassroomUpdateIn(Schema):
    org_id: Optional[str] = None
    faculty_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None

class ClassroomOut(Schema):
    id: str
    org_id: str
    faculty_id: Optional[str]
    name: str
    description: str
    status: str
    students: list[dict]
    created_at: str
    updated_at: str


# --- Project ---

class ProjectMemberIn(Schema):
    member_id: str
    role: str = "Contributor"
    department: str = ""
    joined_date: str = ""

class ProjectMentorIn(Schema):
    mentor_id: str
    designation: str = ""
    department: str = ""
    expertise: str = ""

class ProjectIn(Schema):
    org_id: str
    classroom_id: Optional[str] = None
    title: str
    description: str = ""
    owner_id: Optional[str] = None
    start_date: str
    end_date: str
    status: str = "Draft"
    progress: int = 0
    attachments: list[str] = []
    repo_url: str = ""
    team_members: list[ProjectMemberIn] = []
    mentors: list[ProjectMentorIn] = []

class ProjectOut(Schema):
    id: str
    org_id: str
    classroom_id: Optional[str]
    title: str
    description: str
    owner_id: str
    start_date: str
    end_date: str
    status: str
    progress: int
    attachments: list[str]
    repo_url: str
    team_members: list[dict]
    mentors: list[dict]
    created_at: str
    updated_at: str


# --- Milestone ---

class MilestoneIn(Schema):
    project_id: str
    title: str
    description: str = ""
    deadline: str
    status: str = "Pending"
    completion_percentage: int = 0

class MilestoneOut(Schema):
    id: str
    project_id: str
    title: str
    description: str
    deadline: str
    status: str
    completion_percentage: int
    created_by: str
    created_at: str
    updated_at: str


# --- Task ---

class TaskIn(Schema):
    project_id: str
    milestone_id: Optional[str] = None
    title: str
    description: str = ""
    assignee_id: Optional[str] = None
    priority: str = "Medium"
    deadline: str
    status: str = "To Do"
    dependencies: list[str] = []

class TaskOut(Schema):
    id: str
    project_id: str
    milestone_id: Optional[str]
    title: str
    description: str
    assignee_id: Optional[str]
    assignee_name: str
    priority: str
    deadline: str
    status: str
    dependencies: list[str]
    attachments: list[str]
    created_at: str
    updated_at: str


# --- Comment ---

class CommentIn(Schema):
    project_id: str
    task_id: Optional[str] = None
    milestone_id: Optional[str] = None
    message: str
    attachment: str = ""

class CommentOut(Schema):
    id: str
    project_id: str
    task_id: Optional[str]
    milestone_id: Optional[str]
    author_id: str
    author_name: str
    message: str
    attachment: str
    created_at: str


# --- MentorFeedback ---

class MentorFeedbackIn(Schema):
    project_id: str
    feedback_text: str
    rating: int
    risk_flag: str

class MentorFeedbackOut(Schema):
    id: str
    mentor_id: str
    mentor_name: str
    project_id: str
    feedback_text: str
    rating: int
    risk_flag: str
    created_at: str


# --- WeeklyLog ---

class WeeklyLogIn(Schema):
    project_id: str
    week_number: int
    date: str
    content: str
    status: str = "pending"
    feedback: str = ""

class WeeklyLogOut(Schema):
    id: str
    project_id: str
    author_id: str
    author_name: str
    week_number: int
    date: str
    content: str
    status: str
    feedback: str
    created_at: str
    updated_at: str


# --- Meeting ---

class MeetingIn(Schema):
    project_id: str
    title: str
    date: str
    link: str = ""
    status: str = "Scheduled"
    minutes: str = ""
    next_steps: str = ""
    attendees: list[str] = []

class MeetingOut(Schema):
    id: str
    project_id: str
    title: str
    date: str
    link: str
    status: str
    minutes: str
    next_steps: str
    student_notes: str
    attendees: list[dict]
    created_at: str
    updated_at: str


class MeetingStudentNotesIn(Schema):
    student_notes: str = ""


class MeetingNoteIn(Schema):
    content: str


class MeetingNotesIn(Schema):
    """Official Minutes-of-Meeting fields stored on the meeting itself."""

    minutes: str = ""
    next_steps: str = ""
    student_notes: str = ""


class MeetingNoteOut(Schema):
    id: str
    meeting_id: str
    author_id: str
    author_name: str
    content: str
    created_at: str


# --- Notification ---

class NotificationOut(Schema):
    id: str
    user_id: str
    title: str
    message: str
    type: str
    read: bool
    link: str
    created_at: str


# --- Evaluation ---

class EvaluationIn(Schema):
    project_id: str
    student_id: str
    mentor_id: str
    communication_score: int
    execution_score: int
    quality_score: int
    final_grade: str
    comments: str = ""

class EvaluationOut(Schema):
    id: str
    project_id: str
    student_id: str
    mentor_id: str
    communication_score: int
    execution_score: int
    quality_score: int
    final_grade: str
    comments: str
    created_at: str


# --- ProjectEvaluation (faculty-entered 100-point rubric) ---

class ProjectEvaluationOut(Schema):
    project_id: str
    project_score: int
    project_remarks: str
    attendance_score: int
    attendance_remarks: str
    weekly_log_score: int
    weekly_log_remarks: str
    git_commits_score: int
    git_commits_remarks: str
    contribution_score: int
    contribution_remarks: str
    milestones_score: int
    milestones_remarks: str
    objectives_score: int
    objectives_remarks: str
    total_score: int
    total_max: int
    evaluated_by_id: Optional[str]
    evaluated_by_name: str
    updated_at: str


# --- Template ---

class TemplateIn(Schema):
    org_id: Optional[str] = None
    title: str
    description: str = ""
    phases: list[str] = []
    milestones: list[dict] = []

class TemplateOut(Schema):
    id: str
    org_id: Optional[str]
    title: str
    description: str
    phases: list[str]
    milestones: list[dict]
    created_at: str
    updated_at: str


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Serializers (model → output schema)                                    ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

def _serialize_project(p: models.Project) -> dict:
    members = []
    for m in p.memberships.select_related("member").all():
        members.append({
            "user_id": str(m.member_id),
            "full_name": m.member.name,
            "email": m.member.email,
            "role": m.role,
            "department": m.department,
            "joined_date": str(m.joined_at),
            "repo_access": m.repo_access,
        })
    mentors = []
    for m in p.mentor_assignments.select_related("mentor").all():
        mentors.append({
            "mentor_id": str(m.mentor_id),
            "name": m.mentor.name,
            "email": m.mentor.email,
            "designation": m.designation,
            "department": m.department,
            "expertise": m.expertise,
        })
    return {
        "id": str(p.id),
        "org_id": str(p.org_id),
        "classroom_id": str(p.classroom_id) if p.classroom_id else None,
        "title": p.title,
        "description": p.description,
        "owner_id": str(p.owner_id),
        "start_date": str(p.start_date),
        "end_date": str(p.end_date),
        "status": p.status,
        "progress": p.progress,
        "attachments": p.attachments or [],
        "repo_url": p.repo_url or "",
        "gitlab_project_id": p.gitlab_project_id,
        "repo_status": p.repo_status,
        "repo_frozen": p.repo_frozen,
        "team_members": members,
        "mentors": mentors,
        "created_at": p.created_at.isoformat() if p.created_at else "",
        "updated_at": p.updated_at.isoformat() if p.updated_at else "",
    }


def _serialize_classroom(c: models.Classroom) -> dict:
    students = []
    for e in c.enrollments.select_related("student").all():
        students.append({
            "user_id": str(e.student_id),
            "email": e.student.email,
            "name": e.student.name,
        })
    return {
        "id": str(c.id),
        "org_id": str(c.org_id),
        "faculty_id": str(c.faculty_id) if c.faculty_id else None,
        "name": c.name,
        "description": c.description,
        "status": c.status,
        "students": students,
        "created_at": c.created_at.isoformat() if c.created_at else "",
        "updated_at": c.updated_at.isoformat() if c.updated_at else "",
    }


def _serialize_task(t: models.Task) -> dict:
    deps = list(
        t.unblocks.values_list("to_task__firestore_id", flat=True)
    )
    if not deps or deps[0] is None:
        deps = [str(d.to_task_id) for d in t.unblocks.all()]
    return {
        "id": str(t.id),
        "project_id": str(t.project_id),
        "milestone_id": str(t.milestone_id) if t.milestone_id else None,
        "title": t.title,
        "description": t.description,
        "assignee_id": str(t.assignee_id) if t.assignee_id else None,
        "assignee_name": t.assignee.name if t.assignee_id else "",
        "priority": t.priority,
        "deadline": str(t.deadline),
        "status": t.status,
        "dependencies": deps,
        "attachments": t.attachments or [],
        "created_at": t.created_at.isoformat() if t.created_at else "",
        "updated_at": t.updated_at.isoformat() if t.updated_at else "",
    }


def _serialize_comment(c: models.Comment) -> dict:
    return {
        "id": str(c.id),
        "project_id": str(c.project_id),
        "task_id": str(c.task_id) if c.task_id else None,
        "milestone_id": str(c.milestone_id) if c.milestone_id else None,
        "author_id": str(c.author_id),
        "author_name": c.author.name,
        "message": c.message,
        "attachment": c.attachment or "",
        "created_at": c.created_at.isoformat() if c.created_at else "",
    }


def _serialize_task_milestone_history(h: models.TaskMilestoneHistory) -> dict:
    return {
        "id": str(h.id),
        "task_id": str(h.task_id),
        "from_milestone_id": str(h.from_milestone_id) if h.from_milestone_id else None,
        "from_milestone_title": (
            h.from_milestone_title
            or (h.from_milestone.title if h.from_milestone_id else "")
        ) or None,
        "to_milestone_id": str(h.to_milestone_id) if h.to_milestone_id else None,
        "to_milestone_title": (
            h.to_milestone_title
            or (h.to_milestone.title if h.to_milestone_id else "")
        ) or None,
        "changed_by": h.changed_by.name if h.changed_by_id else "System",
        "changed_by_email": h.changed_by.email if h.changed_by_id else "",
        "changed_at": h.changed_at.isoformat() if h.changed_at else "",
    }


def _serialize_feedback(f: models.MentorFeedback) -> dict:
    return {
        "id": str(f.id),
        "mentor_id": str(f.mentor_id),
        "mentor_name": f.mentor.name,
        "project_id": str(f.project_id),
        "feedback_text": f.feedback_text,
        "rating": f.rating,
        "risk_flag": f.risk_flag,
        "created_at": f.created_at.isoformat() if f.created_at else "",
    }


def _serialize_log(l: models.WeeklyLog) -> dict:
    return {
        "id": str(l.id),
        "project_id": str(l.project_id),
        "author_id": str(l.author_id),
        "author_name": l.author.name,
        "week_number": l.week_number,
        "date": str(l.date),
        "content": l.content,
        "status": l.status,
        "feedback": l.feedback or "",
        "created_at": l.created_at.isoformat() if l.created_at else "",
        "updated_at": l.updated_at.isoformat() if l.updated_at else "",
    }


def _serialize_meeting(m: models.Meeting) -> dict:
    attendees = []
    for a in m.attendee_links.select_related("identity").all():
        attendees.append({
            "id": str(a.identity_id),
            "name": a.identity.name,
            "email": a.identity.email,
        })
    return {
        "id": str(m.id),
        "project_id": str(m.project_id),
        "title": m.title,
        "date": m.date.isoformat() if m.date else "",
        "link": m.link or "",
        "status": m.status,
        "minutes": m.minutes or "",
        "next_steps": m.next_steps or "",
        "student_notes": m.student_notes or "",
        "attendees": attendees,
        "created_at": m.created_at.isoformat() if m.created_at else "",
        "updated_at": m.updated_at.isoformat() if m.updated_at else "",
    }


def _serialize_meeting_note(n: models.MeetingNote) -> dict:
    return {
        "id": str(n.id),
        "meeting_id": str(n.meeting_id),
        "author_id": str(n.author_id),
        "author_name": n.author.name if n.author_id else "",
        "content": n.content,
        "created_at": n.created_at.isoformat() if n.created_at else "",
    }


def _serialize_milestone_summary(s: models.MilestoneSummary) -> dict:
    uploader_name = s.uploader.name or s.uploader.email
    return {
        "id": str(s.id),
        "milestone_id": str(s.milestone_id),
        "uploader_id": str(s.uploader_id),
        "uploader_name": uploader_name,
        "filename": s.original_filename,
        "content_type": s.content_type,
        "size": s.size,
        "created_at": s.created_at.isoformat() if s.created_at else "",
        "download_url": (
            f"/core/milestones/{s.milestone_id}/summary/{s.id}/download"
        ),
    }


def _serialize_notification(n: models.Notification) -> dict:
    return {
        "id": str(n.id),
        "user_id": str(n.user_id),
        "title": n.title,
        "message": n.message,
        "type": n.type,
        "read": n.read,
        "link": n.link or "",
        "created_at": n.created_at.isoformat() if n.created_at else "",
    }


def _serialize_evaluation(e: models.Evaluation) -> dict:
    return {
        "id": str(e.id),
        "project_id": str(e.project_id),
        "student_id": str(e.student_id),
        "mentor_id": str(e.mentor_id),
        "communication_score": e.communication_score,
        "execution_score": e.execution_score,
        "quality_score": e.quality_score,
        "final_grade": e.final_grade,
        "comments": e.comments or "",
        "created_at": e.created_at.isoformat() if e.created_at else "",
    }


def _serialize_project_evaluation(e: models.ProjectEvaluation) -> dict:
    data = {
        "project_id": str(e.project_id),
        "total_score": e.total_score,
        "total_max": EVALUATION_TOTAL_MAX,
        "evaluated_by_id": str(e.evaluated_by_id) if e.evaluated_by_id else None,
        "evaluated_by_name": (
            (e.evaluated_by.name or e.evaluated_by.email) if e.evaluated_by_id else ""
        ),
        "updated_at": e.updated_at.isoformat() if e.updated_at else "",
    }
    for _, score_field, remarks_field in EVALUATION_SECTIONS:
        data[score_field] = getattr(e, score_field)
        data[remarks_field] = getattr(e, remarks_field) or ""
    return data


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Router                                                                 ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

router = Router(tags=["core"])


# ─── Organizations ───────────────────────────────────────────

@router.get("/organizations", auth=BearerAuth())
def list_organizations(request):
    identity = _require_identity(request)
    qs = models.Organization.objects.all()
    if identity.role != "admin":
        qs = qs.filter(slug=identity.org_id)
    return [
        {
            "id": str(o.id), "name": o.name, "slug": o.slug,
            "is_verified": o.is_verified, "is_revoked": o.is_revoked,
            "created_at": o.created_at.isoformat(),
            "updated_at": o.updated_at.isoformat(),
        }
        for o in qs
    ]


@router.get("/organizations/{org_id}", auth=BearerAuth())
def get_organization(request, org_id: str):
    identity = _require_identity(request)
    o = models.Organization.objects.filter(id=org_id).first()
    if o is None:
        raise HttpError(404, "Organization not found.")
    if identity.role != "admin" and o.slug != identity.org_id:
        raise HttpError(403, "Access denied.")
    return {
        "id": str(o.id), "name": o.name, "slug": o.slug,
        "is_verified": o.is_verified, "is_revoked": o.is_revoked,
        "created_at": o.created_at.isoformat(),
        "updated_at": o.updated_at.isoformat(),
    }


# ─── Classrooms ──────────────────────────────────────────────

@router.get("/classrooms", auth=BearerAuth())
def list_classrooms(request):
    identity = _require_identity(request)
    qs = models.Classroom.objects.select_related("org", "faculty").all()
    qs = _filter_classrooms(qs, identity)
    return [_serialize_classroom(c) for c in qs]


@router.get("/classrooms/{classroom_id}", auth=BearerAuth())
def get_classroom(request, classroom_id: str):
    identity = _require_identity(request)
    c = models.Classroom.objects.select_related("org", "faculty").filter(id=classroom_id).first()
    if c is None:
        raise HttpError(404, "Classroom not found.")
    qs = _filter_classrooms(models.Classroom.objects.all(), identity)
    if not qs.filter(id=c.id).exists():
        raise HttpError(403, "Access denied.")
    return _serialize_classroom(c)


def _resolve_classroom_faculty(ref: str, org: models.Organization) -> Identity:
    """Resolve a faculty by id or email; it must be a faculty of the classroom's org."""
    ref = (ref or "").strip()
    try:
        uuid.UUID(ref)
        faculty = Identity.objects.filter(id=ref).first()
    except (ValueError, ValidationError):
        faculty = Identity.objects.filter(email__iexact=ref).first()
    if faculty is None:
        raise HttpError(404, "Faculty not found.")
    if faculty.role != "faculty":
        raise HttpError(422, "The selected account is not a faculty member.")
    if faculty.org_id != org.slug:
        raise HttpError(422, "The selected faculty belongs to a different organization.")
    return faculty


@router.post("/classrooms", auth=BearerAuth())
def create_classroom(request, payload: ClassroomIn):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Only admin or organization can create classrooms.")
    if not payload.org_id or not payload.org_id.strip():
        raise HttpError(422, "org_id is required and must be a valid UUID or slug.")
    try:
        uuid.UUID(str(payload.org_id))
        org = models.Organization.objects.filter(id=payload.org_id).first()
    except (ValueError, ValidationError):
        org = models.Organization.objects.filter(slug=payload.org_id).first()
    if org is None:
        raise HttpError(404, "Organization not found.")
    if identity.role == "organization" and org.slug != identity.org_id:
        raise HttpError(403, "Cannot create classroom for another organization.")
    faculty = None
    if payload.faculty_id and payload.faculty_id.strip():
        faculty = _resolve_classroom_faculty(payload.faculty_id, org)
    c = models.Classroom.objects.create(
        org=org, faculty=faculty,
        name=payload.name, description=payload.description,
        status=payload.status, firestore_id=str(uuid.uuid4()),
    )
    return _serialize_classroom(c)


@router.put("/classrooms/{classroom_id}", auth=BearerAuth())
def update_classroom(request, classroom_id: str, payload: ClassroomUpdateIn):
    identity = _require_identity(request)
    c = _get_or_404(models.Classroom, classroom_id, "Classroom")
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Access denied.")
    _ensure_same_org(identity, c.org)
    # Only fields present in the request body are changed. For faculty_id,
    # an explicit null or "" unassigns the faculty; omitting it leaves it as is.
    if "faculty_id" in payload.model_fields_set:
        if payload.faculty_id and payload.faculty_id.strip():
            c.faculty = _resolve_classroom_faculty(payload.faculty_id, c.org)
        else:
            c.faculty = None
    if payload.name is not None:
        c.name = payload.name
    if payload.description is not None:
        c.description = payload.description
    if payload.status is not None:
        c.status = payload.status
    c.save()
    return _serialize_classroom(c)


@router.post("/classrooms/{classroom_id}/enroll", auth=BearerAuth())
def enroll_student(request, classroom_id: str, payload: ClassroomStudentIn):
    identity = _require_identity(request)
    c = _get_or_404(models.Classroom, classroom_id, "Classroom")
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Access denied.")
    _ensure_classroom_manager(identity, c)
    student = _get_or_404(Identity, payload.student_id, "Student")
    if student.role != "student":
        raise HttpError(422, "Account is not a student.")
    if student.org_id != c.org.slug:
        raise HttpError(422, "Student belongs to a different organization.")
    models.ClassroomStudent.objects.get_or_create(classroom=c, student=student)
    return _serialize_classroom(c)


@router.get("/classrooms/{classroom_id}/students/available", response=list[EnrollableStudentOut], auth=BearerAuth())
def available_students(request, classroom_id: str):
    """Students eligible for enrollment: same org, role=student, not already enrolled."""
    identity = _require_identity(request)
    c = _get_or_404(models.Classroom, classroom_id, "Classroom")
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Access denied.")
    _ensure_classroom_manager(identity, c)
    org = models.Organization.objects.filter(id=c.org_id).first()
    if org is None:
        return []
    enrolled_ids = set(c.enrollments.values_list("student_id", flat=True))
    students = (
        Identity.objects.filter(role="student", org_id=org.slug)
        .exclude(id__in=enrolled_ids)
        .order_by("name")
    )
    return [
        {
            "id": str(s.id),
            "email": s.email,
            "name": s.name,
            "role": s.role,
            "orgId": s.org_id,
        }
        for s in students
    ]


@router.post("/classrooms/{classroom_id}/enroll/batch", response=list[ClassroomEnrollResultOut], auth=BearerAuth())
def enroll_students_batch(request, classroom_id: str, payload: ClassroomEnrollBatchIn):
    """Batch-enroll students in one call, returning a per-row result.

    Each row is resolved by student_id or email and processed independently,
    so an unknown/duplicate entry fails that row without rolling back the rest.
    """
    identity = _require_identity(request)
    c = _get_or_404(models.Classroom, classroom_id, "Classroom")
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Access denied.")
    _ensure_classroom_manager(identity, c)
    results = []
    for item in payload.students:
        try:
            if item.student_id:
                student = Identity.objects.filter(id=item.student_id).first()
            elif item.email:
                student = Identity.objects.filter(email__iexact=item.email.strip()).first()
            else:
                raise HttpError(422, "student_id or email is required.")
            if student is None:
                raise HttpError(404, "No student account found for this email.")
            if student.role != "student":
                raise HttpError(422, "Account is not a student.")
            if student.org_id != c.org.slug:
                raise HttpError(422, "Student belongs to a different organization.")
            _, created = models.ClassroomStudent.objects.get_or_create(classroom=c, student=student)
            results.append({
                "email": student.email,
                "success": True,
                "alreadyEnrolled": not created,
            })
        except HttpError as e:
            results.append({
                "email": item.email or "",
                "success": False,
                "error": getattr(e, "detail", None) or str(e),
            })
        except Exception as e:
            results.append({
                "email": item.email or "",
                "success": False,
                "error": str(e),
            })
    return results


@router.delete("/classrooms/{classroom_id}/students/{student_id}", auth=BearerAuth())
def unenroll_student(request, classroom_id: str, student_id: str):
    identity = _require_identity(request)
    c = _get_or_404(models.Classroom, classroom_id, "Classroom")
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Access denied.")
    _ensure_classroom_manager(identity, c)
    models.ClassroomStudent.objects.filter(classroom=c, student_id=student_id).delete()
    return {"ok": True}


@router.delete("/classrooms/{classroom_id}", auth=BearerAuth())
def delete_classroom(request, classroom_id: str):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Access denied.")
    c = _get_or_404(models.Classroom, classroom_id, "Classroom")
    _ensure_same_org(identity, c.org)
    c.delete()
    return {"ok": True}


# ─── Projects ────────────────────────────────────────────────

@router.get("/projects", auth=BearerAuth())
def list_projects(request):
    identity = _require_identity(request)
    qs = models.Project.objects.select_related("org", "classroom", "owner").all()
    qs = _filter_projects(qs, identity)
    return [_serialize_project(p) for p in qs]


@router.get("/projects/{project_id}", auth=BearerAuth())
def get_project(request, project_id: str):
    identity = _require_identity(request)
    p = models.Project.objects.select_related("org", "classroom", "owner").filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    return _serialize_project(p)


@router.get("/projects/by-org/{org_slug}", auth=BearerAuth())
def list_projects_by_org(request, org_slug: str):
    identity = _require_identity(request)
    qs = models.Project.objects.select_related("org", "classroom", "owner").all()
    qs = _filter_projects(qs, identity)
    org = models.Organization.objects.filter(slug=org_slug).first()
    if org:
        qs = qs.filter(org=org)
    return [_serialize_project(p) for p in qs]


@router.get("/projects/by-classroom/{classroom_id}", auth=BearerAuth())
def list_projects_by_classroom(request, classroom_id: str):
    identity = _require_identity(request)
    qs = models.Project.objects.select_related("org", "classroom", "owner").filter(
        classroom_id=classroom_id
    )
    qs = _filter_projects(qs, identity)
    return [_serialize_project(p) for p in qs]


@router.post("/projects", auth=BearerAuth())
def create_project(request, payload: ProjectIn):
    identity = _require_identity(request)
    # Restrict project creation to admin, organization, and faculty
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Only admin, organization, or faculty members can create projects.")
    org = _get_or_404(models.Organization, payload.org_id, "Organization")
    _ensure_same_org(identity, org)
    owner = None
    if payload.owner_id:
        if not payload.owner_id.strip():
            raise HttpError(422, "owner_id must not be empty if provided.")
        try:
            uuid.UUID(str(payload.owner_id))
            owner = Identity.objects.filter(id=payload.owner_id).first()
        except (ValueError, ValidationError):
            owner = Identity.objects.filter(email__iexact=payload.owner_id.strip()).first()
        if owner is None:
            raise HttpError(404, "Owner not found.")
    else:
        owner = identity
    classroom = None
    if payload.classroom_id:
        classroom = _get_or_404(models.Classroom, payload.classroom_id, "Classroom")
        if classroom.org_id != org.id:
            raise HttpError(422, "Classroom belongs to a different organization.")

    with transaction.atomic():
        p = models.Project.objects.create(
            org=org, classroom=classroom, owner=owner,
            title=payload.title, description=payload.description,
            start_date=payload.start_date, end_date=payload.end_date,
            status=payload.status, progress=payload.progress,
            attachments=payload.attachments,
            repo_url="",  # Will be set by provision
            firestore_id=str(uuid.uuid4()),
        )
        for tm in payload.team_members:
            member = Identity.objects.filter(id=tm.member_id).first()
            if member:
                models.ProjectMember.objects.create(
                    project=p, member=member, role=tm.role,
                    department=tm.department,
                    joined_at=tm.joined_date or date.today(),
                )
        for mr in payload.mentors:
            mentor = Identity.objects.filter(id=mr.mentor_id).first()
            if mentor:
                models.ProjectMentor.objects.create(
                    project=p, mentor=mentor,
                    designation=mr.designation,
                    department=mr.department,
                    expertise=mr.expertise,
                )
    # Provision GitLab repo OUTSIDE the transaction so GitLab outage
    # cannot roll back the project creation.
    provision(p)
    return _serialize_project(p)


@router.patch("/projects/{project_id}", auth=BearerAuth())
def patch_project(request, project_id: str, payload: dict = Body(...)):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty", "mentor"):
        raise HttpError(403, "Insufficient permissions.")
    p = _get_accessible_project(identity, project_id)
    # repo_url is managed by GitLab integration, not editable via API
    editable_fields = ("title", "description", "status", "progress", "attachments")
    for field in editable_fields:
        if field in payload:
            setattr(p, field, payload[field])
    if "end_date" in payload:
        p.end_date = payload["end_date"]
    if "start_date" in payload:
        p.start_date = payload["start_date"]
    if "classroom_id" in payload:
        new_classroom_id = payload["classroom_id"] or None
        if new_classroom_id:
            classroom = _get_or_404(models.Classroom, new_classroom_id, "Classroom")
            if classroom.org_id != p.org_id:
                raise HttpError(422, "Classroom belongs to a different organization.")
        p.classroom_id = new_classroom_id
    start_val = p.start_date if isinstance(p.start_date, str) else str(p.start_date)
    end_val = p.end_date if isinstance(p.end_date, str) else str(p.end_date)
    if start_val and end_val and end_val < start_val:
        raise HttpError(422, "end_date must be on or after start_date.")
    p.save()
    return _serialize_project(p)


@router.delete("/projects/{project_id}", auth=BearerAuth())
def delete_project(request, project_id: str):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Access denied.")
    p = _get_accessible_project(identity, project_id)
    # Keep the repository (archived) but take everyone's access away.
    archive_repo(p)
    p.delete()
    return {"ok": True}


# ─── Project Members ─────────────────────────────────────────

@router.post("/projects/{project_id}/members", auth=BearerAuth())
def add_project_member(request, project_id: str, payload: ProjectMemberIn):
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    member = Identity.objects.filter(id=payload.member_id).first()
    if member is None:
        raise HttpError(404, "Member not found.")
    obj, created = models.ProjectMember.objects.get_or_create(
        project=p, member=member,
        defaults={
            "role": payload.role,
            "department": payload.department,
            "joined_at": payload.joined_date or date.today(),
            "repo_access": models.RepoAccessLevel.WRITE,
        },
    )
    if not created:
        raise HttpError(409, "Member already assigned.")
    return _serialize_project(p)


@router.delete("/projects/{project_id}/members/{member_id}", auth=BearerAuth())
def remove_project_member(request, project_id: str, member_id: str):
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    deleted, _ = models.ProjectMember.objects.filter(project=p, member_id=member_id).delete()
    if not deleted:
        raise HttpError(404, "Member not found in this project.")
    return _serialize_project(p)


# ─── Project Mentors ─────────────────────────────────────────

@router.post("/projects/{project_id}/mentors", auth=BearerAuth())
def add_project_mentor(request, project_id: str, payload: ProjectMentorIn):
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    mentor = Identity.objects.filter(id=payload.mentor_id).first()
    if mentor is None:
        raise HttpError(404, "Mentor not found.")
    obj, created = models.ProjectMentor.objects.get_or_create(
        project=p, mentor=mentor,
        defaults={
            "designation": payload.designation,
            "department": payload.department,
            "expertise": payload.expertise,
        },
    )
    if not created:
        raise HttpError(409, "Mentor already assigned.")
    return _serialize_project(p)


@router.delete("/projects/{project_id}/mentors/{mentor_id}", auth=BearerAuth())
def remove_project_mentor(request, project_id: str, mentor_id: str):
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    deleted, _ = models.ProjectMentor.objects.filter(project=p, mentor_id=mentor_id).delete()
    if not deleted:
        raise HttpError(404, "Mentor not found in this project.")
    return _serialize_project(p)


# ─── Project Repository ────────────────────────────────────────

class RepoCommitsOut(Schema):
    commits: list[dict]


class RepoTreeItemOut(Schema):
    id: str
    name: str
    type: str  # "tree" or "blob"
    path: str
    mode: str


class RepoTreeOut(Schema):
    items: list[RepoTreeItemOut]


class RepoFileOut(Schema):
    file_name: str
    file_path: str
    size: int
    encoding: str
    content: str
    content_sha256: str
    ref: str
    blob_id: str
    commit_id: str
    last_commit_id: str


class RepoBranchesOut(Schema):
    branches: list[dict]


class RepoAccessIn(Schema):
    access: str  # none | read | write


@router.get("/projects/{project_id}/repo/commits", auth=BearerAuth())
def get_repo_commits(request, project_id: str, ref: Optional[str] = None):
    """List commits for the project's GitLab repository."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    if not p.gitlab_project_id:
        return {"commits": []}
    try:
        from apps.core.gitlab_client import get_client
        client = get_client()
        commits = client.list_commits(p.gitlab_project_id, ref=ref)
        return {"commits": [
            {
                "sha": c.id,
                "short_sha": c.short_id,
                "title": c.title,
                "author_name": c.author_name,
                "author_email": c.author_email,
                "date": c.created_at,
                "web_url": c.web_url,
            }
            for c in commits
        ]}
    except Exception:
        logger.exception("Failed to list commits for project %s", project_id)
        raise HttpError(500, "Failed to fetch commits.")


@router.get("/projects/{project_id}/repo/tree", auth=BearerAuth(), response=RepoTreeOut)
def get_repo_tree(request, project_id: str, path: str = "", ref: Optional[str] = None, recursive: bool = False):
    """Get repository tree (files and directories)."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    if not p.gitlab_project_id:
        return {"items": []}
    try:
        from apps.core.gitlab_client import get_client
        client = get_client()
        if not ref:
            ref = client.get_default_branch(p.gitlab_project_id)
        items = client.get_repository_tree(p.gitlab_project_id, path=path, ref=ref, recursive=recursive)
        return {"items": [
            {
                "id": item.id,
                "name": item.name,
                "type": item.type,
                "path": item.path,
                "mode": item.mode,
            }
            for item in items
        ]}
    except Exception:
        logger.exception("Failed to get repository tree for project %s", project_id)
        raise HttpError(500, "Failed to fetch repository tree.")


@router.get("/projects/{project_id}/repo/file", auth=BearerAuth(), response=RepoFileOut)
def get_repo_file(request, project_id: str, path: str, ref: Optional[str] = None):
    """Get file contents from repository."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    if not p.gitlab_project_id:
        raise HttpError(404, "Repository not found.")
    try:
        from apps.core.gitlab_client import get_client
        client = get_client()
        if not ref:
            ref = client.get_default_branch(p.gitlab_project_id)
        file_data = client.get_file(p.gitlab_project_id, file_path=path, ref=ref)
        return {
            "file_name": file_data.file_name,
            "file_path": file_data.file_path,
            "size": file_data.size,
            "encoding": file_data.encoding,
            "content": file_data.content,
            "content_sha256": file_data.content_sha256,
            "ref": file_data.ref,
            "blob_id": file_data.blob_id,
            "commit_id": file_data.commit_id,
            "last_commit_id": file_data.last_commit_id,
        }
    except Exception:
        logger.exception("Failed to get file %s for project %s", path, project_id)
        raise HttpError(500, "Failed to fetch file.")


@router.get("/projects/{project_id}/repo/file/raw", auth=BearerAuth())
def get_repo_file_raw(request, project_id: str, path: str, ref: Optional[str] = None):
    """Get raw file contents (binary)."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    if not p.gitlab_project_id:
        raise HttpError(404, "Repository not found.")
    try:
        from apps.core.gitlab_client import get_client
        client = get_client()
        if not ref:
            ref = client.get_default_branch(p.gitlab_project_id)
        content = client.get_file_raw(p.gitlab_project_id, file_path=path, ref=ref)
        from django.http import HttpResponse
        return HttpResponse(content, content_type="application/octet-stream")
    except Exception:
        logger.exception("Failed to get raw file %s for project %s", path, project_id)
        raise HttpError(500, "Failed to fetch raw file.")


@router.get("/projects/{project_id}/repo/branches", auth=BearerAuth(), response=RepoBranchesOut)
def get_repo_branches(request, project_id: str):
    """List repository branches."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    if not p.gitlab_project_id:
        return {"branches": []}
    try:
        from apps.core.gitlab_client import get_client
        client = get_client()
        branches = client.list_branches(p.gitlab_project_id)
        return {"branches": branches}
    except Exception:
        logger.exception("Failed to list branches for project %s", project_id)
        raise HttpError(500, "Failed to fetch branches.")


@router.put("/projects/{project_id}/repo/access/{member_id}", auth=BearerAuth())
def set_repo_access(request, project_id: str, member_id: str, payload: RepoAccessIn):
    """Set repository access level for a project member (manager only)."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    if payload.access not in models.RepoAccessLevel.values:
        raise HttpError(400, "Invalid access value. Must be 'none', 'read', or 'write'.")
    pm = models.ProjectMember.objects.filter(project=p, member_id=member_id).first()
    if not pm:
        raise HttpError(404, "Member not found in this project.")
    pm.repo_access = payload.access
    pm.save(update_fields=["repo_access", "updated_at"])
    log_security_event(
        "repo_access_changed",
        identity=identity,
        metadata={
            "project_id": str(p.id),
            "member_id": member_id,
            "access": payload.access,
        },
    )
    return _serialize_project(p)


@router.post("/projects/{project_id}/repo/freeze", auth=BearerAuth())
def freeze_repo(request, project_id: str):
    """Toggle repository frozen state (manager only)."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    p.repo_frozen = not p.repo_frozen
    p.save(update_fields=["repo_frozen", "updated_at"])
    log_security_event(
        "repo_frozen_toggled",
        identity=identity,
        metadata={
            "project_id": str(p.id),
            "repo_frozen": p.repo_frozen,
        },
    )
    return _serialize_project(p)


@router.post("/projects/{project_id}/repo/retry", auth=BearerAuth())
@ratelimit(key="account", rate="3/h")
def retry_repo(request, project_id: str):
    """Retry repository provisioning (manager only, only if failed)."""
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    _require_project_manager(request, p)
    if p.repo_status != models.RepoStatus.FAILED:
        raise HttpError(400, "Can only retry when repo_status is 'failed'.")
    log_security_event(
        "repo_retry",
        identity=identity,
        metadata={"project_id": str(p.id)},
    )
    provision(p)
    return _serialize_project(p)


# ─── GitLab Account Management ──────────────────────────────────

class GitLabStatusOut(Schema):
    linked: bool
    username: str = ""
    public_url: str = ""


@router.get("/auth/gitlab/status", auth=BearerAuth(), response=GitLabStatusOut)
@ratelimit(key="account", rate="30/m")
def gitlab_status(request):
    """Get the current user's GitLab account link status."""
    identity = _require_identity(request)
    public_url = settings.GITLAB_PUBLIC_URL or settings.GITLAB_URL or "http://localhost:8929"
    return {
        "linked": bool(identity.gitlab_user_id),
        "username": identity.gitlab_username or "",
        "public_url": public_url.rstrip("/"),
    }


@router.post("/auth/gitlab/token", auth=BearerAuth())
@ratelimit(key="account", rate="5/h")
def gitlab_create_token(request):
    """Create a Git push token for the authenticated user. Returns token ONCE."""
    from apps.auth.audit import log_security_event
    from apps.core.gitlab_users import linked_account_problem, create_gitlab_push_token

    identity = _require_identity(request)

    if not identity.gitlab_user_id:
        raise HttpError(400, "No GitLab account linked. Contact your administrator.")
    problem = linked_account_problem(identity)
    if problem:
        raise HttpError(*problem)

    token = create_gitlab_push_token(identity)
    if not token:
        raise HttpError(500, "Failed to create GitLab token. Check server logs.")

    log_security_event(
        "gitlab_token_created",
        identity=identity,
        metadata={"gitlab_user_id": identity.gitlab_user_id},
    )

    return {"token": token, "warning": "This token will not be shown again. Save it now."}


@router.post("/auth/gitlab/password", auth=BearerAuth())
@ratelimit(key="account", rate="5/h")
def gitlab_set_password(request):
    """Set a new random GitLab web password for the authenticated user. Returns password ONCE."""
    from apps.auth.audit import log_security_event
    from apps.core.gitlab_users import linked_account_problem, set_gitlab_web_password

    identity = _require_identity(request)

    if not identity.gitlab_user_id:
        raise HttpError(400, "No GitLab account linked. Contact your administrator.")
    problem = linked_account_problem(identity)
    if problem:
        raise HttpError(*problem)

    password = set_gitlab_web_password(identity)
    if not password:
        raise HttpError(500, "Failed to set GitLab password. Check server logs.")

    log_security_event(
        "gitlab_password_reset",
        identity=identity,
        metadata={"gitlab_user_id": identity.gitlab_user_id},
    )

    return {"password": password, "warning": "This password will not be shown again. Save it now."}


@router.get("/gitlab/open")
def gitlab_open(request, repo: str):
    """
    Launch GitLab for a project with SSO.
    
    - Validates repo against known projects (no open redirect)
    - If logged out: redirects to PMLS login with return target, then resumes
    - If logged in: checks project access, ensures GitLab account, redirects to GitLab OIDC sign-in
    - Allowlists GitLab host, 400 on anything else
    """
    from django.conf import settings
    from urllib.parse import urlencode
    
    # Handle dashboard special case
    is_dashboard = repo == "dashboard"
    
    # Validate repo parameter - must be a valid project ID (unless dashboard)
    project = None
    if not is_dashboard:
        # Validate UUID format first
        import uuid as uuid_lib
        try:
            uuid_lib.UUID(repo)
        except ValueError:
            raise HttpError(400, "Invalid or unknown project.")
        
        project = models.Project.objects.filter(id=repo).first()
        if not project:
            raise HttpError(400, "Invalid or unknown project.")
        
        if not project.gitlab_project_id:
            raise HttpError(400, "Project not yet provisioned in GitLab.")
    
    # Build GitLab project URL
    gitlab_public_url = (settings.GITLAB_PUBLIC_URL or settings.GITLAB_URL or "http://localhost:8929").rstrip("/")
    if is_dashboard:
        gitlab_project_url = gitlab_public_url
    else:
        project_path = project.gitlab_project_id
        gitlab_project_url = f"{gitlab_public_url}/{project_path}"
    
    # Check if user is authenticated
    identity = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        from apps.auth.tokens import decode_access_token
        from apps.auth.models import Session
        from django.utils import timezone
        
        token = auth_header[7:]
        try:
            payload = decode_access_token(token)
            session_id = payload.get("sid")
            if session_id:
                session = Session.objects.filter(
                    id=session_id,
                    revoked_at__isnull=True,
                    expires_at__gt=timezone.now()
                ).select_related("identity").first()
                if session:
                    identity = session.identity
        except Exception:
            pass
    
    # If not authenticated, redirect to PMLS login with return target
    if not identity:
        login_url = f"{settings.FRONTEND_URL}/login"
        return_target = f"/gitlab/open?repo={repo}"
        # Frontend login page expects returnTo as a query parameter
        redirect_url = f"{login_url}?returnTo={return_target}"
        from django.http import HttpResponseRedirect
        return HttpResponseRedirect(redirect_url)
    
    # Check project access - user must be a member of the project (skip for dashboard)
    if not is_dashboard:
        is_member = False
        if project.owner_id == identity.id:
            is_member = True
        elif project.memberships.filter(member_id=identity.id).exists():
            is_member = True
        elif project.mentor_assignments.filter(mentor_id=identity.id).exists():
            is_member = True
        elif project.classroom_id and project.classroom and project.classroom.faculty_id == identity.id:
            is_member = True
        
        if not is_member:
            raise HttpError(403, "You do not have access to this project.")
    
    # Ensure GitLab user exists (lazy provision)
    gitlab_user = ensure_gitlab_user(identity)
    
    if not gitlab_user:
        # GitLab unavailable or user not provisioned yet
        from django.http import HttpResponse
        return HttpResponse(
            "Setting up your GitLab account... Please wait a moment and try again.",
            status=202,
        )
    
    # Redirect to GitLab OIDC sign-in with the project URL as return target
    oidc_signin_url = f"{gitlab_public_url}/users/auth/openid_connect"
    params = {"return_to": gitlab_project_url}
    redirect_url = f"{oidc_signin_url}?{urlencode(params)}"
    
    from django.http import HttpResponseRedirect
    return HttpResponseRedirect(redirect_url)


# ─── Project Evaluation ──────────────────────────────────────

def _get_evaluation_project(
    request, project_id: str, *, scoped: bool = True
) -> tuple[Identity, models.Project]:
    """Resolve the project for an evaluation request.

    ``scoped=True`` applies the project RBAC scope used elsewhere for project
    reads, so callers can only read or write evaluations of projects they can see.
    """
    identity = _require_identity(request)
    p = models.Project.objects.filter(id=project_id).first()
    if p is None:
        raise HttpError(404, "Project not found.")
    if scoped and not _filter_projects(models.Project.objects.all(), identity).filter(id=p.id).exists():
        raise HttpError(403, "Access denied.")
    return identity, p


@router.get(
    "/projects/{project_id}/evaluation",
    response=Optional[ProjectEvaluationOut],
    auth=BearerAuth(),
)
def get_project_evaluation(request, project_id: str):
    """Read-only for every logged-in user who can see the project.

    Returns ``null`` (HTTP 200) when no evaluation has been created yet, so the
    client can distinguish "not evaluated" from "fetch failed".
    """
    _, p = _get_evaluation_project(request, project_id, scoped=True)
    evaluation = models.ProjectEvaluation.objects.filter(project=p).first()
    if evaluation is None:
        return None
    return _serialize_project_evaluation(evaluation)


@router.put(
    "/projects/{project_id}/evaluation",
    response=ProjectEvaluationOut,
    auth=BearerAuth(),
)
def put_project_evaluation(request, project_id: str, payload: dict = Body(...)):
    """Create or replace a project's evaluation. Faculty only — 403 otherwise.

    Validates every supplied score against its section maximum and every remark
    against the length limit, then stamps evaluated_by / updated_at.
    """
    identity = _require_faculty(request)
    _, p = _get_evaluation_project(request, project_id, scoped=True)

    cleaned = _validate_evaluation_payload(payload)

    # get_or_create (not update_or_create) so the legacy firestore_id stays
    # stable across edits. Omitted sections keep their stored values.
    evaluation, _ = models.ProjectEvaluation.objects.get_or_create(
        project=p, defaults={"firestore_id": str(uuid.uuid4())}
    )
    for field, value in cleaned.items():
        setattr(evaluation, field, value)
    evaluation.evaluated_by = identity  # updated_at is auto_now
    evaluation.save()
    return _serialize_project_evaluation(evaluation)


# ─── Organization Verify ─────────────────────────────────────

@router.put("/organizations/{org_slug}/verify", auth=BearerAuth())
def set_organization_verify(request, org_slug: str, payload: OrganizationVerifyIn = Body(...)):
    identity = _require_identity(request)
    if identity.role != "admin":
        raise HttpError(403, "Only admin can verify organizations.")
    o = models.Organization.objects.filter(slug=org_slug).first()
    if o is None:
        raise HttpError(404, "Organization not found.")
    o.is_verified = payload.verified
    # Revoking is a reversible deactivation: the org stays visible in the UI
    # under the "Revoked" section so admins can reinstate or hard-delete it.
    o.is_revoked = not payload.verified
    o.save(update_fields=["is_verified", "is_revoked", "updated_at"])
    # Keep the linked org account's active status in sync so UIs driven by
    # /auth/users (Organizations page, Add Users org dropdown) reflect an
    # approve/revoke immediately after the next fetch.
    # Each account is saved on its own so its GitLab account is blocked or
    # unblocked and the org's repositories drop or regain it.
    for org_admin in Identity.objects.filter(org_id=o.slug, role="organization").exclude(is_active=payload.verified):
        org_admin.is_active = payload.verified
        org_admin.save(update_fields=["is_active", "updated_at"])
        if payload.verified:
            if org_admin.gitlab_user_id:
                ensure_gitlab_user(org_admin)
        else:
            block_gitlab_user(org_admin)
        schedule_identity_resync(org_admin, org_admin.role, org_admin.org_id)
    return {
        "id": str(o.id), "name": o.name, "slug": o.slug,
        "is_verified": o.is_verified, "is_revoked": o.is_revoked,
    }


@router.delete("/organizations/{org_id}", auth=BearerAuth())
def delete_organization(request, org_id: str):
    """Permanently remove an organization row and all of its data.

    Distinct from Revoke (which is a reversible deactivation): this is the
    irreversible action that frees up the org's slug and its users' emails for
    reuse. Deleting the org row cascades org-scoped content (classrooms,
    projects, milestones, tasks, meetings, templates, ...); identities that
    belong to the org are removed as well.

    Accepts either the org's UUID or its slug (the Organizations UI passes the
    slug, which is what the "Org ID" column shows).
    """
    identity = _require_identity(request)
    if identity.role != "admin":
        raise HttpError(403, "Only admin can delete organizations.")
    try:
        uuid.UUID(str(org_id))
        o = models.Organization.objects.filter(id=org_id).first()
    except (ValueError, ValidationError):
        o = models.Organization.objects.filter(slug=org_id).first()
    if o is None:
        raise HttpError(404, "Organization not found.")
    # Block every member's GitLab account first: once the identities are gone,
    # nothing would ever block them, so refuse while GitLab cannot be reached.
    for member in Identity.objects.filter(org_id=o.slug).exclude(gitlab_user_id=None):
        if not block_gitlab_user(member):
            raise HttpError(503, "GitLab unavailable, try again.")
    for project in models.Project.objects.filter(org=o).exclude(gitlab_project_id=None):
        archive_repo(project)
    try:
        with transaction.atomic():
            o.delete()
            # Remove org members after the org cascade so PROTECT references
            # from org-scoped content (e.g. Project.owner) are already cleared.
            Identity.objects.filter(org_id=o.slug).delete()
    except ProtectedError:
        raise HttpError(
            409,
            "This organization has data outside its own scope that prevents permanent deletion.",
        )
    return {"ok": True}


@router.post("/organizations", auth=BearerAuth())
def create_organization(request, payload: OrganizationCreateIn):
    identity = _require_identity(request)
    if identity.role != "admin":
        raise HttpError(403, "Only admin can create organizations.")

    if not payload.name or not payload.name.strip():
        raise HttpError(422, "Organization name is required.")
    if not payload.slug or not payload.slug.strip():
        raise HttpError(422, "Organization slug is required.")
    if not payload.email or not payload.email.strip():
        raise HttpError(422, "Organization email is required.")

    try:
        validate_email(payload.email)
    except ValidationError:
        raise HttpError(422, "Invalid email format.")
    if is_reserved_email(payload.email):
        raise HttpError(422, "This email domain cannot be used.")

    if models.Organization.objects.filter(slug__iexact=payload.slug).exists():
        raise HttpError(409, "An organization with this slug already exists.")
    if Identity.objects.filter(email__iexact=payload.email).exists():
        raise HttpError(409, "An account with this email already exists.")

    # The raw token goes only into the emailed link; the DB stores its sha256,
    # matching how /auth/set-password and /auth/invite/verify look it up.
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires_at = timezone.now() + timedelta(hours=settings.INVITE_TOKEN_EXPIRY_HOURS)

    try:
        with transaction.atomic():
            org = models.Organization.objects.create(
                name=payload.name.strip(),
                slug=payload.slug.strip().lower(),
                is_verified=payload.is_verified,
                firestore_id=str(uuid.uuid4()),
            )
            auth_identity = Identity.objects.create(
                email=payload.email.strip().lower(),
                name=payload.name.strip(),
                role="organization",
                org_id=payload.slug.strip().lower(),
                is_active=False,
                invite_token=token_hash,
                invite_token_expires_at=expires_at,
            )
    except (ValidationError, IntegrityError) as e:
        raise HttpError(422, str(e))

    # Sync GitLab user (non-blocking) - will create user but they remain blocked until activated
    ensure_gitlab_user(auth_identity)

    invite_link = f"{settings.FRONTEND_URL}/set-password?token={token}"
    email_sent = send_invite_email(
        to_email=auth_identity.email,
        user_name=payload.name.strip(),
        invite_link=invite_link,
    )

    return {
        "id": str(org.id),
        "name": org.name,
        "slug": org.slug,
        "email": auth_identity.email,
        "is_verified": org.is_verified,
        "emailSent": email_sent,
        "created_at": org.created_at.isoformat(),
        "updated_at": org.updated_at.isoformat(),
    }


# ─── Milestones ──────────────────────────────────────────────

@router.get("/milestones/by-project/{project_id}", auth=BearerAuth())
def list_milestones(request, project_id: str):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, project_id)
    qs = models.Milestone.objects.filter(project=project)
    return [
        {
            "id": str(m.id), "project_id": str(m.project_id),
            "title": m.title, "description": m.description,
            "deadline": str(m.deadline), "status": m.status,
            "completion_percentage": m.completion_percentage,
            "created_by": str(m.created_by_id),
            "created_at": m.created_at.isoformat(),
            "updated_at": m.updated_at.isoformat(),
        }
        for m in qs
    ]


@router.post("/milestones", auth=BearerAuth())
def create_milestone(request, payload: MilestoneIn):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty", "mentor"):
        raise HttpError(403, "Insufficient permissions.")
    project = _get_accessible_project(identity, payload.project_id)
    m = models.Milestone.objects.create(
        project=project, title=payload.title,
        description=payload.description, deadline=payload.deadline,
        status=payload.status,
        completion_percentage=payload.completion_percentage,
        created_by=identity, firestore_id=str(uuid.uuid4()),
    )
    return {
        "id": str(m.id), "project_id": str(m.project_id),
        "title": m.title, "description": m.description,
        "deadline": str(m.deadline), "status": m.status,
        "completion_percentage": m.completion_percentage,
        "created_by": str(m.created_by_id),
        "created_at": m.created_at.isoformat(),
        "updated_at": m.updated_at.isoformat(),
    }


@router.put("/milestones/{milestone_id}", auth=BearerAuth())
def update_milestone(request, milestone_id: str, payload: dict = Body(...)):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty", "mentor"):
        raise HttpError(403, "Insufficient permissions.")
    m = _get_or_404(models.Milestone, milestone_id, "Milestone")
    _ensure_project_access(identity, m.project)
    for field in ("title", "description", "deadline", "status"):
        if field in payload:
            setattr(m, field, payload[field])
    m.save()
    return {
        "id": str(m.id), "project_id": str(m.project_id),
        "title": m.title, "description": m.description,
        "deadline": str(m.deadline), "status": m.status,
        "completion_percentage": m.completion_percentage,
        "created_by": str(m.created_by_id),
        "created_at": m.created_at.isoformat(),
        "updated_at": m.updated_at.isoformat(),
    }


@router.delete("/milestones/{milestone_id}", auth=BearerAuth())
def delete_milestone(request, milestone_id: str):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Access denied.")
    m = _get_or_404(models.Milestone, milestone_id, "Milestone")
    _ensure_project_access(identity, m.project)
    m.delete()
    return {"ok": True}


# ─── Milestone Summaries ─────────────────────────────────────

SUMMARY_ALLOWED_EXTENSIONS = {".pdf", ".doc", ".docx", ".txt"}
SUMMARY_MAX_SIZE = settings.MAX_SUMMARY_UPLOAD_SIZE


def _get_milestone_for_summary(milestone_id: str, identity: Identity, for_upload: bool = False):
    """Load a milestone and verify project access for its summaries.

    Anyone with project access (admin, organization, faculty, the project's
    members or mentors) may view/download summaries. Uploading is restricted to
    the project's students and mentors.
    """
    m = models.Milestone.objects.select_related("project").filter(id=milestone_id).first()
    if m is None:
        raise HttpError(404, "Milestone not found.")
    project = m.project
    role = identity.role
    if role == "admin":
        has_project_access = True
    elif role == "organization":
        org = _resolve_org(identity)
        has_project_access = org is not None and project.org_id == org.id
    elif role == "faculty":
        classroom_ids = models.Classroom.objects.filter(
            faculty=identity
        ).values_list("id", flat=True)
        is_mentor = models.ProjectMentor.objects.filter(
            project=project, mentor=identity
        ).exists()
        has_project_access = (
            project.classroom_id in classroom_ids
            or project.owner_id == identity.id
            or is_mentor
        )
    else:
        has_project_access = (
            models.ProjectMentor.objects.filter(project=project, mentor=identity).exists()
            or models.ProjectMember.objects.filter(project=project, member=identity).exists()
        )
    if not has_project_access:
        raise HttpError(403, "You must be a member or mentor of this project to access milestone summaries.")
    if for_upload and role not in ("student", "mentor"):
        raise HttpError(403, "Only students and mentors can submit milestone summaries.")
    return m


def _content_disposition(filename: str, disposition: str) -> str:
    """Build a safe Content-Disposition header (ASCII filename + RFC 5987 fallback)."""
    safe = "".join(c for c in filename if c.isalnum() or c in " ._-()[]")
    if not safe.strip():
        safe = "download"
    return f'{disposition}; filename="{safe}"; filename*=UTF-8\'\'{quote(filename)}'


@router.post("/milestones/{milestone_id}/summary", auth=BearerAuth())
def upload_milestone_summary(request, milestone_id: str, file: UploadedFile = File(...)):
    identity = _require_identity(request)
    try:
        milestone = _get_milestone_for_summary(milestone_id, identity, for_upload=True)
        if file is None or file.size is None or file.size == 0:
            raise HttpError(400, "No file uploaded.")
        original_name = file.name or ""
        ext = os.path.splitext(original_name)[1].lower()
        if ext not in SUMMARY_ALLOWED_EXTENSIONS:
            raise HttpError(
                400,
                f"Unsupported file type '{ext or '(none)'}'. Allowed: {', '.join(sorted(SUMMARY_ALLOWED_EXTENSIONS))}",
            )
        if file.size > SUMMARY_MAX_SIZE:
            raise HttpError(400, "File is too large. Maximum allowed size is 10MB.")
        stored_name = f"{uuid.uuid4().hex}{ext}"
        summary = models.MilestoneSummary(
            milestone=milestone,
            uploader=identity,
            original_filename=original_name,
            content_type=file.content_type or "",
            size=file.size,
        )
        summary.file.save(stored_name, file, save=False)
        summary.save()
        return _serialize_milestone_summary(summary)
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to upload summary for milestone %s", milestone_id)
        raise HttpError(500, "Failed to upload milestone summary.")


@router.get("/milestones/{milestone_id}/summary", auth=BearerAuth())
def list_milestone_summaries(request, milestone_id: str):
    identity = _require_identity(request)
    try:
        milestone = _get_milestone_for_summary(milestone_id, identity)
        qs = models.MilestoneSummary.objects.select_related("uploader").filter(
            milestone=milestone
        )
        return [_serialize_milestone_summary(s) for s in qs]
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to list summaries for milestone %s", milestone_id)
        raise HttpError(500, "Failed to load milestone summaries.")


@router.get("/milestones/{milestone_id}/summary/{summary_id}/download", auth=BearerAuth())
def download_milestone_summary(
    request, milestone_id: str, summary_id: str, disposition: str = "attachment"
):
    identity = _require_identity(request)
    try:
        milestone = _get_milestone_for_summary(milestone_id, identity)
        summary = models.MilestoneSummary.objects.filter(
            id=summary_id, milestone=milestone
        ).first()
        if summary is None:
            raise HttpError(404, "Summary not found.")
        path = Path(settings.MEDIA_ROOT) / summary.file.name
        if not path.exists() or not path.is_file():
            raise HttpError(404, "Summary file is missing from storage.")
        mode = disposition if disposition == "inline" else "attachment"
        response = FileResponse(
            path.open("rb"),
            content_type=summary.content_type or "application/octet-stream",
        )
        response["Content-Disposition"] = _content_disposition(
            summary.original_filename or "download", mode
        )
        return response
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to download summary %s", summary_id)
        raise HttpError(500, "Failed to download milestone summary.")


# ─── Tasks ───────────────────────────────────────────────────

@router.get("/tasks/by-project/{project_id}", auth=BearerAuth())
def list_tasks(request, project_id: str):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, project_id)
    qs = models.Task.objects.select_related("assignee", "milestone").filter(
        project=project
    )
    return [_serialize_task(t) for t in qs]


@router.get("/tasks/by-milestone/{milestone_id}", auth=BearerAuth())
def list_tasks_by_milestone(request, milestone_id: str):
    identity = _require_identity(request)
    milestone = _get_or_404(models.Milestone, milestone_id, "Milestone")
    _ensure_project_access(identity, milestone.project)
    qs = models.Task.objects.select_related("assignee", "milestone").filter(
        milestone=milestone
    )
    return [_serialize_task(t) for t in qs]


@router.get("/tasks/{task_id}/milestone-history", auth=BearerAuth())
def task_milestone_history(request, task_id: str):
    identity = _require_identity(request)
    t = models.Task.objects.filter(id=task_id).first()
    if t is None:
        raise HttpError(404, "Task not found.")
    # RBAC: same scope rules as update_task — only members who can see the
    # project can read its audit trail.
    qs = _filter_projects(models.Project.objects.all(), identity)
    if not qs.filter(id=t.project_id).exists():
        raise HttpError(403, "Access denied.")
    history = (
        models.TaskMilestoneHistory.objects.select_related(
            "from_milestone", "to_milestone", "changed_by"
        )
        .filter(task_id=task_id)
        .order_by("-changed_at")
    )
    return [_serialize_task_milestone_history(h) for h in history]


@router.post("/tasks", auth=BearerAuth())
def create_task(request, payload: TaskIn):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty", "mentor", "student"):
        raise HttpError(403, "Insufficient permissions.")
    if identity.role == "student" and payload.milestone_id:
        raise HttpError(403, "Students cannot set task milestones.")

    project = _get_accessible_project(identity, payload.project_id)
    milestone = None
    if payload.milestone_id:
        milestone = models.Milestone.objects.filter(id=payload.milestone_id, project=project).first()
        if milestone is None:
            raise HttpError(400, "Milestone not found in this project.")
    assignee = None
    if payload.assignee_id:
        assignee = Identity.objects.filter(
            Q(id=payload.assignee_id) | Q(email=payload.assignee_id) | Q(name=payload.assignee_id)
        ).first()

    with transaction.atomic():
        t = models.Task.objects.create(
            project=project, milestone=milestone, assignee=assignee,
            title=payload.title, description=payload.description,
            priority=payload.priority, deadline=payload.deadline,
            status=payload.status, firestore_id=str(uuid.uuid4()),
        )
        for dep_id in payload.dependencies:
            dep = models.Task.objects.filter(id=dep_id, project=project).first()
            if dep:
                models.TaskDependency.objects.create(from_task=dep, to_task=t)
        if milestone is not None:
            models.TaskMilestoneHistory.objects.create(
                task=t,
                from_milestone=None,
                from_milestone_title="",
                to_milestone=milestone,
                to_milestone_title=milestone.title,
                changed_by=identity,
            )
    return _serialize_task(t)


@router.patch("/tasks/{task_id}", auth=BearerAuth())
@router.put("/tasks/{task_id}", auth=BearerAuth())
def update_task(request, task_id: str, payload: dict = Body(...)):
    identity = _require_identity(request)
    try:
        t = models.Task.objects.filter(id=task_id).first()
        if t is None:
            raise HttpError(404, "Task not found.")

        # Check permissions on project
        qs = _filter_projects(models.Project.objects.all(), identity)
        if not qs.filter(id=t.project_id).exists():
            raise HttpError(403, "Access denied.")

        # Milestone assignment policy: reject if student tries to set or change milestone_id
        if "milestone_id" in payload:
            ms_id = payload["milestone_id"] or None
            old_ms_id = str(t.milestone_id) if t.milestone_id else None
            if ms_id != old_ms_id and identity.role == "student":
                raise HttpError(403, "Students cannot set or change task milestones.")

        # Task status change policy: allow if identity.id == task.assignee_id OR role in elevated roles
        if "status" in payload:
            new_status = payload["status"]
            if new_status != t.status:
                is_elevated = identity.role in ("admin", "organization", "faculty", "mentor")
                is_assignee = t.assignee_id is not None and str(identity.id) == str(t.assignee_id)
                if not (is_elevated or is_assignee):
                    raise HttpError(403, "You do not have permission to change the status of this task.")

        old_milestone = t.milestone

        for field in ("title", "description", "priority", "deadline", "status"):
            if field in payload:
                setattr(t, field, payload[field])

        if "assignee_id" in payload or "assignee" in payload:
            assignee_val = payload.get("assignee_id") if "assignee_id" in payload else payload.get("assignee")
            if not assignee_val:
                t.assignee = None
            else:
                assignee_obj = Identity.objects.filter(
                    Q(id=assignee_val) | Q(email=assignee_val) | Q(name=assignee_val)
                ).first()
                t.assignee = assignee_obj

        if "milestone_id" in payload:
            ms_id = payload["milestone_id"] or None
            if ms_id:
                ms = models.Milestone.objects.filter(id=ms_id, project_id=t.project_id).first()
                if not ms:
                    raise HttpError(400, "Milestone not found in this project.")
                t.milestone = ms
            else:
                t.milestone = None

        t.save()

        # Audit the milestone change (including the from-None -> assigned case)
        if old_milestone != t.milestone:
            models.TaskMilestoneHistory.objects.create(
                task=t,
                from_milestone=old_milestone,
                from_milestone_title=old_milestone.title if old_milestone else "",
                to_milestone=t.milestone,
                to_milestone_title=t.milestone.title if t.milestone else "",
                changed_by=identity,
            )

        # Recalculate old milestone progress if task moved to another milestone or unassigned
        if old_milestone and old_milestone != t.milestone:
            _recalculate_milestone(old_milestone)

        return _serialize_task(t)
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to update task %s", task_id)
        raise HttpError(500, "Failed to update task.")



@router.delete("/tasks/{task_id}", auth=BearerAuth())
def delete_task(request, task_id: str):
    identity = _require_identity(request)
    t = _get_or_404(models.Task, task_id, "Task")
    _ensure_project_access(identity, t.project)
    if identity.role == "student" and t.assignee_id != identity.id:
        raise HttpError(403, "Students can only delete tasks assigned to them.")
    t.delete()
    return {"ok": True}


# ─── Comments ────────────────────────────────────────────────

@router.get("/comments/by-project/{project_id}", auth=BearerAuth())
def list_comments(request, project_id: str):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, project_id)
    qs = models.Comment.objects.select_related("author").filter(project=project)
    return [_serialize_comment(c) for c in qs]


@router.post("/comments", auth=BearerAuth())
def create_comment(request, payload: CommentIn):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, payload.project_id)
    if payload.task_id and not models.Task.objects.filter(id=payload.task_id, project=project).exists():
        raise HttpError(400, "Task not found in this project.")
    if payload.milestone_id and not models.Milestone.objects.filter(id=payload.milestone_id, project=project).exists():
        raise HttpError(400, "Milestone not found in this project.")
    c = models.Comment.objects.create(
        project=project, author=identity,
        task_id=payload.task_id or None,
        milestone_id=payload.milestone_id or None,
        message=payload.message,
        attachment=payload.attachment,
        firestore_id=str(uuid.uuid4()),
    )
    return _serialize_comment(c)


@router.delete("/comments/{comment_id}", auth=BearerAuth())
def delete_comment(request, comment_id: str):
    identity = _require_identity(request)
    c = _get_or_404(models.Comment, comment_id, "Comment")
    _ensure_project_access(identity, c.project)
    if identity.role not in ("admin", "organization") and c.author_id != identity.id:
        raise HttpError(403, "Access denied.")
    c.delete()
    return {"ok": True}


# ─── MentorFeedback ─────────────────────────────────────────

@router.get("/feedback/by-project/{project_id}", auth=BearerAuth())
def list_feedback(request, project_id: str):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, project_id)
    qs = models.MentorFeedback.objects.select_related("mentor").filter(project=project)
    return [_serialize_feedback(f) for f in qs]


@router.post("/feedback", auth=BearerAuth())
def create_feedback(request, payload: MentorFeedbackIn):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "mentor", "faculty"):
        raise HttpError(403, "Insufficient permissions.")
    project = _get_accessible_project(identity, payload.project_id)
    f = models.MentorFeedback.objects.create(
        mentor=identity, project=project,
        feedback_text=payload.feedback_text,
        rating=payload.rating, risk_flag=payload.risk_flag,
        firestore_id=str(uuid.uuid4()),
    )
    return _serialize_feedback(f)


@router.delete("/feedback/{feedback_id}", auth=BearerAuth())
def delete_feedback(request, feedback_id: str):
    identity = _require_identity(request)
    f = _get_or_404(models.MentorFeedback, feedback_id, "Feedback")
    _ensure_project_access(identity, f.project)
    if identity.role not in ("admin", "organization") and f.mentor_id != identity.id:
        raise HttpError(403, "Access denied.")
    f.delete()
    return {"ok": True}


# ─── WeeklyLogs ──────────────────────────────────────────────

@router.get("/logs/by-project/{project_id}", auth=BearerAuth())
def list_logs(request, project_id: str):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, project_id)
    qs = models.WeeklyLog.objects.select_related("author").filter(project=project)
    return [_serialize_log(l) for l in qs]


@router.post("/logs", auth=BearerAuth())
def create_log(request, payload: WeeklyLogIn):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, payload.project_id)
    l = models.WeeklyLog.objects.create(
        project=project, author=identity,
        week_number=payload.week_number,
        date=payload.date, content=payload.content,
        status=payload.status, feedback=payload.feedback,
        firestore_id=str(uuid.uuid4()),
    )
    return _serialize_log(l)


@router.put("/logs/{log_id}", auth=BearerAuth())
def update_log(request, log_id: str, payload: dict = Body(...)):
    identity = _require_identity(request)
    l = _get_or_404(models.WeeklyLog, log_id, "Log")
    _ensure_project_access(identity, l.project)
    if identity.role in ("mentor", "faculty") or l.author_id == identity.id:
        for field in ("content", "status", "feedback"):
            if field in payload:
                setattr(l, field, payload[field])
        l.save()
        return _serialize_log(l)
    raise HttpError(403, "Access denied.")


@router.delete("/logs/{log_id}", auth=BearerAuth())
def delete_log(request, log_id: str):
    identity = _require_identity(request)
    l = _get_or_404(models.WeeklyLog, log_id, "Log")
    _ensure_project_access(identity, l.project)
    if identity.role not in ("admin", "organization") and l.author_id != identity.id:
        raise HttpError(403, "Access denied.")
    l.delete()
    return {"ok": True}


# ─── Meetings ────────────────────────────────────────────────

def _parse_meeting_date(value: str) -> datetime:
    """Parse a browser datetime-local / ISO 8601 string into a tz-aware datetime.

    Django leaves whatever string you assign on the in-memory model instance as-is
    (only the DB column gets a real timestamp), so we must convert here or the
    serializer crashes with "'str' object has no attribute 'isoformat'".
    """
    if not value:
        raise HttpError(400, "date is required.")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise HttpError(
            400,
            f"Invalid meeting date: {value!r}. Expected an ISO 8601 datetime like "
            f"'2026-08-06T10:17'.",
        )
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _resolve_attendee(value: str) -> Identity:
    """Resolve an attendee entry to an Identity.

    Accepts either the identity UUID or a display name / email so the endpoint
    tolerates older frontend builds that send ``user.name`` instead of the id.
    """
    if not value or not value.strip():
        raise HttpError(400, "attendees contains an empty identity.")
    try:
        ident = Identity.objects.filter(id=value).first()
        if ident is not None:
            return ident
    except ValidationError:
        pass
    ident = Identity.objects.filter(Q(name=value) | Q(email__iexact=value)).first()
    if ident is None:
        raise HttpError(400, f"attendee not found: {value!r}")
    return ident


@router.get("/meetings/by-project/{project_id}", auth=BearerAuth())
def list_meetings(request, project_id: str):
    identity = _require_identity(request)
    _require_permission(identity, Permission.MEETINGS_VIEW)
    project = _get_accessible_project(identity, project_id)
    qs = models.Meeting.objects.filter(project=project)
    return [_serialize_meeting(m) for m in qs]


@router.get("/meetings/by-classroom/{classroom_id}", auth=BearerAuth())
def list_meetings_by_classroom(request, classroom_id: str):
    identity = _require_identity(request)
    _require_permission(identity, Permission.MEETINGS_VIEW)
    classroom = _get_or_404(models.Classroom, classroom_id, "Classroom")
    if not _filter_classrooms(models.Classroom.objects.filter(id=classroom.id), identity).exists():
        raise HttpError(404, "Classroom not found.")
    visible_projects = _filter_projects(
        models.Project.objects.filter(classroom_id=classroom_id), identity
    )
    qs = models.Meeting.objects.filter(project__in=visible_projects).select_related("project").order_by("-date")
    return [_serialize_meeting(m) for m in qs]


@router.get("/meetings/by-org/{org_slug}", auth=BearerAuth())
def list_meetings_by_org(request, org_slug: str):
    identity = _require_identity(request)
    _require_permission(identity, Permission.MEETINGS_VIEW)
    org = models.Organization.objects.filter(slug=org_slug).first()
    if not org:
        raise HttpError(404, "Organization not found.")
    if identity.role != "admin":
        own_org = _resolve_org(identity)
        if own_org is None or own_org.id != org.id:
            raise HttpError(404, "Organization not found.")
    visible_projects = _filter_projects(models.Project.objects.filter(org=org), identity)
    qs = models.Meeting.objects.filter(project__in=visible_projects).select_related("project").order_by("-date")
    return [_serialize_meeting(m) for m in qs]


@router.post("/meetings", auth=BearerAuth())
def create_meeting(request, payload: MeetingIn):
    identity = _require_identity(request)
    _require_permission(identity, Permission.MEETINGS_CREATE)
    project = _get_accessible_project(identity, payload.project_id)
    attendee_identities = []
    seen_ids = set()
    for attendee_id in dict.fromkeys(payload.attendees):
        ident = _resolve_attendee(attendee_id)
        if ident.id not in seen_ids:
            seen_ids.add(ident.id)
            attendee_identities.append(ident)
    with transaction.atomic():
        m = models.Meeting.objects.create(
            project=project, title=payload.title,
            date=_parse_meeting_date(payload.date), link=payload.link,
            status=payload.status, minutes=payload.minutes,
            next_steps=payload.next_steps,
            firestore_id=str(uuid.uuid4()),
        )
        for ident in attendee_identities:
            models.MeetingAttendee.objects.create(meeting=m, identity=ident)
    return _serialize_meeting(m)


@router.put("/meetings/{meeting_id}", auth=BearerAuth())
def update_meeting(request, meeting_id: str, payload: dict = Body(...)):
    identity = _require_identity(request)
    m = _get_or_404(models.Meeting, meeting_id, "Meeting")
    _require_meeting_permission(identity, Permission.MEETINGS_EDIT, m)
    if identity.role == "student":
        restricted = set(payload) & {"title", "date", "link", "status", "minutes", "next_steps"}
        if restricted:
            raise HttpError(403, "Students can only update their own notes on a meeting.")
    for field in ("title", "date", "link", "status", "minutes", "next_steps", "student_notes"):
        if field in payload:
            value = payload[field]
            if field == "date":
                value = _parse_meeting_date(value)
            setattr(m, field, value)
    m.save()
    return _serialize_meeting(m)


@router.put("/meetings/{meeting_id}/student-notes", auth=BearerAuth())
def update_student_notes(request, meeting_id: str, payload: MeetingStudentNotesIn):
    identity = _require_identity(request)
    if identity.role != "student":
        raise HttpError(403, "Only students can update meeting notes.")
    m = models.Meeting.objects.filter(id=meeting_id).first()
    if m is None:
        raise HttpError(404, "Meeting not found.")
    attended = models.MeetingAttendee.objects.filter(
        meeting=m, identity=identity
    ).exists()
    if not attended:
        raise HttpError(403, "You must be an attendee of this meeting to add notes.")
    m.student_notes = payload.student_notes
    m.save(update_fields=["student_notes", "updated_at"])
    return _serialize_meeting(m)


def _get_meeting_for_notes(meeting_id: str, identity: Identity) -> models.Meeting:
    """Load a meeting and verify the requester is a participant (attendee).

    Raises HttpError(404) if the meeting doesn't exist and HttpError(403) if the
    requester isn't one of the meeting's attendees.
    """
    m = models.Meeting.objects.filter(id=meeting_id).first()
    if m is None:
        raise HttpError(404, "Meeting not found.")
    attended = models.MeetingAttendee.objects.filter(meeting=m, identity=identity).exists()
    if not attended:
        raise HttpError(403, "You must be a participant of this meeting.")
    return m


@router.post("/meetings/{meeting_id}/notes", auth=BearerAuth())
def create_meeting_note(request, meeting_id: str, payload: MeetingNoteIn):
    identity = _require_identity(request)
    try:
        m = _get_meeting_for_notes(meeting_id, identity)
        if m.status != "Completed":
            raise HttpError(400, "Notes can only be added to completed meetings.")
        content = (payload.content or "").strip()
        if not content:
            raise HttpError(400, "Note content is required.")
        note = models.MeetingNote.objects.create(
            meeting=m, author=identity, content=content
        )
        return _serialize_meeting_note(note)
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to create note for meeting %s", meeting_id)
        raise HttpError(500, "Failed to create meeting note.")


@router.get("/meetings/{meeting_id}/notes", auth=BearerAuth())
def list_meeting_notes(request, meeting_id: str):
    identity = _require_identity(request)
    try:
        m = _get_meeting_for_notes(meeting_id, identity)
        qs = models.MeetingNote.objects.filter(meeting=m)
        return [_serialize_meeting_note(n) for n in qs]
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to list notes for meeting %s", meeting_id)
        raise HttpError(500, "Failed to load meeting notes.")


@router.put("/meetings/{meeting_id}/notes", auth=BearerAuth())
def update_meeting_notes(request, meeting_id: str, payload: MeetingNotesIn):
    """Update the meeting's official Minutes-of-Meeting fields.

    Any participant (attendee) of a *completed* meeting may edit the notes.
    Attendance is verified the same way as the other note endpoints (see
    _get_meeting_for_notes / MeetingAttendee lookups).
    """
    identity = _require_identity(request)
    try:
        m = _get_meeting_for_notes(meeting_id, identity)
        if m.status != "Completed":
            raise HttpError(400, "Notes can only be edited for completed meetings.")
        _require_permission(identity, Permission.MOM_UPDATE)
        m.minutes = (payload.minutes or "").strip()
        m.next_steps = (payload.next_steps or "").strip()
        m.student_notes = (payload.student_notes or "").strip()
        m.save(update_fields=["minutes", "next_steps", "student_notes", "updated_at"])
        return _serialize_meeting(m)
    except HttpError:
        raise
    except Exception:
        logger.exception("Failed to update notes for meeting %s", meeting_id)
        raise HttpError(500, "Failed to update meeting notes.")


@router.delete("/meetings/{meeting_id}", auth=BearerAuth())
def delete_meeting(request, meeting_id: str):
    identity = _require_identity(request)
    m = _get_or_404(models.Meeting, meeting_id, "Meeting")
    _require_meeting_permission(identity, Permission.MEETINGS_DELETE, m)
    m.delete()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/mom", auth=BearerAuth())
def create_mom(request, meeting_id: str, payload: MeetingNotesIn):
    """Create Minutes of Meeting for a completed meeting."""
    identity = _require_identity(request)
    _require_permission(identity, Permission.MOM_CREATE)
    m = _get_or_404(models.Meeting, meeting_id, "Meeting")
    _ensure_can_write_mom(identity, m)
    if m.status != "Completed":
        raise HttpError(400, "MoM can only be created for completed meetings.")
    if (m.minutes or "").strip():
        raise HttpError(409, "Minutes already exist for this meeting; update them instead.")
    m.minutes = (payload.minutes or "").strip()
    m.next_steps = (payload.next_steps or "").strip()
    m.student_notes = (payload.student_notes or "").strip()
    m.save(update_fields=["minutes", "next_steps", "student_notes", "updated_at"])
    return _serialize_meeting(m)


@router.put("/meetings/{meeting_id}/mom", auth=BearerAuth())
def update_mom(request, meeting_id: str, payload: MeetingNotesIn):
    """Update Minutes of Meeting for a completed meeting."""
    identity = _require_identity(request)
    _require_permission(identity, Permission.MOM_UPDATE)
    m = _get_or_404(models.Meeting, meeting_id, "Meeting")
    _ensure_can_write_mom(identity, m)
    if m.status != "Completed":
        raise HttpError(400, "MoM can only be updated for completed meetings.")
    m.minutes = (payload.minutes or "").strip()
    m.next_steps = (payload.next_steps or "").strip()
    m.student_notes = (payload.student_notes or "").strip()
    m.save(update_fields=["minutes", "next_steps", "student_notes", "updated_at"])
    return _serialize_meeting(m)


# ─── Notifications ──────────────────────────────────────────

@router.get("/notifications", auth=BearerAuth())
def list_notifications(request):
    identity = _require_identity(request)
    try:
        qs = models.Notification.objects.filter(user=identity)
        return [_serialize_notification(n) for n in qs]
    except Exception:
        logger.exception("Failed to list notifications for identity %s", identity.id)
        raise HttpError(500, "Failed to load notifications.")


@router.put("/notifications/{notification_id}/read", auth=BearerAuth())
def mark_notification_read(request, notification_id: str):
    identity = _require_identity(request)
    n = models.Notification.objects.filter(id=notification_id, user=identity).first()
    if n is None:
        raise HttpError(404, "Notification not found.")
    n.read = True
    n.save()
    return _serialize_notification(n)


# ─── Evaluations ────────────────────────────────────────────

@router.get("/evaluations/by-project/{project_id}", auth=BearerAuth())
def list_evaluations(request, project_id: str):
    identity = _require_identity(request)
    project = _get_accessible_project(identity, project_id)
    qs = models.Evaluation.objects.filter(project=project)
    return [_serialize_evaluation(e) for e in qs]


@router.post("/evaluations", auth=BearerAuth())
def create_evaluation(request, payload: EvaluationIn):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty", "mentor"):
        raise HttpError(403, "Insufficient permissions.")
    project = _get_accessible_project(identity, payload.project_id)
    student = _get_or_404(Identity, payload.student_id, "Student")
    mentor = _get_or_404(Identity, payload.mentor_id, "Mentor")
    e = models.Evaluation.objects.create(
        project=project, student=student, mentor=mentor,
        communication_score=payload.communication_score,
        execution_score=payload.execution_score,
        quality_score=payload.quality_score,
        final_grade=payload.final_grade,
        comments=payload.comments,
        firestore_id=str(uuid.uuid4()),
    )
    return _serialize_evaluation(e)


@router.delete("/evaluations/{evaluation_id}", auth=BearerAuth())
def delete_evaluation(request, evaluation_id: str):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization", "faculty"):
        raise HttpError(403, "Access denied.")
    e = _get_or_404(models.Evaluation, evaluation_id, "Evaluation")
    _ensure_project_access(identity, e.project)
    e.delete()
    return {"ok": True}


# ─── Templates ──────────────────────────────────────────────

@router.get("/templates", auth=BearerAuth())
def list_templates(request):
    identity = _require_identity(request)
    qs = models.Template.objects.all()
    if identity.role != "admin":
        org = _resolve_org(identity)
        if org:
            qs = qs.filter(Q(org=org) | Q(org__isnull=True))
        else:
            qs = qs.filter(org__isnull=True)
    return [
        {
            "id": str(t.id),
            "org_id": str(t.org_id) if t.org_id else None,
            "title": t.title, "description": t.description,
            "phases": t.phases or [], "milestones": t.milestones or [],
            "created_at": t.created_at.isoformat(),
            "updated_at": t.updated_at.isoformat(),
        }
        for t in qs
    ]


@router.post("/templates", auth=BearerAuth())
def create_template(request, payload: TemplateIn):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Insufficient permissions.")
    org = None
    if identity.role == "organization":
        # Org admins always create templates for their own organization.
        org = _resolve_org(identity)
        if org is None:
            raise HttpError(403, "Access denied.")
    elif payload.org_id:
        org = _get_or_404(models.Organization, payload.org_id, "Organization")
    t = models.Template.objects.create(
        org=org, title=payload.title, description=payload.description,
        phases=payload.phases, milestones=payload.milestones,
        firestore_id=str(uuid.uuid4()),
    )
    return {
        "id": str(t.id),
        "org_id": str(t.org_id) if t.org_id else None,
        "title": t.title, "description": t.description,
        "phases": t.phases or [], "milestones": t.milestones or [],
        "created_at": t.created_at.isoformat(),
        "updated_at": t.updated_at.isoformat(),
    }


@router.put("/templates/{template_id}", auth=BearerAuth())
def update_template(request, template_id: str, payload: dict = Body(...)):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Insufficient permissions.")
    t = _get_or_404(models.Template, template_id, "Template")
    _ensure_same_org(identity, t.org)
    for field in ("title", "description", "phases", "milestones"):
        if field in payload:
            setattr(t, field, payload[field])
    t.save()
    return {
        "id": str(t.id),
        "org_id": str(t.org_id) if t.org_id else None,
        "title": t.title, "description": t.description,
        "phases": t.phases or [], "milestones": t.milestones or [],
        "created_at": t.created_at.isoformat(),
        "updated_at": t.updated_at.isoformat(),
    }


@router.delete("/templates/{template_id}", auth=BearerAuth())
def delete_template(request, template_id: str):
    identity = _require_identity(request)
    if identity.role not in ("admin", "organization"):
        raise HttpError(403, "Access denied.")
    t = _get_or_404(models.Template, template_id, "Template")
    _ensure_same_org(identity, t.org)
    t.delete()
    return {"ok": True}
