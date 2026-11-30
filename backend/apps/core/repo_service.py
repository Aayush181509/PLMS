"""
Repository provisioning and member synchronization service.

This module handles the lifecycle of GitLab repositories for projects:
- Creating repositories on project creation
- Syncing member access levels based on roles
- Handling frozen repositories
"""

import logging
from django.conf import settings
from django.db import transaction
from django.utils.text import slugify

from apps.core.gitlab_client import get_client, is_configured, GitLabError, DEVELOPER, MAINTAINER, REPORTER
from apps.core.gitlab_users import ensure_gitlab_user
from apps.core import models as core_models
from apps.auth.models import Identity

logger = logging.getLogger(__name__)


def _rewrite_to_public_url(internal_url: str) -> str:
    """Rewrite internal GitLab URL to public URL for user-facing links."""
    internal_base = (settings.GITLAB_URL or "").rstrip("/")
    public_base = (settings.GITLAB_PUBLIC_URL or "").rstrip("/")
    if internal_base and public_base and internal_url.startswith(internal_base):
        return internal_url.replace(internal_base, public_base, 1)
    return internal_url


def _repo_access_to_level(repo_access: str, is_student: bool, is_frozen: bool) -> int:
    """Map repo_access string to GitLab access level."""
    if is_frozen and is_student:
        return REPORTER  # read-only when frozen
    if repo_access == core_models.RepoAccessLevel.NONE:
        return -1  # special value meaning remove
    if repo_access == core_models.RepoAccessLevel.READ:
        return REPORTER
    return DEVELOPER  # WRITE -> developer (30)


def _member_role_and_level(project: core_models.Project, member: Identity) -> tuple[str, int]:
    """Determine the member's role type and base access level for a project."""
    # Check if this member is the classroom faculty
    if project.classroom_id and project.classroom and project.classroom.faculty_id == member.id:
        return "faculty", MAINTAINER

    # Check if project owner (faculty) - give maintainer access
    if project.owner_id == member.id and member.role == "faculty":
        return "faculty", MAINTAINER

    # Check if mentor
    is_mentor = core_models.ProjectMentor.objects.filter(project=project, mentor=member).exists()
    if is_mentor:
        return "mentor", REPORTER

    # Check if student member
    pm = core_models.ProjectMember.objects.filter(project=project, member=member).first()
    if pm:
        return "student", _repo_access_to_level(pm.repo_access, True, project.repo_frozen)

    return "none", -1


def _sync_single_member(client, project: core_models.Project, member: Identity) -> None:
    """Sync a single member's access to GitLab."""
    role, level = _member_role_and_level(project, member)
    if level == -1:
        # Remove member if they have no access
        if member.gitlab_user_id:
            try:
                client.remove_member(project.gitlab_project_id, member.gitlab_user_id)
            except GitLabError as e:
                if e.status_code != 404:
                    logger.warning(
                        "Failed to remove member %s from project %s: %s",
                        member.id,
                        project.id,
                        e,
                    )
        return

    # Ensure GitLab user exists (create if needed)
    gitlab_user = ensure_gitlab_user(member)
    if not gitlab_user:
        logger.error(
            "Failed to ensure GitLab user for member %s on project %s",
            member.id,
            project.id,
        )
        return

    # Update existing member using GitLab user ID
    try:
        client.set_member(project.gitlab_project_id, gitlab_user.id, level)
    except GitLabError as e:
        logger.error(
            "Failed to set member %s on project %s: %s",
            member.id,
            project.id,
            e,
        )


def provision(project: core_models.Project) -> None:
    """
    Provision a GitLab repository for the project.

    This function NEVER raises. On any exception, it sets repo_status="failed"
    and logs the error without exposing secrets. When GitLab is not configured
    it is a no-op and the project keeps repo_status="none".
    """
    if not is_configured():
        logger.info("GitLab not configured; skipping repo provisioning for project %s", project.id)
        return

    # Mark as pending
    project.repo_status = core_models.RepoStatus.PENDING
    project.save(update_fields=["repo_status", "updated_at"])

    client = get_client()

    try:
        # Generate repo path: slugified title (max 40 chars) + first 6 chars of project UUID
        base_slug = slugify(project.title)[:40]
        short_id = str(project.id).replace("-", "")[:6]
        repo_path = f"{base_slug}-{short_id}" if base_slug else f"project-{short_id}"

        # Create the repository
        repo = client.create_repo(
            name=project.title,
            path=repo_path,
            description=project.description,
            visibility="private",
        )

        # Save GitLab project info (rewrite URL to public base for user-facing links)
        project.gitlab_project_id = repo.id
        project.repo_url = _rewrite_to_public_url(repo.web_url)
        project.repo_status = core_models.RepoStatus.READY
        project.save(update_fields=["gitlab_project_id", "repo_url", "repo_status", "updated_at"])

        # Sync members
        sync_members(project)

    except Exception as e:
        logger.exception("Failed to provision repo for project %s", project.id)
        project.repo_status = core_models.RepoStatus.FAILED
        project.save(update_fields=["repo_status", "updated_at"])


def sync_members(project: core_models.Project) -> None:
    """
    Synchronize all project members with GitLab.

    Rules:
    - Students get level from repo_access (read=20, write=30), or 20 if frozen
    - Mentors get 20 (read-only)
    - Classroom faculty gets 40 (maintainer)
    - All members are ensured to have GitLab accounts via ensure_gitlab_user
    - Members are added/updated via set_member (no email invitations)
    """
    if not project.gitlab_project_id or not is_configured():
        return

    client = get_client()

    # Collect all unique members
    member_ids = set()

    # Project members (students)
    for pm in project.memberships.select_related("member").all():
        member_ids.add(pm.member_id)

    # Mentors
    for mentor_rel in project.mentor_assignments.select_related("mentor").all():
        member_ids.add(mentor_rel.mentor_id)

    # Classroom faculty
    if project.classroom_id and project.classroom and project.classroom.faculty_id:
        member_ids.add(project.classroom.faculty_id)

    # Also include the project owner if not already included
    member_ids.add(project.owner_id)

    # Sync each member
    for member_id in member_ids:
        member = Identity.objects.filter(id=member_id).first()
        if member:
            _sync_single_member(client, project, member)