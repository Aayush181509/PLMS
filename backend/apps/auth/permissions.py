"""
Permission constants and resolution logic.

Resolution order (later steps override earlier ones):
  1. Hard-coded defaults for the identity's role (this file)
  2. `role_permissions` row for that role, if present, REPLACES the
     defaults entirely
  3. `user_permissions` row for that identity applies granted/revoked
     on top
"""

from apps.auth.models import RolePermissionOverride, UserPermissionOverride


class Permission:
    # -- Dashboard --
    DASHBOARD_VIEW = "dashboard.view"

    # -- Projects --
    PROJECTS_VIEW = "projects.view"
    PROJECTS_CREATE = "projects.create"
    PROJECTS_EDIT = "projects.edit"
    PROJECTS_DELETE = "projects.delete"
    PROJECTS_ARCHIVE = "projects.archive"
    PROJECTS_MANAGE_MEMBERS = "projects.manage_members"

    # -- Tasks --
    TASKS_VIEW = "tasks.view"
    TASKS_CREATE = "tasks.create"
    TASKS_EDIT = "tasks.edit"
    TASKS_DELETE = "tasks.delete"
    TASKS_CHANGE_STATUS = "tasks.change_status"

    # -- Milestones --
    MILESTONES_VIEW = "milestones.view"
    MILESTONES_CREATE = "milestones.create"
    MILESTONES_EDIT = "milestones.edit"
    MILESTONES_DELETE = "milestones.delete"

    # -- Classrooms --
    CLASSROOMS_VIEW = "classrooms.view"
    CLASSROOMS_CREATE = "classrooms.create"
    CLASSROOMS_EDIT = "classrooms.edit"
    CLASSROOMS_DELETE = "classrooms.delete"
    CLASSROOMS_ENROLL = "classrooms.enroll"

    # -- Meetings --
    MEETINGS_VIEW = "meetings.view"
    MEETINGS_CREATE = "meetings.create"
    MEETINGS_EDIT = "meetings.edit"
    MEETINGS_DELETE = "meetings.delete"

    # -- Minutes of Meeting (MoM) --
    MOM_CREATE = "mom.create"
    MOM_UPDATE = "mom.update"

    # -- Weekly Logs --
    LOGS_VIEW = "logs.view"
    LOGS_CREATE = "logs.create"
    LOGS_APPROVE = "logs.approve"

    # -- Templates --
    TEMPLATES_VIEW = "templates.view"
    TEMPLATES_CREATE = "templates.create"
    TEMPLATES_EDIT = "templates.edit"
    TEMPLATES_DELETE = "templates.delete"

    # -- Users / Org Members --
    USERS_VIEW = "users.view"
    USERS_CREATE = "users.create"
    USERS_EDIT = "users.edit"
    USERS_DELETE = "users.delete"
    USERS_BULK_UPLOAD = "users.bulk_upload"

    # -- Organizations --
    ORGS_VIEW = "organizations.view"
    ORGS_APPROVE = "organizations.approve"
    ORGS_REVOKE = "organizations.revoke"

    # -- Reports --
    REPORTS_VIEW = "reports.view"

    # -- Notifications --
    NOTIFICATIONS_VIEW = "notifications.view"
    NOTIFICATIONS_CREATE = "notifications.create"

    # -- Feedback / Monitoring --
    FEEDBACK_VIEW = "feedback.view"
    FEEDBACK_CREATE = "feedback.create"

    # -- Comments --
    COMMENTS_VIEW = "comments.view"
    COMMENTS_CREATE = "comments.create"
    COMMENTS_DELETE = "comments.delete"

    # -- Evaluations --
    EVALUATIONS_VIEW = "evaluations.view"
    EVALUATIONS_CREATE = "evaluations.create"

    # -- Admin --
    ROLES_MANAGE = "roles.manage"
    ADMIN_USERS = "admin.manage_users"


DEFAULT_ROLE_PERMISSIONS = {
    "admin": [
        "dashboard.view",
        "projects.view", "projects.create", "projects.edit", "projects.delete",
        "projects.archive", "projects.manage_members",
        "tasks.view", "tasks.create", "tasks.edit", "tasks.delete", "tasks.change_status",
        "milestones.view", "milestones.create", "milestones.edit", "milestones.delete",
        "classrooms.view", "classrooms.create", "classrooms.edit", "classrooms.delete", "classrooms.enroll",
        "meetings.view", "meetings.create", "meetings.edit", "meetings.delete",
        "mom.create", "mom.update",
        "logs.view", "logs.create", "logs.approve",
        "templates.view", "templates.create", "templates.edit", "templates.delete",
        "users.view", "users.create", "users.edit", "users.delete", "users.bulk_upload",
        "organizations.view", "organizations.approve", "organizations.revoke",
        "reports.view",
        "notifications.view", "notifications.create",
        "feedback.view", "feedback.create",
        "comments.view", "comments.create", "comments.delete",
        "evaluations.view", "evaluations.create",
        "roles.manage", "admin.manage_users",
    ],
    "organization": [
        "dashboard.view",
        "projects.view", "projects.create", "projects.edit", "projects.delete",
        "projects.archive", "projects.manage_members",
        "tasks.view",
        "milestones.view",
        "classrooms.view", "classrooms.create", "classrooms.edit", "classrooms.delete", "classrooms.enroll",
        "meetings.view", "meetings.create", "meetings.edit", "meetings.delete",
        "mom.create", "mom.update",
        "logs.view",
        "templates.view",
        "users.view", "users.create", "users.edit", "users.delete", "users.bulk_upload",
        "reports.view",
        "notifications.view", "notifications.create",
        "comments.view", "comments.create",
    ],
    "mentor": [
        "dashboard.view",
        "projects.view", "projects.edit",
        "tasks.view", "tasks.edit", "tasks.change_status",
        "milestones.view", "milestones.create", "milestones.edit", "milestones.delete",
        "classrooms.view",
        "meetings.view", "meetings.create", "meetings.edit",
        "mom.create", "mom.update",
        "logs.view", "logs.approve",
        "reports.view",
        "notifications.view",
        "feedback.view", "feedback.create",
        "comments.view", "comments.create",
        "evaluations.view", "evaluations.create",
    ],
    "faculty": [
        "dashboard.view",
        "projects.view", "projects.create", "projects.edit",
        "tasks.view", "tasks.edit", "tasks.change_status",
        "milestones.view",
        "classrooms.view", "classrooms.create", "classrooms.edit", "classrooms.enroll",
        "meetings.view", "meetings.create", "meetings.edit",
        "mom.create", "mom.update",
        "logs.view", "logs.approve",
        "users.view",
        "reports.view",
        "notifications.view",
        "comments.view", "comments.create",
    ],
    "student": [
        "dashboard.view",
        "projects.view",
        "tasks.view", "tasks.create", "tasks.edit", "tasks.change_status",
        "milestones.view",
        "classrooms.view",
        "meetings.view", "meetings.create", "meetings.edit",
        "mom.create", "mom.update",
        "logs.view", "logs.create",
        "reports.view",
        "notifications.view",
        "feedback.view",
        "comments.view", "comments.create",
    ],
}


def get_effective_permissions(identity) -> set:
    """
    Resolve the final permission set for an Identity instance:
      1. Start with the hard-coded defaults for their role.
      2. If a `role_permissions` row exists for that role, it REPLACES
         the defaults entirely.
      3. Apply any `user_permissions` grants/revokes on top.
    """
    permissions = set(DEFAULT_ROLE_PERMISSIONS.get(identity.role, []))

    role_override = RolePermissionOverride.objects.filter(role=identity.role).first()
    if role_override:
        permissions = set(role_override.permissions)

    user_override = UserPermissionOverride.objects.filter(identity_id=identity.id).first()
    if user_override:
        permissions |= set(user_override.granted)
        permissions -= set(user_override.revoked)

    return permissions
