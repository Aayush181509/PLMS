"""
Resend email helpers for invite, set-password, and password-reset emails.
"""

import logging
from django.conf import settings

logger = logging.getLogger(__name__)

# Default timeout for email sending (seconds)
EMAIL_TIMEOUT = getattr(settings, "EMAIL_TIMEOUT", 10)


def _resend_send(subject: str, html_content: str, text_content: str, to_email: str) -> bool:
    """Send via Resend if configured, otherwise fall back to the Django email backend.

    Returns True only when the email was handed to a working delivery channel
    (Resend accepted it, or the Django backend confirmed the send). Callers must
    check the return value — a False means nothing was delivered.

    When RESEND_API_KEY is configured it is the delivery channel, so a Resend
    failure returns False instead of silently falling back to the console
    backend (which would mask a real outage). The console/SMTP fallback is used
    only when no Resend key is set (local dev).
    """
    api_key = getattr(settings, "RESEND_API_KEY", "")
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@plms.local")

    if api_key:
        try:
            import resend
            from resend.http_client_requests import RequestsClient

            # Create a custom RequestsClient with explicit timeout to prevent hanging
            # Resend SDK uses RequestsClient (requests library) by default for sync calls
            custom_client = RequestsClient(timeout=EMAIL_TIMEOUT)

            # Configure Resend with custom client
            resend.api_key = api_key
            # Override the default HTTP client to enforce timeout
            original_client = resend.default_http_client
            resend.default_http_client = custom_client

            params = {
                "from": from_email,
                "to": [to_email],
                "subject": subject,
                "html": html_content,
                "text": text_content,
            }
            result = resend.Emails.send(params)
            email_id = result.get("id", "unknown") if isinstance(result, dict) else "unknown"
            logger.info("Email sent to %s via Resend (id: %s)", to_email, email_id)
            return True
        except ImportError:
            logger.error("resend package is not installed — run: pip install resend")
        except resend.exceptions.ResendError as e:
            if "timeout" in str(e).lower() or "timed out" in str(e).lower():
                logger.error("Resend send timed out after %ss for %s", EMAIL_TIMEOUT, to_email)
            else:
                logger.error("Resend failed for %s: %s", to_email, str(e))
        except Exception as e:
            logger.error("Resend failed for %s: %s", to_email, str(e))
        finally:
            # Restore default client to avoid cross-request contamination
            try:
                import resend
                resend.default_http_client = original_client
            except Exception:
                pass
        return False

    # No Resend key → Django email backend (console in dev; SMTP in staging/prod).
    # fail_silently=False so backend errors surface and we report failure honestly
    # instead of claiming success for an email that was never sent.
    try:
        from django.core.mail import send_mail
        sent = send_mail(
            subject=subject,
            message=text_content,
            from_email=from_email,
            recipient_list=[to_email],
            html_message=html_content,
            fail_silently=False,
        )
        if sent:
            logger.info("Email sent to %s via Django email backend", to_email)
            return True
        logger.warning("Django email backend reported 0 messages sent for %s", to_email)
    except Exception as e:
        logger.error("Failed to send email to %s via Django backend: %s", to_email, str(e))

    return False


def send_invite_email(to_email: str, user_name: str, invite_link: str) -> bool:
    """
    Send an invite email via Resend (with console/SMTP fallback).
    """
    subject = "You've been invited to PLMS"
    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0;padding:0;background-color:#f4f7fa;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <div style="max-width:480px;margin:40px auto;background:#ffffff;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.08);">
    <div style="background:linear-gradient(135deg,#2563eb,#1d4ed8);padding:32px;text-align:center;">
      <h1 style="color:#ffffff;margin:0;font-size:24px;font-weight:700;">PLMS</h1>
      <p style="color:#bfdbfe;margin:8px 0 0;font-size:14px;">Project Lifecycle Management System</p>
    </div>
    <div style="padding:32px;">
      <h2 style="color:#1e293b;margin:0 0 16px;font-size:20px;">You've been invited!</h2>
      <p style="color:#475569;font-size:15px;line-height:1.6;margin:0 0 24px;">
        Hello <strong>{user_name or to_email}</strong>,
      </p>
      <p style="color:#475569;font-size:15px;line-height:1.6;margin:0 0 24px;">
        You have been invited to join the Project Lifecycle Management System.
        Click the button below to set your password and activate your account.
      </p>
      <div style="text-align:center;margin:0 0 24px;">
        <a href="{invite_link}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;padding:14px 32px;border-radius:8px;font-weight:600;font-size:15px;">
          Set Your Password
        </a>
      </div>
      <p style="color:#94a3b8;font-size:13px;line-height:1.5;margin:0 0 8px;">
        This link expires in 48 hours. If you did not expect this email, you can safely ignore it.
      </p>
      <p style="color:#94a3b8;font-size:13px;line-height:1.5;margin:0;">
        If the button doesn't work, copy and paste this link into your browser:<br>
        <a href="{invite_link}" style="color:#2563eb;word-break:break-all;">{invite_link}</a>
      </p>
    </div>
    <div style="background:#f8fafc;padding:16px 32px;text-align:center;border-top:1px solid #e2e8f0;">
      <p style="color:#94a3b8;font-size:12px;margin:0;">PLMS &mdash; Project Lifecycle Management System</p>
    </div>
  </div>
</body>
</html>
"""

    text_content = (
        f"You've been invited to PLMS!\n\n"
        f"Hello {user_name or to_email},\n\n"
        f"You have been invited to join the Project Lifecycle Management System.\n"
        f"Click the link below to set your password and activate your account:\n\n"
        f"{invite_link}\n\n"
        f"This link expires in 48 hours.\n"
    )

    return _resend_send(subject, html_content, text_content, to_email)


def send_password_reset_email(to_email: str, user_name: str, reset_link: str) -> bool:
    """
    Send a password reset email via Resend (with console/SMTP fallback).
    """
    subject = "Reset Your Password — PLMS"
    html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0;padding:0;background-color:#f4f7fa;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <div style="max-width:480px;margin:40px auto;background:#ffffff;border-radius:12px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.08);">
    <div style="background:linear-gradient(135deg,#2563eb,#1d4ed8);padding:32px;text-align:center;">
      <h1 style="color:#ffffff;margin:0;font-size:24px;font-weight:700;">PLMS</h1>
      <p style="color:#bfdbfe;margin:8px 0 0;font-size:14px;">Project Lifecycle Management System</p>
    </div>
    <div style="padding:32px;">
      <h2 style="color:#1e293b;margin:0 0 16px;font-size:20px;">Password Reset Request</h2>
      <p style="color:#475569;font-size:15px;line-height:1.6;margin:0 0 24px;">
        Hello <strong>{user_name or to_email}</strong>,
      </p>
      <p style="color:#475569;font-size:15px;line-height:1.6;margin:0 0 24px;">
        We received a request to reset your password for your PLMS account.
        Click the button below to reset your password.
      </p>
      <div style="text-align:center;margin:0 0 24px;">
        <a href="{reset_link}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;padding:14px 32px;border-radius:8px;font-weight:600;font-size:15px;">
          Reset Password
        </a>
      </div>
      <p style="color:#94a3b8;font-size:13px;line-height:1.5;margin:0 0 8px;">
        This link expires in 1 hour. If you did not request a password reset, you can safely ignore this email.
      </p>
      <p style="color:#94a3b8;font-size:13px;line-height:1.5;margin:0;">
        If the button doesn't work, copy and paste this link into your browser:<br>
        <a href="{reset_link}" style="color:#2563eb;word-break:break-all;">{reset_link}</a>
      </p>
    </div>
    <div style="background:#f8fafc;padding:16px 32px;text-align:center;border-top:1px solid #e2e8f0;">
      <p style="color:#94a3b8;font-size:12px;margin:0;">PLMS &mdash; Project Lifecycle Management System</p>
    </div>
  </div>
</body>
</html>
"""

    text_content = (
        f"Password Reset Request — PLMS\n\n"
        f"Hello {user_name or to_email},\n\n"
        f"You requested a password reset. Click the link below to reset your password:\n\n"
        f"{reset_link}\n\n"
        f"This link expires in 1 hour. If you did not request this, ignore this email.\n"
    )

    return _resend_send(subject, html_content, text_content, to_email)