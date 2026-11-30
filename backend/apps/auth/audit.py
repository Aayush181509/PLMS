"""
SecurityEvent and AuditLog audit logging helpers.

Wires up the existing SecurityEvent and AuditLog models to record auth-related events.
"""

import logging

from apps.auth.models import SecurityEvent, AuditLog

logger = logging.getLogger(__name__)


def log_security_event(
    event_type: str,
    identity=None,
    ip_address: str | None = None,
    metadata: dict | None = None,
):
    """
    Create an immutable SecurityEvent record.

    event_type examples:
      - "login_success"
      - "login_failed"
      - "login_locked"
      - "logout"
      - "logout_all"
      - "refresh_reuse_detected"
      - "session_evicted"
      - "session_revoked"
      - "password_changed"
      - "password_reset_requested"
      - "password_reset_completed"
      - "email_verification_sent"
      - "email_verified"
    """
    try:
        SecurityEvent.objects.create(
            identity=identity,
            event_type=event_type,
            ip_address=ip_address,
            metadata=metadata or {},
        )
    except Exception:
        # Never let audit logging crash the request
        pass


def log_audit_event(
    event_type: str,
    identity=None,
    ip_address: str | None = None,
    user_agent: str = "",
    metadata: dict | None = None,
    success: bool = True,
    error_message: str = "",
):
    """
    Create an immutable AuditLog record for provisioning, blocking, group changes, and failures.

    event_type examples:
      - "login"
      - "logout"
      - "logout_all"
      - "token_reuse"
      - "password_changed"
      - "mfa_enabled"
      - "mfa_disabled"
      - "mfa_challenge"
      - "mfa_challenge_failed"
      - "provisioning"
      - "block_user"
      - "unblock_user"
      - "group_change"
      - "sync_failed"
      - "password_reset_requested"
      - "password_reset_completed"
      - "invite_sent"
      - "invite_resent"
      - "invite_accepted"
      - "role_changed"
      - "deactivated"
      - "reactivated"
      - "deleted"
    """
    try:
        AuditLog.objects.create(
            identity=identity,
            event_type=event_type,
            ip_address=ip_address,
            user_agent=user_agent,
            metadata=metadata or {},
            success=success,
            error_message=error_message or "",
        )
    except Exception as e:
        logger.warning(f"Failed to log audit event {event_type}: {e}")
