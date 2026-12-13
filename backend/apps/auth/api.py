from datetime import timedelta
import hashlib
import logging
import secrets as _secrets  # renamed to avoid shadowing

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from ninja import Router, Body
from ninja.errors import HttpError

from apps.auth.audit import log_security_event
from apps.auth.auth import BearerAuth
from apps.auth.email import send_invite_email
from apps.auth.models import Credential, Identity, RefreshToken, Session
from apps.core.gitlab_users import block_gitlab_user, ensure_gitlab_user, is_reserved_email
from apps.core.models import Organization
from apps.core.signals import schedule_identity_resync
from apps.auth.permissions import get_effective_permissions
from apps.auth.ratelimit import dual_ratelimit, ratelimit
from apps.auth.roles import require_role
from apps.auth.schemas import (
    ChangePasswordIn,
    InviteAcceptIn,
    InviteBatchIn,
    InviteBatchResultOut,
    InviteIn,
    LoginIn,
    PasswordResetConfirmIn,
    PasswordResetRequestIn,
    RefreshIn,
    RegisterIn,
    ResendInviteIn,
    SetPasswordIn,
    TokenOut,
    UpdateProfileIn,
    UserListOut,
    UserProfileOut,
)
from apps.auth.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
    refresh_token_expiry,
    session_expiry,
)

try:
    from apps.oidc.views import (
        _issue_idp_session,
        _set_idp_cookie,
        _clear_idp_cookie,
        _revoke_idp_sessions_for_session,
        _revoke_idp_sessions_for_identity,
    )
except Exception:  # pragma: no cover
    _issue_idp_session = None
    _set_idp_cookie = None
    _clear_idp_cookie = None
    _revoke_idp_sessions_for_session = None
    _revoke_idp_sessions_for_identity = None

logger = logging.getLogger(__name__)

router = Router(tags=["auth"])

REFRESH_COOKIE_KEY = "plms_refresh_token"


def _client_ip(request):
    remote = request.META.get("REMOTE_ADDR", "0.0.0.0")
    trusted = getattr(settings, "TRUSTED_PROXIES", [])
    if remote in trusted:
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.META.get("HTTP_X_REAL_IP")
        if xri:
            return xri.strip()
    return remote


def _validate_password(password: str, identity=None):
    try:
        validate_password(password, user=identity)
    except ValidationError as e:
        raise HttpError(400, " ".join(e.messages))


def _set_refresh_cookie(response, raw_refresh_token: str):
    """Attach the refresh token as an httpOnly, Secure, SameSite cookie."""
    response.set_cookie(
        REFRESH_COOKIE_KEY,
        raw_refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="Strict",
        max_age=settings.REFRESH_TOKEN_TTL_DAYS * 86400,
        path="/api/auth",
    )
    return response


def _clear_refresh_cookie(response):
    """Delete the refresh cookie."""
    response.delete_cookie(
        REFRESH_COOKIE_KEY,
        path="/api/auth",
    )
    return response


def _get_refresh_token_from_cookie(request) -> str | None:
    """Read the refresh token from the cookie."""
    return request.COOKIES.get(REFRESH_COOKIE_KEY)


def _issue_tokens(identity: Identity, session: Session) -> dict:
    access_token, expires_in = create_access_token(identity, session.id)
    raw_refresh = generate_refresh_token()
    RefreshToken.objects.create(
        session=session,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=refresh_token_expiry(),
    )
    return {"accessToken": access_token, "refreshToken": raw_refresh, "expiresIn": expires_in}


def _create_session(identity: Identity, request) -> Session:
    active = Session.objects.filter(identity=identity, revoked_at__isnull=True).order_by("last_used_at")
    if active.count() >= settings.MAX_SESSIONS_PER_IDENTITY:
        oldest = active.first()
        oldest.revoked_at = timezone.now()
        oldest.revoke_reason = "EVICTED"
        oldest.save(update_fields=["revoked_at", "revoke_reason"])

    return Session.objects.create(
        identity=identity,
        created_ip=_client_ip(request),
        user_agent=request.META.get("HTTP_USER_AGENT", ""),
        expires_at=session_expiry(),
    )


def _invite_expiry():
    """Return the datetime when an invite token expires."""
    return timezone.now() + timedelta(hours=settings.INVITE_TOKEN_EXPIRY_HOURS)


# ---------------------------------------------------------------------------
# Public endpoints
# ---------------------------------------------------------------------------


@router.get("/csrf")
@ensure_csrf_cookie
def csrf(request):
    """Set the `csrftoken` cookie.

    The state-changing auth endpoints are wrapped in @csrf_protect, so browser
    clients must fetch this once and echo the cookie value back in the
    X-CSRFToken header on unsafe requests.
    """
    return JsonResponse({"ok": True})


@router.post("/register", response=TokenOut)
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_REGISTER}/m")
@csrf_protect
def register(request, payload: RegisterIn):
    # P5: Force role to student — self-registration cannot create privileged accounts
    restricted_roles = {"admin", "organization"}
    if payload.role in restricted_roles:
        raise HttpError(403, "Self-registration is not allowed for this role. Use the invite flow.")
    if is_reserved_email(payload.email):
        raise HttpError(422, "This email domain cannot be used.")

    if Identity.objects.filter(email__iexact=payload.email).exists():
        raise HttpError(409, "An account with this email already exists.")

    _validate_password(payload.password)

    with transaction.atomic():
        identity = Identity.objects.create(
            email=payload.email.lower(),
            name=payload.name or "",
            role="student",
            org_id=payload.orgId,
            email_verified=False,
        )
        Credential.objects.create(
            identity=identity,
            credential_type="PASSWORD",
            secret_hash=make_password(payload.password),
        )
        session = _create_session(identity, request)
        tokens = _issue_tokens(identity, session)

    # Sync GitLab user (non-blocking)
    ensure_gitlab_user(identity)

    resp = JsonResponse({"accessToken": tokens["accessToken"], "expiresIn": tokens["expiresIn"]})
    _set_refresh_cookie(resp, tokens["refreshToken"])
    if _issue_idp_session is not None:
        _revoke_idp_sessions_for_identity(identity)
        raw_idp = _issue_idp_session(identity, session, request)
        _set_idp_cookie(resp, raw_idp)
    return resp


@router.post("/login", response=TokenOut)
@dual_ratelimit(
    primary_key="ip",
    primary_rate=f"{settings.RATE_LIMIT_LOGIN_IP}/m",
    secondary_key=lambda req, body: body.get("email", ""),
    secondary_rate=f"{settings.RATE_LIMIT_LOGIN_ACCOUNT}/m",
)
@csrf_protect
def login(request, payload: LoginIn):
    identity = Identity.objects.filter(email__iexact=payload.email).first()

    credential = None
    if identity is not None:
        credential = Credential.objects.filter(
            identity=identity, credential_type="PASSWORD", is_active=True
        ).first()

    stored_hash = credential.secret_hash if credential else make_password("dummy-password-for-timing")
    password_ok = check_password(payload.password, stored_hash)

    if identity is None or credential is None or not password_ok:
        if identity is not None:
            _register_failed_login(identity)
            log_security_event("login_failed", identity=identity, ip_address=_client_ip(request))
        raise HttpError(401, "Invalid email or password.")

    if identity.account_locked_until and identity.account_locked_until <= timezone.now():
        identity.account_status = "ACTIVE"
        identity.failed_login_attempts = 0
        identity.account_locked_until = None

    if identity.account_status == "LOCKED":
        raise HttpError(423, "Account is temporarily locked. Try again later.")
    if identity.account_status in ("SUSPENDED", "DEACTIVATED"):
        raise HttpError(403, "Account is not active.")
    if not identity.is_active:
        raise HttpError(
            403,
            "Your account is awaiting activation. Please check your email for the invitation link to set your password.",
        )

    identity.failed_login_attempts = 0
    identity.last_login_at = timezone.now()
    identity.last_login_ip = _client_ip(request)
    identity.save(update_fields=[
        "failed_login_attempts", "last_login_at", "last_login_ip",
        "account_status", "account_locked_until",
    ])

    session = _create_session(identity, request)
    log_security_event("login_success", identity=identity, ip_address=_client_ip(request))
    tokens = _issue_tokens(identity, session)
    resp = JsonResponse({"accessToken": tokens["accessToken"], "expiresIn": tokens["expiresIn"]})
    _set_refresh_cookie(resp, tokens["refreshToken"])
    if _issue_idp_session is not None:
        _revoke_idp_sessions_for_identity(identity)
        raw_idp = _issue_idp_session(identity, session, request)
        _set_idp_cookie(resp, raw_idp)
    return resp


def _register_failed_login(identity: Identity):
    identity.failed_login_attempts += 1
    if identity.failed_login_attempts >= settings.LOCKOUT_MAX_ATTEMPTS:
        identity.account_status = "LOCKED"
        identity.account_locked_until = timezone.now() + timedelta(minutes=settings.LOCKOUT_DURATION_MINUTES)
        log_security_event("login_locked", identity=identity, metadata={"attempts": identity.failed_login_attempts})
    identity.save(update_fields=["failed_login_attempts", "account_status", "account_locked_until"])


@router.post("/refresh", response=TokenOut)
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_REFRESH}/m")
@csrf_protect
def refresh(request, payload: RefreshIn):
    # Read refresh token from cookie first, fall back to body for backwards compat
    raw_token = _get_refresh_token_from_cookie(request) or payload.refreshToken
    if not raw_token:
        raise HttpError(401, "No refresh token provided.")

    token_hash = hash_refresh_token(raw_token)

    # Concurrent refreshes carrying the same token must not both rotate it:
    # without a row lock, two simultaneous requests both pass the "not yet
    # replaced" check, double-rotate, and the straggler can trigger the
    # reuse path (revoking the whole session) once outside the grace window.
    # Locking the row serializes them: the second caller sees replaced_by set
    # and gets a 409 (within grace) that the frontend retries with the fresh cookie.
    reuse_outcome = None  # set to True only when reuse outside the grace window is detected

    with transaction.atomic():
        row = (
            RefreshToken.objects.select_related("session", "session__identity")
            .select_for_update()
            .filter(token_hash=token_hash)
            .first()
        )

        if row is None:
            raise HttpError(401, "Invalid refresh token.")

        session = row.session
        identity = session.identity

        if row.revoked_at is not None or row.expires_at <= timezone.now() or not session.is_active:
            raise HttpError(401, "Refresh token is no longer valid.")

        if row.replaced_by_id is not None:
            grace = timedelta(seconds=settings.REFRESH_ROTATION_GRACE_SECONDS)
            if row.replaced_at and (timezone.now() - row.replaced_at) <= grace:
                raise HttpError(409, "This refresh token was already used. Retry with the latest refresh token.")
            reuse_outcome = True
        else:
            access_token, expires_in = create_access_token(identity, session.id)
            raw_refresh = generate_refresh_token()
            new_row = RefreshToken.objects.create(
                session=session,
                token_hash=hash_refresh_token(raw_refresh),
                expires_at=refresh_token_expiry(),
            )
            row.replaced_by = new_row
            row.replaced_at = timezone.now()
            row.save(update_fields=["replaced_by", "replaced_at"])
            session.last_used_at = timezone.now()
            session.save(update_fields=["last_used_at"])

    # Reuse outside the grace window: revoke the session. Done after the atomic
    # block exits so the revocation commits (an exception inside the block would
    # roll it back), then raise the 401.
    if reuse_outcome:
        session.revoked_at = timezone.now()
        session.revoke_reason = "REUSE_DETECTED"
        session.save(update_fields=["revoked_at", "revoke_reason"])
        if _revoke_idp_sessions_for_session is not None:
            _revoke_idp_sessions_for_session(session)
        log_security_event(
            "refresh_reuse_detected",
            identity=session.identity,
            ip_address=_client_ip(request),
            metadata={"session_id": str(session.id)},
        )
        raise HttpError(401, "Refresh token reuse detected — session revoked.")

    resp = JsonResponse({"accessToken": access_token, "expiresIn": expires_in})
    _set_refresh_cookie(resp, raw_refresh)
    return resp


@router.post("/logout")
@ratelimit(key="ip", rate="10/m")
@csrf_protect
def logout(request, payload: RefreshIn):
    # Read from cookie first, fall back to body
    raw_token = _get_refresh_token_from_cookie(request) or payload.refreshToken
    gitlab_signout_url = None
    if raw_token:
        token_hash = hash_refresh_token(raw_token)
        row = RefreshToken.objects.select_related("session", "session__identity").filter(token_hash=token_hash).first()
        if row:
            identity = row.session.identity
            row.session.revoked_at = timezone.now()
            row.session.revoke_reason = "LOGOUT"
            row.session.save(update_fields=["revoked_at", "revoke_reason"])
            if _revoke_idp_sessions_for_session is not None:
                _revoke_idp_sessions_for_session(row.session)
            log_security_event(
                "logout",
                identity=identity,
                ip_address=_client_ip(request),
                metadata={"session_id": str(row.session.id)},
            )
            # Build GitLab sign-out URL for redirect
            from django.conf import settings
            gitlab_public_url = (settings.GITLAB_PUBLIC_URL or settings.GITLAB_URL or "http://localhost:8929").rstrip("/")
            gitlab_signout_url = f"{gitlab_public_url}/users/sign_out"

    resp = JsonResponse({"success": True, "gitlabSignoutUrl": gitlab_signout_url})
    _clear_refresh_cookie(resp)
    if _clear_idp_cookie is not None:
        _clear_idp_cookie(resp)
    return resp


@router.post("/logout-all", auth=BearerAuth())
@csrf_protect
def logout_all(request):
    identity = request.auth
    Session.objects.filter(identity=identity, revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoke_reason="LOGOUT_ALL"
    )
    if _revoke_idp_sessions_for_identity is not None:
        _revoke_idp_sessions_for_identity(identity)
    log_security_event("logout_all", identity=identity, ip_address=_client_ip(request))
    resp = JsonResponse({"success": True})
    _clear_refresh_cookie(resp)
    if _clear_idp_cookie is not None:
        _clear_idp_cookie(resp)
    return resp


# ---------------------------------------------------------------------------
# Password management
# ---------------------------------------------------------------------------


@router.post("/change-password", auth=BearerAuth())
@ratelimit(key="ip", rate="5/m")
@csrf_protect
def change_password(request, payload: ChangePasswordIn):
    """Change password for a logged-in user. Requires the current password."""
    identity = request.auth

    credential = Credential.objects.filter(
        identity=identity, credential_type="PASSWORD", is_active=True
    ).first()
    if credential is None:
        raise HttpError(400, "No password set for this account.")

    if not check_password(payload.currentPassword, credential.secret_hash):
        raise HttpError(401, "Current password is incorrect.")

    _validate_password(payload.newPassword, identity)

    credential.secret_hash = make_password(payload.newPassword)
    credential.save(update_fields=["secret_hash"])

    # Revoke all existing sessions (force re-login everywhere)
    Session.objects.filter(identity=identity, revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoke_reason="SECURITY"
    )
    if _revoke_idp_sessions_for_identity is not None:
        _revoke_idp_sessions_for_identity(identity)
    log_security_event("password_changed", identity=identity, ip_address=_client_ip(request))

    resp = JsonResponse({"success": True})
    _clear_refresh_cookie(resp)
    if _clear_idp_cookie is not None:
        _clear_idp_cookie(resp)
    return resp


@router.post("/request-password-reset")
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_PASSWORD_RESET_REQUEST}/m")
@csrf_protect
def request_password_reset(request, payload: PasswordResetRequestIn):
    """
    Request a password reset. Always returns 200 to avoid enumeration.
    If the email exists, a reset token is generated (stored in-memory via cache
    for simplicity in v1; use a DB table for production).
    """
    from django.core.cache import cache as default_cache

    identity = Identity.objects.filter(email__iexact=payload.email, is_active=True).first()

    if identity is not None:
        reset_token = _secrets.token_urlsafe(32)
        cache_key = f"pwd_reset:{identity.id}"
        default_cache.set(cache_key, hashlib.sha256(reset_token.encode()).hexdigest(), timeout=3600)  # 1 hour expiry

        reset_link = f"{settings.FRONTEND_URL}/reset-password?token={reset_token}&uid={identity.id}"

        try:
            from apps.auth.email import send_password_reset_email

            send_password_reset_email(
                to_email=identity.email,
                user_name=identity.name or identity.email,
                reset_link=reset_link,
            )
        except Exception:
            pass  # Don't reveal whether the email was sent

    # Always return 200 — never reveal whether the email exists
    return {"message": "If an account with that email exists, a reset link has been sent."}


@router.post("/confirm-password-reset")
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_PASSWORD_RESET_CONFIRM}/m")
@csrf_protect
def confirm_password_reset(request, payload: PasswordResetConfirmIn):
    """Reset password using a valid token. Revokes all sessions for the identity."""
    from django.core.cache import cache as default_cache

    identity = Identity.objects.filter(id=payload.uid, is_active=True).first()
    if identity is None:
        raise HttpError(400, "Invalid reset link.")

    cache_key = f"pwd_reset:{identity.id}"
    stored_token = default_cache.get(cache_key)

    if stored_token is None or stored_token != hashlib.sha256(payload.token.encode()).hexdigest():
        raise HttpError(400, "Invalid or expired reset link.")

    # Valid token — delete it so it can't be reused
    default_cache.delete(cache_key)

    _validate_password(payload.newPassword, identity)

    with transaction.atomic():
        credential = Credential.objects.filter(
            identity=identity, credential_type="PASSWORD", is_active=True
        ).first()
        if credential:
            credential.secret_hash = make_password(payload.newPassword)
            credential.save(update_fields=["secret_hash"])

        # Revoke all sessions
        Session.objects.filter(identity=identity, revoked_at__isnull=True).update(
            revoked_at=timezone.now(), revoke_reason="SECURITY"
        )
        if _revoke_idp_sessions_for_identity is not None:
            _revoke_idp_sessions_for_identity(identity)

    log_security_event("password_reset_completed", identity=identity, ip_address=_client_ip(request))
    resp = JsonResponse({"message": "Password has been reset successfully."})
    _clear_refresh_cookie(resp)
    return resp


# ---------------------------------------------------------------------------
# Admin-invite flow
# ---------------------------------------------------------------------------


def _validate_invite_role(identity, role: str) -> None:
    """Server-side role-assignment guard for the invite endpoints."""
    allowed = {"admin", "organization", "mentor", "faculty", "student"}
    if role not in allowed:
        raise HttpError(422, f"Invalid role: {role}")
    if identity.role == "organization" and role in ("admin", "organization"):
        raise HttpError(403, "Organization admins cannot create admin or organization accounts.")


def _is_valid_org_slug(slug: str) -> bool:
    """True when a slug is a selectable organization.

    Mirrors the frontend dropdown, which is built from /auth/users org-role
    identities. Accepts either an explicit Organization row that is verified and
    not revoked, or an active org-role identity (covers seeded orgs like org-acme
    that predate the organizations table).
    """
    org = Organization.objects.filter(slug=slug).first()
    if org is not None:
        return org.is_verified and not org.is_revoked
    return Identity.objects.filter(role="organization", org_id=slug, is_active=True).exists()


def _invite_identity(identity, payload: InviteIn):
    """Create one identity via the invite flow.

    Returns a tuple of (result_dict, email_sent: bool). Raises HttpError on
    validation errors / conflicts, which callers translate into a failed row.
    """
    _validate_invite_role(identity, payload.role)
    if is_reserved_email(payload.email):
        raise HttpError(422, "This email domain cannot be used.")

    if Identity.objects.filter(email__iexact=payload.email).exists():
        raise HttpError(409, "An account with this email already exists.")

    # Organization admins can only create members in their own org.
    org_id = payload.orgId
    if identity.role == "organization":
        org_id = identity.org_id
    elif org_id:
        org_id = org_id.strip().lower() or None
        if org_id and not _is_valid_org_slug(org_id):
            raise HttpError(
                422,
                f"Organization '{org_id}' does not exist or is not verified/active.",
            )
    else:
        org_id = None

    if payload.password:
        _validate_password(payload.password)
        # --- Direct create: admin sets the password, user is active immediately ---
        with transaction.atomic():
            created = Identity.objects.create(
                email=payload.email.lower(),
                name=payload.name or "",
                role=payload.role,
                org_id=org_id,
                is_active=True,
                email_verified=True,  # admin-created accounts are trusted (needed for GitLab SSO)
            )
            Credential.objects.create(
                identity=created,
                credential_type="PASSWORD",
                secret_hash=make_password(payload.password),
            )

        # Sync GitLab user (non-blocking)
        ensure_gitlab_user(created)

        return {"id": str(created.id), "email": created.email}, False

    # --- Invite flow: user sets their own password via email link ---
    raw_token = _secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    created = Identity.objects.create(
        email=payload.email.lower(),
        name=payload.name or "",
        role=payload.role,
        org_id=org_id,
        is_active=False,
        invite_token=token_hash,
        invite_token_expires_at=_invite_expiry(),
    )

    invite_link = f"{settings.FRONTEND_URL}/set-password?token={raw_token}"
    email_sent = send_invite_email(
        to_email=created.email,
        user_name=created.name or "",
        invite_link=invite_link,
    )
    return {"id": str(created.id), "email": created.email}, email_sent


@router.post("/invite", auth=BearerAuth())
@require_role("admin", "organization")
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_INVITE}/m")
@csrf_protect
def invite_user(request, payload: InviteIn):
    """Admin creates a user.

    If *password* is provided the account is created active immediately (no email).
    Otherwise an invite email is sent via Resend and the account stays inactive
    until the user follows the link and sets their own password.
    """
    result, email_sent = _invite_identity(request.auth, payload)
    result["emailSent"] = email_sent
    return result


@router.post("/invite/batch", response=list[InviteBatchResultOut], auth=BearerAuth())
@require_role("admin", "organization")
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_INVITE}/m")
@csrf_protect
def invite_users_batch(request, payload: InviteBatchIn):
    """Create multiple users in one call, returning a per-row result.

    Each row is processed independently so a duplicate email or invalid role
    fails that row without rolling back the rest of the batch. Invite emails
    are sent per successfully-created account.
    """
    identity = request.auth
    results = []
    for invite in payload.invites:
        try:
            created, email_sent = _invite_identity(identity, invite)
            results.append({
                "email": invite.email,
                "success": True,
                "id": created["id"],
                "emailSent": email_sent,
            })
        except HttpError as e:
            results.append({
                "email": invite.email,
                "success": False,
                "error": getattr(e, "detail", None) or str(e),
            })
        except Exception as e:
            results.append({
                "email": invite.email,
                "success": False,
                "error": str(e),
            })
    return results


@router.get("/invite/verify")
def verify_invite(request, token: str):
    """Validate an invite token and return the user's email/name."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    identity = Identity.objects.filter(invite_token=token_hash).first()

    if identity is None:
        raise HttpError(404, "Invalid invite link.")

    if identity.is_active:
        raise HttpError(400, "This account has already been activated.")

    if not identity.invite_token_expires_at or identity.invite_token_expires_at <= timezone.now():
        raise HttpError(400, "This invite link has expired.")

    return {"email": identity.email, "name": identity.name}


@router.post("/set-password")
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_INVITE_ACCEPT}/m")
@csrf_protect
def set_password(request, payload: SetPasswordIn):
    """Set password for an invited user via the /set-password page.

    Validates the token, hashes the password, activates the account,
    clears the invite token, and returns a success message.
    """
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    identity = Identity.objects.filter(invite_token=token_hash).first()

    if identity is None:
        raise HttpError(404, "Invalid or expired invitation link.")

    if identity.is_active:
        raise HttpError(400, "This account has already been activated. Please log in.")

    if not identity.invite_token_expires_at or identity.invite_token_expires_at <= timezone.now():
        raise HttpError(400, "This invitation link has expired. Please contact your administrator to resend the invite.")

    _validate_password(payload.password, identity)

    with transaction.atomic():
        identity.is_active = True
        identity.email_verified = True
        identity.invite_token = None
        identity.invite_token_expires_at = None
        identity.save(update_fields=["is_active", "email_verified", "invite_token", "invite_token_expires_at", "updated_at"])

        Credential.objects.create(
            identity=identity,
            credential_type="PASSWORD",
            secret_hash=make_password(payload.password),
        )

    log_security_event("password_set_via_invite", identity=identity, ip_address=_client_ip(request))

    # Activation: create/link the GitLab account (non-blocking)
    ensure_gitlab_user(identity)

    return {"message": "Password set successfully. You can now log in."}


@router.post("/invite/accept", response=TokenOut)
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_INVITE_ACCEPT}/m")
@csrf_protect
def accept_invite(request, payload: InviteAcceptIn):
    """Set password for an invited user, activate them, and return JWT tokens.

    This is the legacy endpoint (used by AcceptInvite page). Prefer
    /set-password for the new flow.
    """
    token_hash = hashlib.sha256(payload.token.encode()).hexdigest()
    identity = Identity.objects.filter(invite_token=token_hash).first()

    if identity is None:
        raise HttpError(404, "Invalid invite link.")

    if identity.is_active:
        raise HttpError(400, "This account has already been activated.")

    if not identity.invite_token_expires_at or identity.invite_token_expires_at <= timezone.now():
        raise HttpError(400, "This invite link has expired.")

    _validate_password(payload.password, identity)

    with transaction.atomic():
        identity.is_active = True
        identity.email_verified = True
        identity.invite_token = None
        identity.invite_token_expires_at = None
        identity.save(update_fields=["is_active", "email_verified", "invite_token", "invite_token_expires_at", "updated_at"])

        Credential.objects.create(
            identity=identity,
            credential_type="PASSWORD",
            secret_hash=make_password(payload.password),
        )

        session = _create_session(identity, request)
        tokens = _issue_tokens(identity, session)

    resp = JsonResponse({"accessToken": tokens["accessToken"], "expiresIn": tokens["expiresIn"]})
    _set_refresh_cookie(resp, tokens["refreshToken"])
    if _issue_idp_session is not None:
        _revoke_idp_sessions_for_identity(identity)
        raw_idp = _issue_idp_session(identity, session, request)
        _set_idp_cookie(resp, raw_idp)

    # Activation: create/link the GitLab account (non-blocking)
    ensure_gitlab_user(identity)

    return resp


@router.post("/invite/resend", auth=BearerAuth())
@require_role("admin", "organization")
@ratelimit(key="ip", rate=f"{settings.RATE_LIMIT_INVITE}/m")
@csrf_protect
def resend_invite(request, payload: ResendInviteIn):
    """Admin resends the invite email for a user who hasn't activated yet.

    Generates a new token (invalidating any previous one) and sends a fresh
    invite email via Resend.

    Rate limits:
      - Per IP: RATE_LIMIT_INVITE/m (default 3/m)
      - Per invite (userId): 5 per hour
    """
    identity = Identity.objects.filter(id=payload.userId).first()

    if identity is None:
        raise HttpError(404, "User not found.")

    if request.auth.role == "organization" and identity.org_id != request.auth.org_id:
        raise HttpError(403, "Access denied.")

    if identity.is_active:
        raise HttpError(400, "This account is already active. No invite to resend.")

    # Per-invite hourly throttle (5/h) - check before generating token
    from django.core.cache import cache
    throttle_key = f"rl:invite_resend_hourly:{identity.id}"
    now = timezone.now().timestamp()
    hits = cache.get(throttle_key, [])
    hits = [t for t in hits if t > now - 3600]
    if len(hits) >= 5:
        retry_after = int(hits[0] - (now - 3600)) + 1
        from django.http import JsonResponse
        return JsonResponse(
            {"detail": "Too many resend attempts for this invite. Try again later."},
            status=429,
            headers={"Retry-After": str(retry_after)},
        )
    hits.append(now)
    cache.set(throttle_key, hits, timeout=3600)

    # Generate a new token (invalidates the old one). If the email send fails we
    # restore the previous token so an already-issued invite link keeps working.
    old_token = identity.invite_token
    old_expires_at = identity.invite_token_expires_at
    raw_token = _secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    identity.invite_token = token_hash
    identity.invite_token_expires_at = _invite_expiry()
    identity.save(update_fields=["invite_token", "invite_token_expires_at", "updated_at"])

    invite_link = f"{settings.FRONTEND_URL}/set-password?token={raw_token}"

    # Send email with timeout (10s) to prevent hanging
    email_sent = False
    try:
        email_sent = send_invite_email(
            to_email=identity.email,
            user_name=identity.name or "",
            invite_link=invite_link,
        )
    except Exception as e:
        logger.error("Email send failed for invite resend to %s: %s", identity.email, e)
        email_sent = False

    if not email_sent:
        identity.invite_token = old_token
        identity.invite_token_expires_at = old_expires_at
        identity.save(update_fields=["invite_token", "invite_token_expires_at", "updated_at"])
        raise HttpError(
            502,
            "The invite email could not be sent — no email was delivered. "
            "Check the email provider (RESEND_API_KEY / sender domain), then try again.",
        )

    # Update hourly throttle cache with successful send
    cache.set(throttle_key, hits, timeout=3600)

    log_security_event(
        "invite_resent",
        identity=identity,
        ip_address=_client_ip(request),
        metadata={"resent_by": request.auth.email},
    )

    return {
        "sent": True,
        "email": identity.email,
        "expiresAt": identity.invite_token_expires_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# Protected endpoints
# ---------------------------------------------------------------------------


def _user_dict(identity: Identity, org_revoked: dict[str, bool] | None = None):
    """Serialize an Identity for /auth/users. Marks org-role users revoked when
    their Organization row has is_revoked set, so the Organizations UI can
    distinguish revoked orgs from never-approved (pending) ones."""
    if org_revoked is None:
        org_revoked = {
            slug: revoked
            for slug, revoked in Organization.objects.values_list("slug", "is_revoked")
        }
    return {
        "id": str(identity.id),
        "email": identity.email,
        "name": identity.name,
        "role": identity.role,
        "orgId": identity.org_id,
        "isActive": identity.is_active,
        "isRevoked": bool(org_revoked.get(identity.org_id, False)) if identity.org_id else False,
        "createdAt": identity.created_at.isoformat(),
    }


@router.get("/users", response=list[UserListOut], auth=BearerAuth())
@require_role("admin", "organization", "faculty")
def list_users(request):
    """Return identities scoped by role.

    Admin: returns all identities.
    Organization/Faculty: returns only identities belonging to the same org.
    """
    identity = request.auth
    if identity.role in ("organization", "faculty"):
        if not identity.org_id:
            # guard against faculty identities with no org_id
            return []
        identities = Identity.objects.filter(org_id=identity.org_id).order_by("-created_at")
    else:
        identities = Identity.objects.all().order_by("-created_at")
    org_revoked = {
        slug: revoked
        for slug, revoked in Organization.objects.values_list("slug", "is_revoked")
    }
    return [_user_dict(i, org_revoked) for i in identities]


@router.get("/users/{user_id}", auth=BearerAuth())
@require_role("admin", "organization")
def get_user(request, user_id: str):
    identity = request.auth
    i = Identity.objects.filter(id=user_id).first()
    if i is None:
        raise HttpError(404, "User not found.")
    if identity.role == "organization" and i.org_id != identity.org_id:
        raise HttpError(403, "Access denied.")
    return _user_dict(i)


@router.put("/users/{user_id}", auth=BearerAuth())
@require_role("admin", "organization")
def update_user(request, user_id: str, payload: dict = Body(...)):
    identity = request.auth
    i = Identity.objects.filter(id=user_id).first()
    if i is None:
        raise HttpError(404, "User not found.")
    if identity.role == "organization" and i.org_id != identity.org_id:
        raise HttpError(403, "Access denied.")
    old_role, old_org_id, old_active = i.role, i.org_id, i.is_active
    if "role" in payload and payload["role"] != i.role:
        # Same guard as the invite endpoints: valid role only, and organization
        # admins can never grant (or strip) admin/organization roles.
        _validate_invite_role(identity, payload["role"])
        if identity.role == "organization" and i.role in ("admin", "organization"):
            raise HttpError(403, "Organization admins cannot change admin or organization accounts.")
    if "name" in payload:
        i.name = payload["name"]
    if "role" in payload:
        i.role = payload["role"]
    if "contactNo" in payload:
        i.contact_no = payload["contactNo"]
    if "isActive" in payload:
        i.is_active = payload["isActive"]
    if "orgId" in payload:
        if identity.role != "admin":
            raise HttpError(403, "Only admins can reassign an organization.")
        new_org = (payload["orgId"] or "").strip().lower() or None
        if new_org and not _is_valid_org_slug(new_org):
            raise HttpError(
                422,
                f"Organization '{new_org}' does not exist or is not verified/active.",
            )
        i.org_id = new_org
    i.save()

    # Security: revoke IdP sessions whenever the effective role changes
    if "role" in payload:
        if _revoke_idp_sessions_for_identity is not None:
            _revoke_idp_sessions_for_identity(i)
        # Also sync GitLab user for group membership changes
        if i.gitlab_user_id:
            ensure_gitlab_user(i)

    # Sync GitLab user if isActive changed (non-blocking)
    if "isActive" in payload:
        if _revoke_idp_sessions_for_identity is not None:
            _revoke_idp_sessions_for_identity(i)
        if i.gitlab_user_id:
            ensure_gitlab_user(i)

    # Repository memberships follow role, organization and active state.
    if (i.role, i.org_id, i.is_active) != (old_role, old_org_id, old_active):
        schedule_identity_resync(i, old_role, old_org_id)

    return _user_dict(i)


@router.delete("/users/{user_id}", auth=BearerAuth())
@require_role("admin", "organization")
def delete_user(request, user_id: str):
    identity = request.auth
    i = Identity.objects.filter(id=user_id).first()
    if i is None:
        raise HttpError(404, "User not found.")
    if identity.role == "organization" and i.org_id != identity.org_id:
        raise HttpError(403, "Access denied.")
    if i.role == "admin":
        raise HttpError(403, "Cannot delete admin users.")

    # Block the GitLab account first: once the identity is gone, nothing would
    # ever block it, so refuse to delete while GitLab cannot be reached.
    if not block_gitlab_user(i):
        raise HttpError(503, "GitLab unavailable, try again.")

    i.delete()
    return {"ok": True}


def _org_verification_status(identity: Identity) -> bool | None:
    """Return the Organization.is_verified flag for org users, else None."""
    if identity.role != "organization" or not identity.org_id:
        return None
    org = Organization.objects.filter(slug=identity.org_id).first()
    return org.is_verified if org else None


@router.get("/me", response=UserProfileOut, auth=BearerAuth())
def get_me(request):
    identity = request.auth
    return {
        "id": str(identity.id),
        "email": identity.email,
        "role": identity.role,
        "name": identity.name,
        "orgId": identity.org_id,
        "emailVerified": identity.email_verified,
        "isVerified": _org_verification_status(identity),
        "accountStatus": identity.account_status,
        "permissions": sorted(get_effective_permissions(identity)),
    }


@router.put("/me", response=UserProfileOut, auth=BearerAuth())
def update_me(request, payload: UpdateProfileIn):
    identity = request.auth
    updates = payload.dict(exclude_unset=True, exclude_none=True)
    if "name" in updates:
        identity.name = updates["name"]
    if "contactNo" in updates:
        identity.contact_no = updates["contactNo"]
    if updates:
        identity.save()

    return {
        "id": str(identity.id),
        "email": identity.email,
        "role": identity.role,
        "name": identity.name,
        "orgId": identity.org_id,
        "emailVerified": identity.email_verified,
        "isVerified": _org_verification_status(identity),
        "accountStatus": identity.account_status,
        "permissions": sorted(get_effective_permissions(identity)),
    }


# ---------------------------------------------------------------------------
# Email verification (P4)
# ---------------------------------------------------------------------------


@router.post("/send-verification-email", auth=BearerAuth())
@ratelimit(key="ip", rate="3/m")
@csrf_protect
def send_verification_email(request):
    """Resend verification email. Requires authentication."""
    identity = request.auth

    if identity.email_verified:
        return {"message": "Email is already verified."}

    raw_token = _secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    identity.email_verification_token = token_hash
    identity.email_verification_expires_at = timezone.now() + timedelta(hours=24)
    identity.save(update_fields=["email_verification_token", "email_verification_expires_at"])

    verify_link = f"{settings.FRONTEND_URL}/verify-email?token={raw_token}"

    try:
        from django.core.mail import send_mail
        send_mail(
            subject="Verify your email address",
            message=(
                f"Hello {identity.name or identity.email},\n\n"
                f"Please verify your email address by clicking the link below:\n\n"
                f"{verify_link}\n\n"
                f"This link expires in 24 hours."
            ),
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@plms.local"),
            recipient_list=[identity.email],
            fail_silently=True,
        )
    except Exception:
        pass

    return {"message": "If your email is not yet verified, a verification link has been sent."}


@router.get("/verify-email")
def verify_email(request, token: str):
    """Verify email address using the token from the verification email."""
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    identity = Identity.objects.filter(email_verification_token=token_hash).first()

    if identity is None:
        raise HttpError(400, "Invalid verification link.")

    if identity.email_verified:
        return {"message": "Email is already verified."}

    if not identity.email_verification_expires_at or identity.email_verification_expires_at <= timezone.now():
        raise HttpError(400, "Verification link has expired. Please request a new one.")

    identity.email_verified = True
    identity.email_verification_token = None
    identity.email_verification_expires_at = None
    identity.save(update_fields=["email_verified", "email_verification_token", "email_verification_expires_at", "updated_at"])

    # A verified email is what makes the identity eligible for a GitLab account.
    ensure_gitlab_user(identity)

    return {"message": "Email verified successfully."}


# ---------------------------------------------------------------------------
# Session management (Additional)
# ---------------------------------------------------------------------------


@router.get("/me/sessions", auth=BearerAuth())
def list_sessions(request):
    """List active sessions for the current user."""
    identity = request.auth
    sessions = Session.objects.filter(
        identity=identity, revoked_at__isnull=True
    ).order_by("-last_used_at")

    return [
        {
            "id": str(s.id),
            "createdIp": s.created_ip,
            "userAgent": s.user_agent,
            "deviceLabel": s.device_label,
            "createdAt": s.created_at.isoformat(),
            "lastUsedAt": s.last_used_at.isoformat(),
            "expiresAt": s.expires_at.isoformat(),
            "isCurrent": str(s.id) == str(request.session_obj.id),
        }
        for s in sessions
    ]


@router.delete("/me/sessions/{session_id}", auth=BearerAuth())
def revoke_session(request, session_id: str):
    """Revoke a single session by ID."""
    from uuid import UUID

    identity = request.auth
    try:
        sid = UUID(session_id)
    except ValueError:
        raise HttpError(400, "Invalid session ID.")

    session = Session.objects.filter(id=sid, identity=identity, revoked_at__isnull=True).first()
    if session is None:
        raise HttpError(404, "Session not found or already revoked.")

    # Don't allow revoking your own current session — use /logout instead
    if request.session_obj and str(session.id) == str(request.session_obj.id):
        raise HttpError(400, "Cannot revoke your current session. Use /logout instead.")

    session.revoked_at = timezone.now()
    session.revoke_reason = "ADMIN"
    session.save(update_fields=["revoked_at", "revoke_reason"])
    if _revoke_idp_sessions_for_session is not None:
        _revoke_idp_sessions_for_session(session)

    return {"success": True}
