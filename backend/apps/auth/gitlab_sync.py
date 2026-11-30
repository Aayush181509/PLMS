"""
GitLab user synchronization for PLMS identity creation.

This module provides a unified sync_identity() function that ensures a GitLab
user exists for a PLMS identity. It uses the admin token for user management
operations and is called from all identity-creation paths.

Failures are logged but never raised — PLMS account creation must not depend
on GitLab availability.
"""

import logging
from typing import Optional

from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabClient, GitLabError, GitLabUser
from django.conf import settings

logger = logging.getLogger(__name__)


def _get_admin_client() -> Optional[GitLabClient]:
    """Get a GitLabClient configured with the sync token.

    Returns None if sync token is not configured or sync is disabled.
    """
    if not settings.GITLAB_SYNC_ENABLED:
        logger.debug("GitLab sync disabled via GITLAB_SYNC_ENABLED")
        return None

    token = getattr(settings, "GITLAB_SYNC_TOKEN", "")
    if not token:
        logger.warning("GitLab sync skipped: GITLAB_SYNC_TOKEN not configured")
        return None

    client = GitLabClient()
    # Token is already set in GitLabClient.__init__ from GITLAB_SYNC_TOKEN
    return client


def _sanitize_username(base: str) -> str:
    """Sanitize a string to be a valid GitLab username.

    GitLab usernames: lowercase letters, digits, underscores, dots, hyphens
    Must start with letter or digit, 1-255 chars
    """
    import re
    base = base.lower()
    base = re.sub(r"[^a-z0-9_.-]", "_", base)
    if base and not base[0].isalnum():
        base = "u" + base
    return base[:60] or "user"


def _ensure_unique_username(client: GitLabClient, base_username: str) -> str:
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
            base_username = base_username[:60 - len(str(suffix))]
            username = f"{base_username}{suffix}"


def _find_existing_user(client: GitLabClient, identity: Identity) -> Optional[GitLabUser]:
    """Try to find an existing GitLab user by stored ID or email."""
    # 1. Try by stored gitlab_user_id
    if identity.gitlab_user_id:
        try:
            user = client.find_user_by_id(identity.gitlab_user_id)
            if user and user.email.lower() == identity.email.lower():
                return user
            elif user:
                logger.warning(
                    "GitLab user %s email mismatch (PLMS: %s, GitLab: %s)",
                    identity.gitlab_user_id, identity.email, user.email
                )
        except GitLabError as e:
            logger.warning("Failed to fetch GitLab user %s: %s", identity.gitlab_user_id, e)

    # 2. Try by email
    try:
        user = client.find_user_by_email(identity.email)
        if user:
            return user
    except GitLabError as e:
        logger.warning("Failed to fetch GitLab user by email %s: %s", identity.email, e)

    return None


def _create_gitlab_user(client: GitLabClient, identity: Identity) -> Optional[GitLabUser]:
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
        logger.info("Created GitLab user %s (id=%d) for identity %s", user.username, user.id, identity.id)
        return user
    except GitLabError as e:
        logger.error("Failed to create GitLab user for identity %s: %s", identity.id, e)
        return None


def _sync_user_state(client: GitLabClient, identity: Identity, user: GitLabUser) -> None:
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
    except GitLabError as e:
        logger.warning("Failed to sync user state for GitLab user %s: %s", user.username, e)


def sync_identity(identity: Identity) -> bool:
    """
    Ensure a GitLab user exists for the given PLMS identity.

    Idempotent: looks up by email first, then by gitlab_user_id, creates if needed.
    Updates identity.gitlab_user_id and identity.gitlab_username on success.

    Returns True on success, False on failure (logged, not raised).
    Safe to call multiple times for the same identity.
    """
    if not identity.email:
        logger.warning("Cannot sync GitLab user for identity %s: no email", identity.id)
        return False

    client = _get_admin_client()
    if client is None:
        return False

    # Try to find existing user
    user = _find_existing_user(client, identity)
    if user:
        # Link if not already linked
        if identity.gitlab_user_id != user.id:
            identity.gitlab_user_id = user.id
            identity.gitlab_username = user.username
            identity.save(update_fields=["gitlab_user_id", "gitlab_username", "updated_at"])
            logger.info("Linked existing GitLab user %s (id=%d) to identity %s", user.username, user.id, identity.id)
        elif identity.gitlab_username != user.username:
            identity.gitlab_username = user.username
            identity.save(update_fields=["gitlab_username", "updated_at"])

        _sync_user_state(client, identity, user)
        return True

    # Create new user
    user = _create_gitlab_user(client, identity)
    if user:
        identity.gitlab_user_id = user.id
        identity.gitlab_username = user.username
        identity.save(update_fields=["gitlab_user_id", "gitlab_username", "updated_at"])
        return True

    return False