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

# GitLab accounts PLMS must never take over, whatever email they carry.
PROTECTED_USERNAMES = {"root", "plms-bot", "plms-service", "ghost", "support-bot", "alert-bot",
                       "visual-review-bot", "automation-bot", "security-bot", "admin-bot"}

# Accounts GitLab itself has switched off; PLMS never switches them back on.
BLOCKED_LIKE_STATES = {"blocked", "deactivated", "blocked_pending_approval", "ldap_blocked"}


# Special-use domains (RFC 6761/6762). GitLab service accounts live there
# (plms-bot@plms.invalid), so no PLMS account may register or be invited with one.
RESERVED_EMAIL_SUFFIXES = (".invalid", ".local", ".localhost", ".test")


def is_reserved_email(email: str) -> bool:
    domain = (email or "").rsplit("@", 1)[-1].strip().lower().rstrip(".")
    return any(f".{domain}".endswith(suffix) for suffix in RESERVED_EMAIL_SUFFIXES)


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


def _refuse_link(identity: Identity, refusal: str) -> None:
    """Drop a link to an account PLMS must never manage and record the conflict."""
    logger.warning("Refusing to link identity %s: %s", identity.id, refusal)
    identity.gitlab_user_id, identity.gitlab_username, identity.gitlab_extern_uid = None, "", ""
    _record(identity, "conflict", refusal)


def adoption_refusal(user: GitLabUser, sub: str) -> str:
    """Why an existing GitLab account must not be used for PLMS user `sub` ("" = safe)."""
    if user.is_admin:
        return f"GitLab account '{user.username}' is an instance admin"
    if user.bot:
        return f"GitLab account '{user.username}' is a bot"
    if user.username.lower() in PROTECTED_USERNAMES:
        return f"GitLab account '{user.username}' is reserved"
    for ident in user.identities:
        if ident.get("provider") == PROVIDER and str(ident.get("extern_uid")) != sub:
            return f"GitLab account '{user.username}' is already linked to another PLMS user"
    return ""


def ensure_gitlab_user(identity: Identity, client=None, *, raise_network: bool = False) -> Optional[GitLabUser]:
    """Find or create the identity's GitLab account, link SSO, match blocked state.

    Nothing is created or linked until the identity's email is verified, and an
    existing account found only by email is adopted only when it is a plain
    user not linked to someone else (never an admin, bot or service account).
    Never raises, except a network error when raise_network=True.
    """
    if not identity.email or not is_configured():
        return None
    if not identity.email_verified:
        if identity.gitlab_user_id and not is_identity_active(identity):
            block_gitlab_user(identity)
            if identity.gitlab_user_id is None:
                return None  # the link was refused (admin/bot) and recorded as a conflict
        _record(identity, "pending_verification", "Email not verified; no GitLab account until it is.")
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
        # Checked however the account was found, so a link made before this
        # check existed (e.g. to plms-bot) stops working too.
        refusal = adoption_refusal(user, sub) if user is not None else ""
        if refusal:
            _refuse_link(identity, refusal)
            return None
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
        elif not is_identity_active(identity) and user.state in ("active", "deactivated"):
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
        if raise_network and isinstance(e, GitLabError) and e.status_code == 0:
            raise  # caller (a member sync) stops instead of waiting on every identity
        return None


def block_gitlab_user(identity: Identity) -> bool:
    """Block the linked GitLab account and revoke its tokens.

    True when the account is blocked or there is nothing to block (no linked
    account, GitLab not configured, account already gone); False if GitLab
    could not be reached or refused. A link to an admin, bot or someone else's
    account is never blocked: the link is dropped and recorded as a conflict
    (True). Never raises.
    """
    if not identity.gitlab_user_id or not is_configured():
        return True
    try:
        client = get_client()
        user = client.find_user_by_id(identity.gitlab_user_id)
        if user is None:
            return True
        refusal = adoption_refusal(user, str(identity.id))
        if refusal:
            _refuse_link(identity, refusal)
            return True
        client.block_user(identity.gitlab_user_id)
        client.revoke_all_personal_access_tokens(identity.gitlab_user_id)
        return True
    except Exception as e:
        if isinstance(e, GitLabError) and e.status_code == 404:
            return True
        logger.warning("Failed to block GitLab user for identity %s: %s", identity.id, e)
        return False


def linked_account_problem(identity: Identity) -> Optional[tuple[int, str]]:
    """(HTTP status, message) when the identity must not get credentials for its
    linked GitLab account; None when it may."""
    if not identity.email_verified:
        return 403, "Verify your email address before using GitLab."
    if not is_configured():
        return 503, "GitLab is not configured."
    try:
        user = get_client().find_user_by_id(identity.gitlab_user_id)
    except Exception as e:
        logger.warning("GitLab lookup failed for identity %s: %s", identity.id, e)
        return 503, "GitLab is unavailable, try again later."
    if user is None:
        return 400, "No GitLab account linked. Contact your administrator."
    refusal = adoption_refusal(user, str(identity.id))
    if refusal:
        logger.warning("Refusing GitLab credentials for identity %s: %s", identity.id, refusal)
        return 403, "This GitLab account cannot be managed from PLMS."
    return None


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
