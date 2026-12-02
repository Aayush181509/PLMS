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
from apps.core.gitlab_client import DEVELOPER, MAINTAINER, REPORTER, GitLabError, get_client, is_configured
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


def namespace_for(client, project: core_models.Project) -> dict:
    """The project's leaf group ({"id", "full_path"}), created if missing."""
    root = client.get_group("plms")
    if root is None:
        raise RuntimeError("GitLab group 'plms' missing - run deploy/gitlab-bootstrap.rb")
    org = _group(client, root, project.org.name, project.org.slug)
    if project.classroom_id:
        c = project.classroom
        leaf = _group(client, org, c.name, _slug(c.name, c.id, 50))
    else:
        leaf = _group(client, org, "No classroom", NO_CLASSROOM)
    return leaf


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


def provision(project: core_models.Project, ensure_users: bool = False) -> None:
    """Create the project's repository if it has none, then sync members."""
    if not is_configured():
        return
    if project.gitlab_project_id:
        sync_members(project, ensure_users=ensure_users)
        return
    project.repo_status = core_models.RepoStatus.PENDING
    project.save(update_fields=["repo_status", "updated_at"])
    try:
        client = get_client()
        group = namespace_for(client, project)
        path = _slug(project.title, project.id)
        full_path = f"{group['full_path']}/{path}"
        # Adopt a repository left by an earlier attempt (e.g. a create that timed out).
        repo = client.get_project(full_path)
        if repo is None:
            try:
                repo = client.create_repo(
                    name=_repo_name(project.title), path=path,
                    description=(project.description or "")[:2000], visibility="private",
                    namespace_id=group["id"],
                )
            except Exception:
                repo = client.get_project(full_path)
                if repo is None:
                    raise
        project.gitlab_project_id = repo.id
        project.repo_url = repo.web_url
        project.repo_status = core_models.RepoStatus.READY
        project.save(update_fields=["gitlab_project_id", "repo_url", "repo_status", "updated_at"])
    except Exception:
        logger.exception("Failed to provision repository for project %s", project.id)
        project.repo_status = core_models.RepoStatus.FAILED
        project.save(update_fields=["repo_status", "updated_at"])
        return
    sync_members(project, ensure_users=ensure_users)


def _is_network_error(exc: Exception) -> bool:
    return isinstance(exc, GitLabError) and exc.status_code == 0


def sync_members(project: core_models.Project, ensure_users: bool = False) -> None:
    """Make the repository's direct members exactly match desired_access().

    ensure_users=False (request path): identities that already have a GitLab
    account are used as stored; only identities without one get an account.
    ensure_users=True (`gitlab_sync`): every account is re-checked and its
    blocked state corrected. A network error stops the sync at once; the next
    change or the next `gitlab_sync` run finishes the job.
    """
    if not project.gitlab_project_id or not is_configured():
        return
    try:
        client = get_client()
        current = client.list_members(project.gitlab_project_id)
        # A stored id is trusted on the request path; never let a stale link
        # (made by older code) change the bot's own membership.
        bot_id = client.current_user_id()
        want: dict[int, int] = {}
        levels = desired_access(project)
        for identity in Identity.objects.filter(id__in=levels):
            if identity.gitlab_user_id and not ensure_users:
                want[identity.gitlab_user_id] = levels[identity.id]
                continue
            user = ensure_gitlab_user(identity, client, raise_network=True)
            if user is not None:
                want[user.id] = levels[identity.id]
            elif identity.gitlab_user_id:
                # Transient GitLab trouble: keep the known account, never remove it.
                want[identity.gitlab_user_id] = levels[identity.id]
        want.pop(bot_id, None)
        for user_id, level in want.items():
            if current.get(user_id) != level:
                _member_call(client.set_member, project, user_id, level)
        plms_users = set(
            Identity.objects.filter(gitlab_user_id__in=list(current))
            .values_list("gitlab_user_id", flat=True)
        )
        for user_id in current:
            if user_id not in want and user_id in plms_users and user_id != bot_id:
                _member_call(client.remove_member, project, user_id)
    except Exception as e:
        if _is_network_error(e):
            logger.warning("GitLab unreachable; member sync for project %s stopped: %s", project.id, e)
        else:
            logger.exception("Failed to sync repository members for project %s", project.id)


def _member_call(fn, project, *args) -> None:
    try:
        fn(project.gitlab_project_id, *args)
    except Exception as e:
        if _is_network_error(e):
            raise
        logger.exception("GitLab member update %s%s failed for project %s", fn.__name__, args, project.id)


def archive_repo(project: core_models.Project) -> None:
    """Remove every PLMS person from the repository, then archive it (never raises)."""
    if not project.gitlab_project_id or not is_configured():
        return
    try:
        client = get_client()
        current = client.list_members(project.gitlab_project_id)
        plms_users = Identity.objects.filter(gitlab_user_id__in=list(current)).values_list("gitlab_user_id", flat=True)
        for user_id in set(plms_users) - {client.current_user_id()}:
            _member_call(client.remove_member, project, user_id)
        client.archive(project.gitlab_project_id)
    except Exception:
        logger.exception("Failed to archive GitLab repository for project %s", project.id)
