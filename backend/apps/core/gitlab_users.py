"""
GitLab accounts for PLMS identities.

PLMS is the identity source. Each PLMS user involved in a repository gets a
GitLab account linked to PLMS single sign-on (provider openid_connect,
extern_uid = PLMS identity id, which is the OIDC "sub"). Functions here never
raise: a GitLab outage must not break a PLMS action. `manage.py gitlab_sync`
repairs anything a failed call missed.
"""
import logging
import re
from datetime import date, timedelta
from typing import Optional

from django.utils import timezone

from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabClient, GitLabError, GitLabUser, get_client, is_configured

logger = logging.getLogger(__name__)

PROVIDER = "openid_connect"

# Usernames GitLab refuses (a PLMS email like admin@... would otherwise never sync).
RESERVED_USERNAMES = {"admin", "root", "support", "help", "api", "users", "groups", "projects", "dashboard", "explore"}


def is_identity_active(identity: Identity) -> bool:
    return bool(identity.is_active) and identity.account_status == "ACTIVE"


def _base_username(identity: Identity) -> str:
    base = re.sub(r"[^a-z0-9_.-]", "", identity.email.split("@")[0].lower())
    base = base.strip("._-")[:50]
    base = base or "user"
    return f"{base}-user" if base in RESERVED_USERNAMES else base


def _unique_username(client, base: str) -> str:
    candidate, n = base, 1
    while client.find_user_by_username(candidate) is not None:
        n += 1
        candidate = f"{base}{n}"
    return candidate


def _record(identity: Identity, status: str, error: str = "") -> None:
    identity.gitlab_sync_status = status
    identity.gitlab_last_error = error[:1000]
    identity.gitlab_last_synced_at = timezone.now()
    identity.save(update_fields=[
        "gitlab_user_id", "gitlab_username", "gitlab_extern_uid",
        "gitlab_sync_status", "gitlab_last_error", "gitlab_last_synced_at", "updated_at",
    ])


def ensure_gitlab_user(identity: Identity, client=None) -> Optional[GitLabUser]:
    """Find or create the identity's GitLab account, link SSO, match blocked state."""
    if not identity.email or not is_configured():
        return None
    try:
        client = client or get_client()
        sub = str(identity.id)
        user = client.find_user_by_id(identity.gitlab_user_id) if identity.gitlab_user_id else None
        linked = user is not None and identity.gitlab_extern_uid == sub
        if user is None:
            user = client.find_user_by_extern_uid(PROVIDER, sub)
            linked = user is not None  # SSO link already exists in GitLab
        if user is None:
            user = client.find_user_by_email(identity.email)
        if user is None:
            user = client.create_user(
                identity.email, _unique_username(client, _base_username(identity)),
                identity.name or identity.email.split("@")[0],
                provider=PROVIDER, extern_uid=sub,
            )
        elif not linked:
            client.link_identity(user.id, PROVIDER, sub)

        if is_identity_active(identity) and user.state == "blocked":
            client.unblock_user(user.id)
            user.state = "active"
        elif not is_identity_active(identity) and user.state == "active":
            client.block_user(user.id)
            user.state = "blocked"

        identity.gitlab_user_id = user.id
        identity.gitlab_username = user.username
        identity.gitlab_extern_uid = sub
        _record(identity, "synced")
        return user
    except Exception as e:  # never break the PLMS action
        logger.warning("GitLab user sync failed for identity %s: %s", identity.id, e)
        try:
            _record(identity, "failed", str(e))
        except Exception:
            logger.exception("Could not record GitLab sync failure for identity %s", identity.id)
        return None


def block_gitlab_user(identity: Identity) -> None:
    """Block the linked GitLab account and revoke its tokens (best effort)."""
    if not identity.gitlab_user_id or not is_configured():
        return
    try:
        client = get_client()
        client.block_user(identity.gitlab_user_id)
        client.revoke_all_personal_access_tokens(identity.gitlab_user_id)
    except Exception as e:
        logger.warning("Failed to block GitLab user for identity %s: %s", identity.id, e)


def create_gitlab_push_token(identity: Identity) -> Optional[str]:
    """Personal access token for git over HTTPS (shown once, 90 days)."""
    if not identity.gitlab_user_id or not is_configured():
        return None
    try:
        return get_client().create_personal_access_token(
            user_id=identity.gitlab_user_id,
            name=f"plms-push-token-{identity.id}",
            scopes=["read_repository", "write_repository"],
            expires_at=(date.today() + timedelta(days=90)).isoformat(),
        )
    except Exception as e:
        logger.error("Failed to create push token for identity %s: %s", identity.id, e)
        return None


def set_gitlab_web_password(identity: Identity) -> Optional[str]:
    """Set a random GitLab password (shown once) for git clients without SSO."""
    if not identity.gitlab_user_id or not is_configured():
        return None
    try:
        client = get_client()
        password = GitLabClient._generate_random_password(client, length=24)
        client.set_user_password(identity.gitlab_user_id, password)
        return password
    except Exception as e:
        logger.error("Failed to set GitLab password for identity %s: %s", identity.id, e)
        return None
