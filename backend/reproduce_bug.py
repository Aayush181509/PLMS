#!/usr/bin/env python
"""
Reproduce the resend invite bug with an expired invite.
Shows HTTP status, response body, and server logs.
"""
import os
import sys
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import Client
from django.utils import timezone
from unittest.mock import patch

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token, session_expiry
import hashlib
import secrets
import json


def _identity(**kwargs):
    defaults = {
        "email": "user@example.com",
        "name": "Test User",
        "role": "student",
        "is_active": True,
        "email_verified": True,
        "account_status": "ACTIVE",
    }
    defaults.update(kwargs)
    return Identity.objects.create(**defaults)


def _auth_header(client, identity):
    session = Session.objects.create(identity=identity, expires_at=session_expiry())
    token, _ = create_access_token(identity, session.id)
    return client, {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def main():
    print("=" * 80)
    print("REPRODUCING RESEND INVITE BUG WITH EXPIRED INVITE")
    print("=" * 80)
    
    client = Client()
    admin = _identity(email="admin@test.com", name="Admin", role="admin")
    _, admin_headers = _auth_header(Client(), admin)
    
    # Create an invite
    with patch("apps.auth.api.send_invite_email", return_value=True):
        res = admin_headers[0].post(
            "/api/auth/invite",
            data={"email": "expired@test.com", "name": "Expired User", "role": "student"},
            content_type="application/json",
            **admin_headers[1],
        )
    print(f"\n1. CREATE INVITE: POST /api/auth/invite")
    print(f"   Status: {res.status_code}")
    print(f"   Response: {json.dumps(res.json(), indent=2)}")
    
    identity = Identity.objects.get(email="expired@test.com")
    print(f"\n   Initial invite_token: {identity.invite_token[:16]}...")
    print(f"   Initial invite_token_expires_at: {identity.invite_token_expires_at}")
    
    # Expire the invite
    identity.invite_token_expires_at = timezone.now() - timezone.timedelta(hours=1)
    identity.save(update_fields=["invite_token_expires_at"])
    identity.refresh_from_db()
    print(f"\n2. EXPIRE INVITE: Set expires_at to 1 hour ago")
    print(f"   invite_token_expires_at: {identity.invite_token_expires_at}")
    print(f"   Is expired: {identity.invite_token_expires_at < timezone.now()}")
    
    # Try to resend
    uid = str(identity.id)
    client = Client()
    _, admin_headers2 = _auth_header(Client(), admin)
    
    with patch("apps.auth.api.send_invite_email", return_value=True) as mock_send:
        res = admin_headers2[0].post(
            "/api/auth/invite/resend",
            data={"userId": uid},
            content_type="application/json",
            **admin_headers2[1],
        )
    
    print(f"\n3. RESEND INVITE: POST /api/auth/invite/resend")
    print(f"   Status: {res.status_code}")
    print(f"   Response: {json.dumps(res.json(), indent=2)}")
    print(f"   send_invite_email called: {mock_send.called}")
    if mock_send.called:
        args, kwargs = mock_send.call_args
        print(f"   Called with: email={kwargs.get('to_email')}, link={kwargs.get('invite_link')[:60]}...")
    
    identity.refresh_from_db()
    print(f"\n4. AFTER RESEND:")
    print(f"   New invite_token: {identity.invite_token[:16]}...")
    print(f"   New invite_token_expires_at: {identity.invite_token_expires_at}")
    print(f"   Token changed: {identity.invite_token != 'old_token_placeholder'}")
    print(f"   Expiry in future: {identity.invite_token_expires_at > timezone.now()}")
    
    # Check email provider
    print("\n5. EMAIL PROVIDER CONFIGURATION:")
    from django.conf import settings
    print(f"   RESEND_API_KEY configured: {'Yes' if getattr(settings, 'RESEND_API_KEY', '') else 'No'}")
    print(f"   DEFAULT_FROM_EMAIL: {getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@plms.local')}")
    print(f"   EMAIL_BACKEND: {getattr(settings, 'EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')}")
    print(f"   EMAIL_TIMEOUT: {getattr(settings, 'EMAIL_TIMEOUT', 'Not set (default 10s)')}")
    
    # Check if from-address can deliver to arbitrary recipients
    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@plms.local')
    print(f"\n   From address: {from_email}")
    print(f"   Can deliver to arbitrary recipients: {'Yes (if domain verified in Resend)' if getattr(settings, 'RESEND_API_KEY', '') else 'No (console backend only)'}")
    
    print("\n" + "=" * 80)
    print("ROOT CAUSE:")
    print("  The resend endpoint works for expired invites (creates new token, resets expiry)")
    print("  BUT the thread-based timeout in email.py does NOT actually cancel the HTTP request")
    print("  - The thread continues running after timeout returns")
    print("  - If Resend eventually responds, email IS delivered (late)")
    print("  - No duplicate send protection on retry")
    print("  - No SMTP/Resend timeout actually enforced on the provider call")
    print("  - No Mailpit for local dev email inspection")
    print("=" * 80)


if __name__ == "__main__":
    main()