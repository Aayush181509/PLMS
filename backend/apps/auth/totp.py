"""
TOTP (Time-based One-Time Password) utilities for MFA.

Uses pyotp for TOTP generation and verification.
"""

import base64
import secrets
import hashlib
from typing import List, Tuple

import pyotp

from apps.auth.models import Identity, TOTPDevice


def generate_secret() -> str:
    """Generate a new base32-encoded TOTP secret."""
    return pyotp.random_base32()


def generate_recovery_codes(count: int = 10, length: int = 8) -> List[str]:
    """Generate a list of random recovery codes."""
    codes = []
    for _ in range(count):
        # Use URL-safe base64, remove padding, take first `length` chars
        code = secrets.token_urlsafe(length)[:length].upper()
        codes.append(code)
    return codes


def hash_recovery_code(code: str) -> str:
    """Hash a recovery code for storage."""
    return hashlib.sha256(code.encode()).hexdigest()


def verify_recovery_code(stored_hash: str, provided_code: str) -> bool:
    """Verify a recovery code against its stored hash."""
    return hashlib.sha256(provided_code.encode()).hexdigest() == stored_hash


def get_totp_uri(secret: str, email: str, issuer: str = "PLMS") -> str:
    """Generate the otpauth:// URI for QR code display."""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=email, issuer_name=issuer)


def verify_totp(secret: str, token: str, valid_window: int = 1) -> bool:
    """Verify a TOTP token against the secret."""
    totp = pyotp.TOTP(secret)
    return totp.verify(token, valid_window=valid_window)


def create_totp_device(identity, name: str = "Authenticator App") -> Tuple[TOTPDevice, str, List[str]]:
    """
    Create a new TOTP device for an identity.

    Returns: (device, secret, recovery_codes)
    The secret and recovery codes are returned ONCE - caller must present them to user.
    """
    secret = generate_secret()
    recovery_codes = generate_recovery_codes()
    hashed_recovery_codes = [hash_recovery_code(code) for code in recovery_codes]

    device = TOTPDevice.objects.create(
        identity=identity,
        name="Authenticator App",
        secret=secret,
        confirmed=False,
    )

    identity.mfa_secret = secret
    identity.mfa_recovery_codes = [hash_recovery_code(code) for code in recovery_codes]
    identity.mfa_enabled = False  # Not enabled until confirmed
    identity.save(update_fields=["mfa_secret", "mfa_recovery_codes", "mfa_enabled", "updated_at"])

    return device, secret, recovery_codes


def confirm_totp_device(identity: Identity, token: str) -> bool:
    """Confirm a TOTP device by verifying the first token."""
    if not identity.mfa_secret:
        return False

    if verify_totp(identity.mfa_secret, token):
        identity.mfa_enabled = True
        identity.save(update_fields=["mfa_enabled", "updated_at"])

        # Update TOTPDevice
        device, created = TOTPDevice.objects.get_or_create(identity=identity)
        device.confirmed = True
        device.last_used_at = None
        device.save(update_fields=["confirmed", "last_used_at", "updated_at"])

        return True
    return False


def verify_mfa(identity: Identity, token: str = None, recovery_code: str = None) -> bool:
    """
    Verify MFA for an identity using either TOTP token or recovery code.

    Returns True if verification succeeds.
    """
    if not identity.mfa_enabled:
        return False

    # Try TOTP token first
    if token and identity.mfa_secret:
        if verify_totp(identity.mfa_secret, token):
            identity.mfa_failed_attempts = 0
            identity.mfa_locked_until = None
            identity.mfa_last_used_at = None
            identity.save(update_fields=["mfa_failed_attempts", "mfa_locked_until", "mfa_last_used_at", "updated_at"])

            # Update TOTPDevice last_used_at
            device = TOTPDevice.objects.filter(identity=identity).first()
            if device:
                from django.utils import timezone
                device.last_used_at = timezone.now()
                device.save(update_fields=["last_used_at"])
            return True

    # Try recovery code
    if recovery_code and identity.mfa_recovery_codes:
        for i, stored_hash in enumerate(identity.mfa_recovery_codes):
            if verify_recovery_code(stored_hash, recovery_code):
                # Remove used recovery code
                identity.mfa_recovery_codes.pop(i)
                identity.mfa_failed_attempts = 0
                identity.mfa_locked_until = None
                identity.save(update_fields=["mfa_recovery_codes", "mfa_failed_attempts", "mfa_locked_until", "updated_at"])
                return True

    # Failed attempt
    identity.mfa_failed_attempts += 1
    if identity.mfa_failed_attempts >= 5:
        from django.utils import timezone
        from datetime import timedelta
        identity.mfa_locked_until = timezone.now() + timedelta(minutes=15)
    identity.save(update_fields=["mfa_failed_attempts", "mfa_locked_until", "updated_at"])
    return False


def is_mfa_locked(identity: Identity) -> bool:
    """Check if MFA is currently locked for this identity."""
    from django.utils import timezone
    if identity.mfa_locked_until and identity.mfa_locked_until > timezone.now():
        return True
    return False


def disable_mfa(identity: Identity) -> None:
    """Disable MFA for an identity (admin action or user request)."""
    identity.mfa_enabled = False
    identity.mfa_secret = ""
    identity.mfa_recovery_codes = []
    identity.mfa_failed_attempts = 0
    identity.mfa_locked_until = None
    identity.save(update_fields=["mfa_enabled", "mfa_secret", "mfa_recovery_codes", "mfa_failed_attempts", "mfa_locked_until", "updated_at"])

    # Delete TOTPDevice
    TOTPDevice.objects.filter(identity=identity).delete()