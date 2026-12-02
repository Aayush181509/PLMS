"""
One private GitLab repository per PLMS project, with members matching PLMS roles.

Layout: plms/<org slug>/<classroom slug>-<id6>/<project slug>-<id6>
Levels: classroom faculty / faculty owner 40, students 30 (read or frozen 20,
none = removed), mentors 20, org admins of the org 20, super admins 20.
Nothing here raises: GitLab problems leave repo_status="failed" or are logged,
and `manage.py gitlab_sync` repairs them later.
"""
import logging
import re
import uuid

from django.conf import settings
from django.utils.text import slugify

from apps.auth.models import Identity
from apps.core import models as core_models
from apps.core.gitlab_client import DEVELOPER, MAINTAINER, REPORTER, get_client, is_configured
from apps.core.gitlab_users import ensure_gitlab_user, is_identity_active

logger = logging.getLogger(__name__)

NO_CLASSROOM = "no-classroom"


def _slug(text: str, ident: uuid.UUID, limit: int = 40) -> str:
    base = slugify(text)[:limit].strip("-")
    return f"{base}-{ident.hex[:6]}" if base else f"p-{ident.hex[:6]}"


def _clean_name(text: str, allowed: str, fallback: str) -> str:
    name = re.sub(rf"[^\w{allowed} ]", " ", text)
    name = re.sub(r"\s+", " ", name).strip(" -.+()")
    return name[:255] or fallback


def _repo_name(title: str) -> str:
    """GitLab project names allow letters, digits, emoji, _ . + - and spaces."""
    return _clean_name(title, r".+\-", "project")


def _group_name(text: str) -> str:
    """GitLab group names allow letters, digits, emoji, _ . - ( ) and spaces."""
    return _clean_name(text, r".()\-", "group")


def _group(client, parent: dict, name: str, path: str) -> dict:
    full_path = f"{parent['full_path']}/{path}"
    return client.get_group(full_path) or client.create_group(_group_name(name), path, parent["id"])


def namespace_for(client, project: core_models.Project) -> int:
    root = client.get_group("plms")
    if root is None:
        raise RuntimeError("GitLab group 'plms' missing - run deploy/gitlab-bootstrap.rb")
    org = _group(client, root, project.org.name, project.org.slug)
    if project.classroom_id:
        c = project.classroom
        leaf = _group(client, org, c.name, _slug(c.name, c.id, 50))
    else:
        leaf = _group(client, org, "No classroom", NO_CLASSROOM)
    return leaf["id"]


def desired_access(project: core_models.Project) -> dict:
    """PLMS identity id -> GitLab access level for this project's repository."""
    levels: dict = {}

    def grant(identity, level):
        if identity is not None and is_identity_active(identity):
            levels[identity.id] = max(levels.get(identity.id, 0), level)

    if project.classroom_id and project.classroom.faculty_id:
        grant(project.classroom.faculty, MAINTAINER)
    if project.owner and project.owner.role == "faculty":
        grant(project.owner, MAINTAINER)
    for rel in project.mentor_assignments.select_related("mentor"):
        grant(rel.mentor, REPORTER)
    for pm in project.memberships.select_related("member"):
        if pm.repo_access == core_models.RepoAccessLevel.NONE:
            continue
        frozen_or_read = project.repo_frozen or pm.repo_access == core_models.RepoAccessLevel.READ
        grant(pm.member, REPORTER if frozen_or_read else DEVELOPER)
    for admin in Identity.objects.filter(role="organization", org_id=project.org.slug):
        grant(admin, REPORTER)
    for admin in Identity.objects.filter(role="admin"):
        grant(admin, REPORTER)
    return levels


def provision(project: core_models.Project) -> None:
    """Create the project's repository if it has none, then sync members."""
    if not is_configured():
        return
    if project.gitlab_project_id:
        sync_members(project)
        return
    project.repo_status = core_models.RepoStatus.PENDING
    project.save(update_fields=["repo_status", "updated_at"])
    try:
        client = get_client()
        repo = client.create_repo(
            name=_repo_name(project.title), path=_slug(project.title, project.id),
            description=(project.description or "")[:2000], visibility="private",
            namespace_id=namespace_for(client, project),
        )
        project.gitlab_project_id = repo.id
        project.repo_url = repo.web_url
        project.repo_status = core_models.RepoStatus.READY
        project.save(update_fields=["gitlab_project_id", "repo_url", "repo_status", "updated_at"])
    except Exception:
        logger.exception("Failed to provision repository for project %s", project.id)
        project.repo_status = core_models.RepoStatus.FAILED
        project.save(update_fields=["repo_status", "updated_at"])
        return
    sync_members(project)


def sync_members(project: core_models.Project) -> None:
    """Make the repository's direct members exactly match desired_access()."""
    if not project.gitlab_project_id or not is_configured():
        return
    try:
        client = get_client()
        want: dict[int, int] = {}
        levels = desired_access(project)
        for identity in Identity.objects.filter(id__in=levels):
            user = ensure_gitlab_user(identity, client)
            if user is not None:
                want[user.id] = levels[identity.id]
            elif identity.gitlab_user_id:
                # Transient GitLab trouble: keep the known account, never remove it.
                want[identity.gitlab_user_id] = levels[identity.id]
        current = client.list_members(project.gitlab_project_id)
        for user_id, level in want.items():
            if current.get(user_id) != level:
                try:
                    client.set_member(project.gitlab_project_id, user_id, level)
                except Exception:
                    logger.exception("Failed to set member %s on project %s", user_id, project.id)
        plms_users = set(
            Identity.objects.filter(gitlab_user_id__in=list(current))
            .values_list("gitlab_user_id", flat=True)
        )
        for user_id in current:
            if user_id not in want and user_id in plms_users:
                try:
                    client.remove_member(project.gitlab_project_id, user_id)
                except Exception:
                    logger.exception("Failed to remove member %s from project %s", user_id, project.id)
    except Exception:
        logger.exception("Failed to sync repository members for project %s", project.id)
