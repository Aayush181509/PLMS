"""
Domain models for the PLMS application.

All application data that was previously stored in Firestore now lives here,
with proper foreign keys, constraints, and referential integrity.

Progress fields (Milestone.completion_percentage, Project.progress) are stored
columns recalculated via Django signals when Task statuses change.  See
apps.core.signals for the recalculation logic.
"""

import uuid

from django.db import models


# ---------------------------------------------------------------------------
# Choices
# ---------------------------------------------------------------------------

class ClassroomStatus(models.TextChoices):
    ACTIVE = "Active", "Active"
    ARCHIVED = "Archived", "Archived"


class ProjectStatus(models.TextChoices):
    DRAFT = "Draft", "Draft"
    PLANNING = "Planning", "Planning"
    IN_PROGRESS = "In Progress", "In Progress"
    ON_HOLD = "On Hold", "On Hold"
    COMPLETED = "Completed", "Completed"
    CANCELLED = "Cancelled", "Cancelled"
    ARCHIVED = "Archived", "Archived"


class RepoStatus(models.TextChoices):
    NONE = "none", "None"
    PENDING = "pending", "Pending"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class RepoAccessLevel(models.TextChoices):
    NONE = "none", "None"
    READ = "read", "Read"
    WRITE = "write", "Write"


class MilestoneStatus(models.TextChoices):
    PENDING = "Pending", "Pending"
    IN_PROGRESS = "In Progress", "In Progress"
    COMPLETED = "Completed", "Completed"
    DELAYED = "Delayed", "Delayed"
    BLOCKED = "Blocked", "Blocked"


class TaskStatus(models.TextChoices):
    TODO = "To Do", "To Do"
    IN_PROGRESS = "In Progress", "In Progress"
    COMPLETED = "Completed", "Completed"


class TaskPriority(models.TextChoices):
    LOW = "Low", "Low"
    MEDIUM = "Medium", "Medium"
    HIGH = "High", "High"
    CRITICAL = "Critical", "Critical"


class ProjectMemberRole(models.TextChoices):
    PROJECT_OWNER = "Project Owner", "Project Owner"
    LEAD = "Lead", "Lead"
    CONTRIBUTOR = "Contributor", "Contributor"
    STUDENT = "Student", "Student"
    RESEARCHER = "Researcher", "Researcher"
    ANALYST = "Analyst", "Analyst"
    DESIGNER = "Designer", "Designer"
    DEVELOPER = "Developer", "Developer"
    OTHER = "Other", "Other"


class LogStatus(models.TextChoices):
    APPROVED = "approved", "approved"
    PENDING = "pending", "pending"
    REJECTED = "rejected", "rejected"


class MeetingStatus(models.TextChoices):
    SCHEDULED = "Scheduled", "Scheduled"
    COMPLETED = "Completed", "Completed"
    CANCELLED = "Cancelled", "Cancelled"


class NotificationType(models.TextChoices):
    INFO = "info", "info"
    WARNING = "warning", "warning"
    SUCCESS = "success", "success"
    ALERT = "alert", "alert"


class RiskFlag(models.TextChoices):
    LOW = "Low Risk", "Low Risk"
    MEDIUM = "Medium Risk", "Medium Risk"
    HIGH = "High Risk", "High Risk"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uuid() -> str:
    return str(uuid.uuid4())


# ---------------------------------------------------------------------------
# Organization
# ---------------------------------------------------------------------------

class Organization(models.Model):
    """Top-level tenant. Maps to Firestore users where role='organization'."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.CharField(max_length=100, unique=True, db_index=True)
    is_verified = models.BooleanField(default=False)
    is_revoked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "organizations"
        ordering = ["name"]

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# Classroom
# ---------------------------------------------------------------------------

class Classroom(models.Model):
    """A classroom within an organization, assigned to a faculty member."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="classrooms"
    )
    faculty = models.ForeignKey(
        "auth.Identity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="classrooms_faculty",
    )
    name = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=ClassroomStatus.choices,
        default=ClassroomStatus.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "classrooms"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ClassroomStudent(models.Model):
    """Many-to-many: students enrolled in a classroom."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    classroom = models.ForeignKey(
        Classroom, on_delete=models.CASCADE, related_name="enrollments"
    )
    student = models.ForeignKey(
        "auth.Identity",
        on_delete=models.CASCADE,
        related_name="classroom_enrollments",
    )
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "classroom_students"
        unique_together = [("classroom", "student")]


# ---------------------------------------------------------------------------
# Project
# ---------------------------------------------------------------------------

class Project(models.Model):
    """A technology project, optionally linked to a classroom."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="projects"
    )
    classroom = models.ForeignKey(
        Classroom,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="projects",
    )
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    owner = models.ForeignKey(
        "auth.Identity",
        on_delete=models.PROTECT,
        related_name="owned_projects",
    )
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=ProjectStatus.choices,
        default=ProjectStatus.DRAFT,
    )
    progress = models.PositiveSmallIntegerField(default=0)
    attachments = models.JSONField(default=list, blank=True)
    repo_url = models.URLField(max_length=500, blank=True, default="")
    gitlab_project_id = models.BigIntegerField(null=True, blank=True)
    repo_status = models.CharField(
        max_length=10,
        choices=RepoStatus.choices,
        default=RepoStatus.NONE,
    )
    repo_frozen = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "projects"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class ProjectMember(models.Model):
    """Team members assigned to a project."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="memberships"
    )
    member = models.ForeignKey(
        "auth.Identity",
        on_delete=models.CASCADE,
        related_name="project_memberships",
    )
    role = models.CharField(
        max_length=30, choices=ProjectMemberRole.choices, default=ProjectMemberRole.CONTRIBUTOR
    )
    department = models.CharField(max_length=100, blank=True, default="")
    joined_at = models.DateField()
    repo_access = models.CharField(
        max_length=10,
        choices=RepoAccessLevel.choices,
        default=RepoAccessLevel.WRITE,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_members"
        unique_together = [("project", "member")]


class ProjectMentor(models.Model):
    """Mentors assigned to a project."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="mentor_assignments"
    )
    mentor = models.ForeignKey(
        "auth.Identity",
        on_delete=models.CASCADE,
        related_name="mentor_assignments",
    )
    designation = models.CharField(max_length=100, blank=True, default="")
    department = models.CharField(max_length=100, blank=True, default="")
    expertise = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "project_mentors"
        unique_together = [("project", "mentor")]


# ---------------------------------------------------------------------------
# Milestone
# ---------------------------------------------------------------------------

class Milestone(models.Model):
    """A milestone within a project. completion_percentage is signal-synced."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="milestones"
    )
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    deadline = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=MilestoneStatus.choices,
        default=MilestoneStatus.PENDING,
    )
    completion_percentage = models.PositiveSmallIntegerField(default=0)
    created_by = models.ForeignKey(
        "auth.Identity",
        on_delete=models.PROTECT,
        related_name="created_milestones",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "milestones"
        ordering = ["deadline"]

    def __str__(self):
        return f"{self.project.title} — {self.title}"


class MilestoneSummary(models.Model):
    """A summary/attachment file submitted by a student or mentor for a milestone."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    milestone = models.ForeignKey(
        Milestone, on_delete=models.CASCADE, related_name="summaries"
    )
    uploader = models.ForeignKey(
        "auth.Identity",
        on_delete=models.PROTECT,
        related_name="milestone_summaries",
    )
    file = models.FileField(upload_to="milestone_summaries/%Y/%m/")
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=200, blank=True, default="")
    size = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "milestone_summaries"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.original_filename} ({self.milestone_id})"


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------

class Task(models.Model):
    """A task within a project, optionally belonging to a milestone."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="tasks"
    )
    milestone = models.ForeignKey(
        Milestone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks",
    )
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    assignee = models.ForeignKey(
        "auth.Identity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tasks",
    )
    priority = models.CharField(
        max_length=20,
        choices=TaskPriority.choices,
        default=TaskPriority.MEDIUM,
    )
    deadline = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=TaskStatus.choices,
        default=TaskStatus.TODO,
    )
    attachments = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "tasks"
        ordering = ["deadline"]

    def __str__(self):
        return self.title


class TaskDependency(models.Model):
    """Self-referential M2M: from_task blocks to_task."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    from_task = models.ForeignKey(
        Task, on_delete=models.CASCADE, related_name="unblocks"
    )
    to_task = models.ForeignKey(
        Task, on_delete=models.CASCADE, related_name="blocked_by"
    )

    class Meta:
        db_table = "task_dependencies"
        unique_together = [("from_task", "to_task")]


class TaskMilestoneHistory(models.Model):
    """Audit trail of every change to a task's milestone assignment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(
        Task, on_delete=models.CASCADE, related_name="milestone_history"
    )
    from_milestone = models.ForeignKey(
        Milestone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="history_from",
    )
    to_milestone = models.ForeignKey(
        Milestone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="history_to",
    )
    # Title snapshots so the audit trail stays readable even if a milestone
    # is later deleted (the FK above becomes NULL on delete).
    from_milestone_title = models.CharField(max_length=300, blank=True, default="")
    to_milestone_title = models.CharField(max_length=300, blank=True, default="")
    changed_by = models.ForeignKey(
        "auth.Identity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="task_milestone_changes",
    )
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "task_milestone_history"
        ordering = ["-changed_at"]

    def __str__(self):
        return (
            f"Task {self.task_id}: {self.from_milestone_id} -> "
            f"{self.to_milestone_id} by {self.changed_by_id} at {self.changed_at}"
        )


# ---------------------------------------------------------------------------
# Comment
# ---------------------------------------------------------------------------

class Comment(models.Model):
    """A comment on a project, optionally scoped to a task or milestone."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="comments"
    )
    task = models.ForeignKey(
        Task, on_delete=models.SET_NULL, null=True, blank=True, related_name="comments"
    )
    milestone = models.ForeignKey(
        Milestone,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="comments",
    )
    author = models.ForeignKey(
        "auth.Identity", on_delete=models.PROTECT, related_name="comments"
    )
    message = models.TextField()
    attachment = models.URLField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "comments"
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Mentor Feedback
# ---------------------------------------------------------------------------

class MentorFeedback(models.Model):
    """Feedback from a mentor on a project, with rating and risk flag."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mentor = models.ForeignKey(
        "auth.Identity", on_delete=models.PROTECT, related_name="feedback_given"
    )
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="feedback"
    )
    feedback_text = models.TextField()
    rating = models.PositiveSmallIntegerField()
    risk_flag = models.CharField(max_length=20, choices=RiskFlag.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "mentor_feedback"
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Weekly Log
# ---------------------------------------------------------------------------

class WeeklyLog(models.Model):
    """Weekly progress log submitted by a student for a project."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="logs"
    )
    author = models.ForeignKey(
        "auth.Identity", on_delete=models.PROTECT, related_name="logs"
    )
    week_number = models.PositiveSmallIntegerField()
    date = models.DateField()
    content = models.TextField()
    status = models.CharField(
        max_length=20, choices=LogStatus.choices, default=LogStatus.PENDING
    )
    feedback = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "weekly_logs"
        ordering = ["-date"]


# ---------------------------------------------------------------------------
# Meeting
# ---------------------------------------------------------------------------

class Meeting(models.Model):
    """A meeting for a project."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="meetings"
    )
    title = models.CharField(max_length=300)
    date = models.DateTimeField()
    link = models.URLField(blank=True, default="")
    status = models.CharField(
        max_length=20,
        choices=MeetingStatus.choices,
        default=MeetingStatus.SCHEDULED,
    )
    minutes = models.TextField(blank=True, default="")
    next_steps = models.TextField(blank=True, default="")
    student_notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "meetings"
        ordering = ["-date"]


class MeetingAttendee(models.Model):
    """Many-to-many: attendees of a meeting."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    meeting = models.ForeignKey(
        Meeting, on_delete=models.CASCADE, related_name="attendee_links"
    )
    identity = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="meeting_attendances"
    )

    class Meta:
        db_table = "meeting_attendees"
        unique_together = [("meeting", "identity")]


class MeetingNote(models.Model):
    """A note (meeting minutes entry) authored by a participant of a completed meeting."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    meeting = models.ForeignKey(
        Meeting, on_delete=models.CASCADE, related_name="notes"
    )
    author = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="meeting_notes"
    )
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "meeting_notes"
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.meeting.title} — note by {self.author.name}"


# ---------------------------------------------------------------------------
# Project Evaluation
# ---------------------------------------------------------------------------

# Maximum attainable score per evaluation section.  The API layer validates
# every write against these bounds and the DB enforces them via CheckConstraints,
# so the numbers here are the single source of truth for the 100-point rubric.
EVALUATION_SECTION_MAX = {
    "project": 20,
    "attendance": 10,
    "weekly_log": 10,
    "git_commits": 15,
    "contribution": 15,
    "milestones": 15,
    "objectives": 15,
}
EVALUATION_TOTAL_MAX = sum(EVALUATION_SECTION_MAX.values())  # 100
EVALUATION_REMARK_MAX_LENGTH = 2000


def _score_range(field: str, section: str) -> models.Q:
    return models.Q(
        **{f"{field}__gte": 0, f"{field}__lte": EVALUATION_SECTION_MAX[section]}
    )


class ProjectEvaluation(models.Model):
    """Faculty-entered grading rubric for a project, across 7 scored sections.

    One row per project (OneToOne).  Only faculty may create or update it; every
    other role gets read-only access.  Scores are bounded per section and sum to
    a maximum of 100.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.OneToOneField(
        Project, on_delete=models.CASCADE, related_name="evaluation"
    )

    # --- Scores (0 .. section max) ---
    project_score = models.PositiveSmallIntegerField(default=0)
    attendance_score = models.PositiveSmallIntegerField(default=0)
    weekly_log_score = models.PositiveSmallIntegerField(default=0)
    git_commits_score = models.PositiveSmallIntegerField(default=0)
    contribution_score = models.PositiveSmallIntegerField(default=0)
    milestones_score = models.PositiveSmallIntegerField(default=0)
    objectives_score = models.PositiveSmallIntegerField(default=0)

    # --- Remarks, one per section ---
    project_remarks = models.TextField(blank=True, default="")
    attendance_remarks = models.TextField(blank=True, default="")
    weekly_log_remarks = models.TextField(blank=True, default="")
    git_commits_remarks = models.TextField(blank=True, default="")
    contribution_remarks = models.TextField(blank=True, default="")
    milestones_remarks = models.TextField(blank=True, default="")
    objectives_remarks = models.TextField(blank=True, default="")

    # --- Audit trail ---
    evaluated_by = models.ForeignKey(
        "auth.Identity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="project_evaluations_given",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "project_evaluations"
        ordering = ["-updated_at"]
        constraints = [
            models.CheckConstraint(
                condition=_score_range("project_score", "project"),
                name="project_evaluation_project_score_range",
            ),
            models.CheckConstraint(
                condition=_score_range("attendance_score", "attendance"),
                name="project_evaluation_attendance_score_range",
            ),
            models.CheckConstraint(
                condition=_score_range("weekly_log_score", "weekly_log"),
                name="project_evaluation_weekly_log_score_range",
            ),
            models.CheckConstraint(
                condition=_score_range("git_commits_score", "git_commits"),
                name="project_evaluation_git_commits_score_range",
            ),
            models.CheckConstraint(
                condition=_score_range("contribution_score", "contribution"),
                name="project_evaluation_contribution_score_range",
            ),
            models.CheckConstraint(
                condition=_score_range("milestones_score", "milestones"),
                name="project_evaluation_milestones_score_range",
            ),
            models.CheckConstraint(
                condition=_score_range("objectives_score", "objectives"),
                name="project_evaluation_objectives_score_range",
            ),
        ]

    def __str__(self):
        return f"{self.project.title} — {self.total_score}/{EVALUATION_TOTAL_MAX}"

    @property
    def total_score(self) -> int:
        return (
            self.project_score
            + self.attendance_score
            + self.weekly_log_score
            + self.git_commits_score
            + self.contribution_score
            + self.milestones_score
            + self.objectives_score
        )


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

class Notification(models.Model):
    """In-app notification for a user."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="notifications"
    )
    title = models.CharField(max_length=300)
    message = models.TextField()
    type = models.CharField(
        max_length=20, choices=NotificationType.choices, default=NotificationType.INFO
    )
    read = models.BooleanField(default=False)
    link = models.URLField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "notifications"
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

class Evaluation(models.Model):
    """Student evaluation by a mentor for a project."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="evaluations"
    )
    student = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="evaluations_received"
    )
    mentor = models.ForeignKey(
        "auth.Identity", on_delete=models.PROTECT, related_name="evaluations_given"
    )
    communication_score = models.PositiveSmallIntegerField()
    execution_score = models.PositiveSmallIntegerField()
    quality_score = models.PositiveSmallIntegerField()
    final_grade = models.CharField(max_length=10)
    comments = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "evaluations"
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# GitLab Provisioning Outbox
# ---------------------------------------------------------------------------


class GitLabOutboxEvent(models.TextChoices):
    """Types of GitLab provisioning events."""

    CREATE_USER = "create_user", "Create User"
    UPDATE_USER = "update_user", "Update User"
    BLOCK_USER = "block_user", "Block User"
    UNBLOCK_USER = "unblock_user", "Unblock User"
    UPDATE_MEMBERSHIP = "update_membership", "Update Membership"
    CREATE_REPO = "create_repo", "Create Repository"
    UPDATE_REPO = "update_repo", "Update Repository"
    ARCHIVE_REPO = "archive_repo", "Archive Repository"


class GitLabOutbox(models.Model):
    """
    Outbox table for reliable GitLab provisioning events.

    Events are written in the same DB transaction as the PLMS change,
    then processed asynchronously by a worker with retry and exponential backoff.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(max_length=30, choices=GitLabOutboxEvent.choices)
    payload = models.JSONField(default=dict)
    status = models.CharField(
        max_length=20,
        choices=[
            ("pending", "Pending"),
            ("processing", "Processing"),
            ("completed", "Completed"),
            ("failed", "Failed"),
            ("dead_letter", "Dead Letter"),
        ],
        default="pending",
    )
    attempts = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=5)
    last_error = models.TextField(blank=True, default="")
    next_retry_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "gitlab_outbox"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["status", "next_retry_at"]),
            models.Index(fields=["event_type", "status"]),
        ]

    def __str__(self):
        return f"{self.event_type} ({self.status})"


class Template(models.Model):
    """Reusable project template with phases and milestone definitions."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="templates",
    )
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    phases = models.JSONField(default=list, blank=True)
    milestones = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    firestore_id = models.CharField(max_length=100, unique=True, blank=True)

    class Meta:
        db_table = "templates"
        ordering = ["title"]

    def __str__(self):
        return self.title
