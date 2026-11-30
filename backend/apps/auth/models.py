"""
Core identity & auth models.

Scope note (v1): this covers password-based login, JWT access tokens,
and session/refresh-token rotation with reuse detection — the load-bearing
parts of AUTHN_DESIGN.md. OAuth2, RS256/JWKS key rotation, and Redis-backed
blacklisting are deferred; see settings.py docstring.
"""

import uuid

from django.db import models

ACCOUNT_STATUS_CHOICES = [
    ("ACTIVE", "Active"),
    ("LOCKED", "Locked"),
    ("SUSPENDED", "Suspended"),
    ("DEACTIVATED", "Deactivated"),
]

ROLE_CHOICES = [
    ("admin", "Admin"),
    ("organization", "Organization"),
    ("mentor", "Mentor"),
    ("faculty", "Faculty"),
    ("student", "Student"),
]

REVOKE_REASON_CHOICES = [
    ("LOGOUT", "Logout"),
    ("LOGOUT_ALL", "Logout all"),
    ("ADMIN", "Admin action"),
    ("SECURITY", "Security"),
    ("REUSE_DETECTED", "Reuse detected"),
    ("EXPIRED", "Expired"),
    ("EVICTED", "Evicted"),
]


class Identity(models.Model):
    """The anchor record — id is the universal subject_id used everywhere."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    email_verified = models.BooleanField(default=False)
    email_verification_token = models.CharField(max_length=64, unique=True, null=True, blank=True, db_index=True)
    email_verification_expires_at = models.DateTimeField(null=True, blank=True)
    name = models.CharField(max_length=200, blank=True, default="")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    org_id = models.CharField(max_length=100, blank=True, null=True)
    contact_no = models.CharField(max_length=30, blank=True, default="")
    account_status = models.CharField(max_length=20, choices=ACCOUNT_STATUS_CHOICES, default="ACTIVE")

    # Invite-flow fields — False until the user accepts their invite and sets a password.
    is_active = models.BooleanField(default=True)
    invite_token = models.CharField(max_length=64, unique=True, null=True, blank=True, db_index=True)
    invite_token_expires_at = models.DateTimeField(null=True, blank=True)

    failed_login_attempts = models.IntegerField(default=0)
    account_locked_until = models.DateTimeField(null=True, blank=True)
    last_login_at = models.DateTimeField(null=True, blank=True)
    last_login_ip = models.GenericIPAddressField(null=True, blank=True)
    gitlab_user_id = models.BigIntegerField(null=True, blank=True)
    gitlab_username = models.CharField(max_length=200, blank=True, default="")
    gitlab_extern_uid = models.CharField(max_length=255, blank=True, default="", db_index=True)
    gitlab_sync_status = models.CharField(max_length=20, blank=True, default="")
    gitlab_last_synced_at = models.DateTimeField(null=True, blank=True)
    gitlab_last_error = models.TextField(blank=True, default="")

    # MFA fields
    mfa_required = models.BooleanField(default=False)  # Enforced for admin/org roles
    mfa_enabled = models.BooleanField(default=False)   # User has set up TOTP
    mfa_secret = models.CharField(max_length=32, blank=True, default="")  # Base32 encoded
    mfa_recovery_codes = models.JSONField(default=list, blank=True)  # List of hashed recovery codes
    mfa_last_used_at = models.DateTimeField(null=True, blank=True)
    mfa_failed_attempts = models.IntegerField(default=0)
    mfa_locked_until = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "identities"

    def __str__(self):
        return self.email

    @property
    def requires_mfa(self):
        """Check if MFA is required for this identity based on role."""
        return self.role in ("admin", "organization") or self.mfa_required

    def check_mfa_required(self):
        """Check if MFA challenge is needed for this identity."""
        return self.requires_mfa and self.mfa_enabled


class Credential(models.Model):
    """One way to prove an identity. v1: PASSWORD only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.ForeignKey(Identity, on_delete=models.CASCADE, related_name="credentials")
    credential_type = models.CharField(max_length=20, default="PASSWORD")
    secret_hash = models.TextField()
    is_active = models.BooleanField(default=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "credentials"
        unique_together = [("identity", "credential_type")]


class Session(models.Model):
    """One login on one device. Refresh tokens rotate within a session."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.ForeignKey(Identity, on_delete=models.CASCADE, related_name="sessions")
    created_ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, default="")
    device_label = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=30, choices=REVOKE_REASON_CHOICES, blank=True, null=True)

    class Meta:
        db_table = "sessions"

    @property
    def is_active(self):
        from django.utils import timezone
        return self.revoked_at is None and self.expires_at > timezone.now()


class RefreshToken(models.Model):
    """Opaque, hashed, single-use-per-rotation. Chain lives via replaced_by."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="refresh_tokens")
    token_hash = models.CharField(max_length=64, unique=True)  # sha256 hex
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    replaced_by = models.OneToOneField(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replaces"
    )
    replaced_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "refresh_tokens"


class SecurityEvent(models.Model):
    """Immutable audit trail for auth-related events."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.ForeignKey(Identity, on_delete=models.CASCADE, related_name="security_events", null=True)
    event_type = models.CharField(max_length=50)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "security_events"


class RolePermissionOverride(models.Model):
    """Admin-defined override that REPLACES the hard-coded defaults for a role."""

    role = models.CharField(max_length=20, primary_key=True)
    permissions = models.JSONField(default=list)
    updated_by = models.CharField(max_length=200, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "role_permissions"


class UserPermissionOverride(models.Model):
    """Per-user grant/revoke applied on top of the resolved role permissions."""

    identity = models.OneToOneField(Identity, on_delete=models.CASCADE, primary_key=True, related_name="permission_override")
    granted = models.JSONField(default=list)
    revoked = models.JSONField(default=list)
    updated_by = models.CharField(max_length=200, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "user_permissions"


class TOTPDevice(models.Model):
    """TOTP device for MFA. One per identity (for now)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.OneToOneField(Identity, on_delete=models.CASCADE, related_name="totp_device")
    name = models.CharField(max_length=100, default="Authenticator App")
    secret = models.CharField(max_length=32)  # Base32 encoded
    confirmed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "totp_devices"


class AuditLog(models.Model):
    """Extended audit log for provisioning, blocking, group changes, and failures."""

    EVENT_TYPES = [
        ("login", "Login"),
        ("logout", "Logout"),
        ("logout_all", "Logout all"),
        ("token_reuse", "Token reuse detected"),
        ("password_changed", "Password changed"),
        ("mfa_enabled", "MFA enabled"),
        ("mfa_disabled", "MFA disabled"),
        ("mfa_challenge", "MFA challenge"),
        ("mfa_challenge_failed", "MFA challenge failed"),
        ("provisioning", "GitLab provisioning"),
        ("block_user", "User blocked"),
        ("unblock_user", "User unblocked"),
        ("group_change", "GitLab group change"),
        ("sync_failed", "GitLab sync failed"),
        ("password_reset_requested", "Password reset requested"),
        ("password_reset_completed", "Password reset completed"),
        ("invite_sent", "Invite sent"),
        ("invite_resent", "Invite resent"),
        ("invite_accepted", "Invite accepted"),
        ("role_changed", "Role changed"),
        ("deactivated", "User deactivated"),
        ("reactivated", "User reactivated"),
        ("deleted", "User deleted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.ForeignKey(Identity, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_logs")
    event_type = models.CharField(max_length=50, choices=EVENT_TYPES)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    success = models.BooleanField(default=True)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "audit_logs"
        indexes = [
            models.Index(fields=["identity", "event_type"]),
            models.Index(fields=["created_at"]),
        ]

    def __str__(self):
        return f"{self.event_type} - {self.identity}"
