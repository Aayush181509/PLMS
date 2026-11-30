"""
GitLab user synchronization for PLMS identities.

This module handles the automatic creation and lifecycle management of GitLab
accounts for PLMS users. PLMS is the single source of identity; GitLab accounts
are created/updated/blocked based on PLMS identity state.

All GitLab operations are written to an outbox table in the same DB transaction
as the PLMS change, then processed asynchronously by a worker with retry and
exponential backoff. GitLab outages never block PLMS operations.
"""

import logging
import re
from typing import Optional

from django.db import transaction
from django.utils import timezone

from apps.auth.models import Identity
from apps.core.models import GitLabOutbox, GitLabOutboxEvent
from apps.core.gitlab_client import get_client, is_configured, GitLabError, GitLabUser

logger = logging.getLogger(__name__)

# Username validation: GitLab allows lowercase letters, digits, underscores, dots, hyphens
# Must start with letter or digit, 1-255 chars
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,254}$")


def _sanitize_username(base: str) -> str:
    """Sanitize a string to be a valid GitLab username."""
    base = base.lower()
    # Replace invalid chars with underscore
    base = re.sub(r"[^a-z0-9_.-]", "_", base)
    # Ensure starts with alphanumeric
    if base and not base[0].isalnum():
        base = "u" + base
    # Truncate
    return base[:60] or "user"


def _ensure_unique_username(client, base_username: str) -> str:
    """Ensure username is unique by appending numeric suffix if needed."""
    username = base_username
    suffix = 1
    while True:
        existing = client.find_user_by_username(username)
        if existing is None:
            return username
        suffix += 1
        username = f"{base_username}{suffix}"
        if len(username) > 60:
            # Truncate base to make room for suffix
            base_username = base_username[:60 - len(str(suffix))]
            username = f"{base_username}{suffix}"


def _extern_uid_for_identity(identity: Identity) -> str:
    """Return the extern_uid GitLab will use for this identity (OIDC sub).
    
    Must match the omniauth provider name exactly. The omniauth provider in
    docker-compose.gitlab.yml is named 'openid_connect', so the extern_uid
    format is 'openid_connect:{sub}' where sub is the OIDC subject (identity.id).
    """
    return f"openid_connect:{identity.id}"


def _enqueue_gitlab_event(event_type: GitLabOutboxEvent, payload: dict) -> None:
    """Enqueue a GitLab provisioning event in the outbox table.
    
    This is called within the same DB transaction as the PLMS change.
    """
    GitLabOutbox.objects.create(
        event_type=event_type,
        payload=payload,
    )


def _enqueue_create_user(identity: Identity) -> None:
    """Enqueue a create_user event for the identity."""
    _enqueue_gitlab_event(GitLabOutboxEvent.CREATE_USER, {
        "identity_id": str(identity.id),
        "email": identity.email,
        "username": _sanitize_username(identity.email.split("@")[0]),
        "name": identity.name or identity.email.split("@")[0],
        "extern_uid": _extern_uid_for_identity(identity),
    })


def _enqueue_update_user(identity: Identity, changed_fields: set) -> None:
    """Enqueue an update_user event for the identity."""
    if not identity.gitlab_user_id:
        return
    
    payload = {"user_id": identity.gitlab_user_id}
    if "name" in changed_fields:
        payload["name"] = identity.name
    if "email" in changed_fields:
        payload["email"] = identity.email
    if "gitlab_username" in changed_fields:
        payload["username"] = identity.gitlab_username
    
    if len(payload) > 1:  # More than just user_id
        GitLabOutbox.objects.create(
            event_type=GitLabOutboxEvent.UPDATE_USER,
            payload=payload,
        )


def _enqueue_block_user(identity: Identity) -> None:
    """Enqueue a block_user event for the identity."""
    if not identity.gitlab_user_id:
        return
    
    GitLabOutbox.objects.create(
        event_type=GitLabOutboxEvent.BLOCK_USER,
        payload={"user_id": identity.gitlab_user_id},
    )


def _enqueue_unblock_user(identity: Identity) -> None:
    """Enqueue an unblock_user event for the identity."""
    if not identity.gitlab_user_id:
        return
    
    GitLabOutbox.objects.create(
        event_type=GitLabOutboxEvent.UNBLOCK_USER,
        payload={"user_id": identity.gitlab_user_id},
    )


def _enqueue_update_membership(identity: Identity, project_id: int, access_level: int) -> None:
    """Enqueue an update_membership event."""
    if not identity.gitlab_user_id:
        return
    
    GitLabOutbox.objects.create(
        event_type=GitLabOutboxEvent.UPDATE_MEMBERSHIP,
        payload={
            "project_id": project_id,
            "user_id": identity.gitlab_user_id,
            "access_level": access_level,
        },
    )


def _enqueue_create_repo(project_id: str, name: str, path: str, description: str = "", visibility: str = "private") -> None:
    """Enqueue a create_repo event."""
    GitLabOutbox.objects.create(
        event_type=GitLabOutboxEvent.CREATE_REPO,
        payload={
            "name": name,
            "path": path,
            "description": description,
            "visibility": visibility,
        },
    )


def _enqueue_update_repo(project_id: int, **updates) -> None:
    """Enqueue an update_repo event."""
    GitLabOutbox.objects.create(
        event_type=GitLabOutboxEvent.UPDATE_REPO,
        payload={"project_id": project_id, **updates},
    )


def _enqueue_archive_repo(project_id: int) -> None:
    """Enqueue an archive_repo event."""
    GitLabOutbox.objects.create(
        event_type=GitLabOutboxEvent.ARCHIVE_REPO,
        payload={"project_id": project_id},
    )


def _find_user_by_extern_uid_or_email(client, identity: Identity):
    """Find GitLab user by extern_uid (OIDC sub) first, then by email."""
    extern_uid = _extern_uid_for_identity(identity)

    # 1. Try lookup by extern_uid (stored in gitlab_extern_uid)
    if identity.gitlab_extern_uid:
        try:
            user = client.find_user_by_id(identity.gitlab_user_id) if identity.gitlab_user_id else None
            if user and getattr(user, "extern_uid", None) == extern_uid:
                return user
        except GitLabError:
            pass

    # 2. Try lookup by stored gitlab_user_id
    if identity.gitlab_user_id:
        try:
            user = client.find_user_by_id(identity.gitlab_user_id)
            if user and user.email.lower() == identity.email.lower():
                return user
        except GitLabError as e:
            logger.warning("Failed to fetch GitLab user %s: %s", identity.gitlab_user_id, e)

    # 3. Try lookup by email (fallback)
    try:
        user = client.find_user_by_email(identity.email)
        if user:
            return user
    except GitLabError as e:
        logger.warning("Failed to fetch GitLab user by email %s: %s", identity.email, e)

    return None


def ensure_gitlab_user(identity: Identity) -> Optional[GitLabUser]:
    """
    Ensure a GitLab user exists for the given PLMS identity.

    Idempotent: looks up by extern_uid (OIDC sub), then by email, creates if needed.
    Updates identity.gitlab_user_id, identity.gitlab_username, identity.gitlab_extern_uid on success.
    Never raises; failures are logged and sync status updated.
    """
    if not identity.email:
        logger.warning("Cannot ensure GitLab user for identity %s: no email", identity.id)
        return None
    if not is_configured():
        return None

    client = get_client()
    if client is None:
        logger.debug("GitLab client not available, skipping sync")
        return None

    # Check if we should even try (GitLab outage must not block PLMS)
    try:
        user = _find_user_by_extern_uid_or_email(client, identity)
    except GitLabError as e:
        logger.warning("GitLab unavailable, skipping user sync for identity %s: %s", identity.id, e)
        return None

    if user:
        # Found existing user - link and sync state
        if identity.gitlab_user_id != user.id:
            identity.gitlab_user_id = user.id
            identity.gitlab_username = user.username
            identity.gitlab_extern_uid = _extern_uid_for_identity(identity)
            identity.save(update_fields=["gitlab_user_id", "gitlab_username", "gitlab_extern_uid", "updated_at"])
            logger.info("Linked GitLab user %s (id=%d) to identity %s", user.username, user.id, identity.id)
        elif identity.gitlab_username != user.username:
            identity.gitlab_username = user.username
            identity.save(update_fields=["gitlab_username", "updated_at"])
        _sync_user_state(client, identity, user)
        return user

    # Create new user
    return _create_gitlab_user(client, identity)


def _create_gitlab_user(client, identity: Identity) -> Optional[GitLabUser]:
    """Create a new GitLab user for the identity."""
    base_username = _sanitize_username(identity.email.split("@")[0])
    if identity.name:
        name_username = _sanitize_username(identity.name.replace(" ", "."))
        if name_username != base_username:
            base_username = name_username

    username = _ensure_unique_username(client, base_username)

    try:
        user = client.create_user(
            email=identity.email,
            username=username,
            name=identity.name or identity.email.split("@")[0],
        )
        identity.gitlab_user_id = user.id
        identity.gitlab_username = user.username
        identity.gitlab_extern_uid = _extern_uid_for_identity(identity)
        identity.save(update_fields=["gitlab_user_id", "gitlab_username", "gitlab_extern_uid", "updated_at"])
        logger.info("Created GitLab user %s (id=%d) for identity %s", user.username, user.id, identity.id)
        return user
    except Exception as e:
        logger.error("Failed to create GitLab user for identity %s: %s", identity.id, e)
        return None


def _sync_user_state(client, identity: Identity, user: GitLabUser) -> None:
    """Sync GitLab user blocked state with PLMS identity status."""
    try:
        should_be_active = (
            identity.account_status == "ACTIVE"
            and identity.is_active
        )

        if user.state == "blocked" and should_be_active:
            client.unblock_user(user.id)
            logger.info("Unblocked GitLab user %s for identity %s", user.username, identity.id)
        elif user.state == "active" and not should_be_active:
            client.block_user(user.id)
            logger.info("Blocked GitLab user %s for identity %s", user.username, identity.id)
    except Exception as e:
        logger.warning("Failed to sync user state for GitLab user %s: %s", user.username, e)


def activate_gitlab_user(identity: Identity) -> None:
    """
    Called when PLMS identity is activated (account_status=ACTIVE, is_active=True).

    Ensures GitLab user exists and is unblocked. Uses outbox for reliability.
    """
    # Try immediate sync first (best effort)
    ensure_gitlab_user(identity)
    
    # Also enqueue to outbox for reliable processing
    _enqueue_gitlab_event(GitLabOutboxEvent.CREATE_USER, {
        "identity_id": str(identity.id),
        "email": identity.email,
        "username": _sanitize_username(identity.email.split("@")[0]),
        "name": identity.name or identity.email.split("@")[0],
        "extern_uid": _extern_uid_for_identity(identity),
    })


def deactivate_gitlab_user(identity: Identity) -> None:
    """
    Called when PLMS identity is deactivated/deleted.

    Blocks GitLab user and revokes PATs. Uses outbox for reliability.
    """
    if not identity.gitlab_user_id:
        return

    # Try immediate sync first (best effort) - block user
    client = get_client()
    if client is not None:
        try:
            client.block_user(identity.gitlab_user_id)
            logger.info("Blocked GitLab user %s for deactivated identity %s", identity.gitlab_username, identity.id)
        except Exception as e:
            logger.warning("Failed to block GitLab user for identity %s: %s", identity.id, e)
    
    # Revoke PATs (best effort)
    try:
        client.revoke_all_personal_access_tokens(identity.gitlab_user_id)
        logger.info("Revoked all PATs for GitLab user %s (identity %s)", identity.gitlab_username, identity.id)
    except Exception as e:
        logger.warning("Failed to revoke PATs for identity %s: %s", identity.id, e)

    # Also enqueue to outbox for reliable processing
    _enqueue_gitlab_event(GitLabOutboxEvent.BLOCK_USER, {
        "user_id": identity.gitlab_user_id,
    })


def reactivate_gitlab_user(identity: Identity) -> None:
    """
    Called when PLMS identity is reactivated from deactivated state.

    Unblocks GitLab user. Uses outbox for reliability.
    """
    if not identity.gitlab_user_id:
        return

    # Try immediate sync first (best effort)
    client = get_client()
    if client is not None:
        try:
            client.unblock_user(identity.gitlab_user_id)
            logger.info("Unblocked GitLab user %s for reactivated identity %s", identity.gitlab_username, identity.id)
        except Exception as e:
            logger.warning("Failed to unblock GitLab user for identity %s: %s", identity.id, e)

    # Also enqueue to outbox for reliable processing
    _enqueue_gitlab_event(GitLabOutboxEvent.UNBLOCK_USER, {
        "user_id": identity.gitlab_user_id,
    })


def delete_gitlab_user(identity: Identity) -> None:
    """
    Called when PLMS identity is deleted (not just deactivated).

    Blocks GitLab user (deletion in GitLab is permanent and not recommended).
    Uses outbox for reliability.
    """
    _enqueue_gitlab_event(GitLabOutboxEvent.BLOCK_USER, {
        "user_id": identity.gitlab_user_id,
    })


def create_gitlab_push_token(identity: Identity) -> Optional[str]:
    """
    Create a personal access token for Git push operations.

    Returns the token value ONCE (never stored). Returns None on failure.
    Scopes: read_repository, write_repository. Expires in 90 days.
    """
    if not identity.gitlab_user_id:
        logger.warning("Cannot create push token for identity %s: no GitLab user linked", identity.id)
        return None

    client = get_client()
    if client is None:
        return None

    from datetime import datetime, timedelta
    expires_at = (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d")

    try:
        token = client.create_personal_access_token(
            user_id=identity.gitlab_user_id,
            name=f"plms-push-token-{identity.id}",
            scopes=["read_repository", "write_repository"],
            expires_at=expires_at,
        )
        logger.info("Created Git push token for identity %s (GitLab user %s)", identity.id, identity.gitlab_username)
        return token
    except Exception as e:
        logger.error("Failed to create push token for identity %s: %s", identity.id, e)
        return None


def set_gitlab_web_password(identity: Identity) -> Optional[str]:
    """
    Set a new random GitLab web password for the user.

    Returns the password ONCE (never stored). Returns None on failure.
    """
    if not identity.gitlab_user_id:
        logger.warning("Cannot set web password for identity %s: no GitLab user linked", identity.id)
        return None

    client = get_client()
    if client is None:
        return None

    from apps.core.gitlab_client import GitLabClient
    password = GitLabClient._generate_random_password(GitLabClient(), length=24)

    try:
        client.set_user_password(identity.gitlab_user_id, password)
        logger.info("Set new GitLab web password for identity %s (GitLab user %s)", identity.id, identity.gitlab_username)
        return password
    except Exception as e:
        logger.error("Failed to set web password for identity %s: %s", identity.id, e)
        return None


def sync_gitlab_user_on_identity_change(identity: Identity, changed_fields: set = None) -> None:
    """
    Sync GitLab user state when PLMS identity changes.

    Called after identity fields change. `changed_fields` can be used to
    optimize (e.g., only sync state on account_status/is_active changes).

    Failures are logged but never raised (won't break PLMS action).
    """
    if not identity.gitlab_user_id or not is_configured():
        return

    # Enqueue update events for changed fields
    if changed_fields and changed_fields & {"name", "email", "gitlab_username"}:
        _enqueue_update_user(identity, changed_fields)

    # Always sync blocked state on account_status/is_active changes
    if changed_fields is None or changed_fields & {"account_status", "is_active"}:
        client = get_client()
        if client is None:
            return
        try:
            user = client.find_user_by_id(identity.gitlab_user_id)
            if user:
                _sync_user_state(client, identity, user)
        except Exception as e:
            logger.warning("Failed to sync GitLab user for identity %s: %s", identity.id, e)


def block_gitlab_user_on_deletion(identity: Identity) -> None:
    """
    Block GitLab user when PLMS identity is deleted/deactivated.

    Called before identity deletion. Failures are logged but never raised.
    """
    if not identity.gitlab_user_id or not is_configured():
        return

    # Try immediate sync first (best effort)
    client = get_client()
    if client is None:
        return
    try:
        client.block_user(identity.gitlab_user_id)
        logger.info("Blocked GitLab user %s for deleted identity %s", identity.gitlab_username, identity.id)
    except Exception as e:
        logger.warning("Failed to block GitLab user for identity %s: %s", identity.id, e)
    
    # Also enqueue to outbox for reliable processing
    _enqueue_gitlab_event(GitLabOutboxEvent.BLOCK_USER, {
        "user_id": identity.gitlab_user_id,
    })