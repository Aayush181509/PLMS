import base64
import binascii
import hashlib
import json
from typing import Optional
import secrets
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, unquote, urlencode

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.generic import TemplateView

from apps.auth.models import Identity
from apps.oidc.models import AuthorizationCode, IdPSession, OIDCClient, OIDCKey, OIDCToken
from apps.auth.tokens import create_access_token


def get_active_signing_key() -> OIDCKey:
    """Get the active signing key, create one if none exists."""
    key = OIDCKey.objects.filter(is_active=True).first()
    if key is None:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()
        kid = secrets.token_urlsafe(16)
        key = OIDCKey.objects.create(
            kid=kid,
            private_key_pem=private_pem,
            public_key_pem=public_pem,
            algorithm="RS256",
            is_active=True,
        )
    return key


def get_issuer_url(request=None) -> str:
    """Get the issuer URL from OIDC_ISSUER_URL setting only."""
    issuer = getattr(settings, "OIDC_ISSUER_URL", "")
    if issuer:
        return issuer.rstrip("/")
    return "http://localhost:8000"


IDP_COOKIE_KEY = "__Host-plms_idp"


def _idp_cookie_name():
    return "plms_idp" if settings.DEBUG else IDP_COOKIE_KEY


def _user_is_eligible(user) -> bool:
    if user is None or not user.is_active:
        return False
    if user.account_status != "ACTIVE":
        return False
    if not user.email_verified:
        return False
    return True


def _idp_idle_minutes():
    return int(getattr(settings, "IDP_SESSION_IDLE_MINUTES", 30))


def _idp_absolute_hours():
    return int(getattr(settings, "IDP_SESSION_ABSOLUTE_HOURS", 8))


def _trusted_proxies():
    return getattr(settings, "TRUSTED_PROXIES", [])


def _set_idp_cookie(response, raw_value):
    cookie_name = _idp_cookie_name()
    response.set_cookie(
        cookie_name,
        raw_value,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="Lax",
        max_age=_idp_absolute_hours() * 3600,
        path="/",
    )
    return response


def _clear_idp_cookie(response):
    response.delete_cookie("plms_idp", path="/")
    response.delete_cookie("__Host-plms_idp", path="/")
    return response


def _issue_idp_session(identity, pmls_session, request):
    import secrets
    from datetime import timedelta

    raw = secrets.token_urlsafe(32)
    hashed = hashlib.sha256(raw.encode()).hexdigest()
    now = timezone.now()
    IdPSession.objects.create(
        identity=identity,
        pmls_session=pmls_session,
        token_hash=hashed,
        expires_at=now + timedelta(minutes=_idp_idle_minutes()),
        absolute_expires_at=now + timedelta(hours=_idp_absolute_hours()),
    )
    return raw


def _get_user_from_idp_session(request):
    from django.utils import timezone
    from datetime import timedelta

    raw = request.COOKIES.get(_idp_cookie_name())
    if not raw:
        return None, None
    hashed = hashlib.sha256(raw.encode()).hexdigest()
    idp_session = IdPSession.objects.filter(token_hash=hashed, revoked_at__isnull=True).first()
    if idp_session is None or not idp_session.is_active:
        if idp_session is not None:
            idp_session.revoke("EXPIRED")
        return None, None
    identity = idp_session.identity
    # eligibility
    if not identity.email_verified or not identity.is_active or identity.account_status != "ACTIVE":
        return None, None
    if identity.account_status == "LOCKED":
        return None, None
    # update idle
    now = timezone.now()
    idp_session.last_used_at = now
    idp_session.expires_at = now + timedelta(minutes=_idp_idle_minutes())
    idp_session.save(update_fields=["last_used_at", "expires_at"])
    return identity, idp_session


def _revoke_idp_sessions_for_session(pmls_session):
    for s in IdPSession.objects.filter(pmls_session=pmls_session, revoked_at__isnull=True):
        s.revoke("SESSION_REVOKED")


def _revoke_idp_sessions_for_identity(identity):
    for s in IdPSession.objects.filter(identity=identity, revoked_at__isnull=True):
        s.revoke("SESSION_REVOKED")


def _frame_headers(response):
    response["X-Frame-Options"] = "DENY"
    response["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


def _safe_return_to(value) -> Optional[str]:
    if not value or not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return None
    lowered = candidate.lower()
    if "://" in candidate or lowered.startswith("javascript:") or lowered.startswith("data:") or lowered.startswith("vbscript:"):
        return None
    if candidate.startswith("//") or candidate.startswith("/" + chr(92)) or chr(92) in candidate:
        return None
    if not candidate.startswith("/"):
        return None
    first_segment = candidate.split("/", 1)[0]
    if ":" in first_segment:
        return None
    return candidate


class DiscoveryView(View):
    """OpenID Connect Discovery Document (.well-known/openid-configuration)"""

    def get(self, request):
        issuer = get_issuer_url()
        return JsonResponse(
            {
                "issuer": issuer,
                "authorization_endpoint": f"{issuer}/oidc/authorize",
                "token_endpoint": f"{issuer}/oidc/token",
                "jwks_uri": f"{issuer}/oidc/jwks",
                "userinfo_endpoint": f"{issuer}/oidc/userinfo",
                "end_session_endpoint": f"{issuer}/oidc/logout",
                "scopes_supported": ["openid", "profile", "email"],
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"],
                "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
                "claims_supported": [
                    "sub",
                    "email",
                    "email_verified",
                    "name",
                    "preferred_username",
                ],
                "code_challenge_methods_supported": ["S256", "plain"],
            },
            json_dumps_params={"indent": 2},
        )


class JWKSView(View):
    """JSON Web Key Set endpoint"""

    def get(self, request):
        keys = OIDCKey.objects.filter(is_active=True)
        return JsonResponse(
            {"keys": [key.get_jwk() for key in keys]},
            json_dumps_params={"indent": 2},
        )


class ResumeView(View):
    def get(self, request, token):
        pending = request.session.get("oidc_pending_auth_requests", {})
        data = pending.get(token)
        if not data:
            return HttpResponseBadRequest("Invalid or expired resume token")
        # one-time use
        del pending[token]
        request.session["oidc_pending_auth_requests"] = pending
        request.session.modified = True
        ordered = {"client_id": data["client_id"], **{k: v for k, v in data.items() if k != "client_id"}}
        return HttpResponseRedirect(f"/oidc/authorize?{urlencode(ordered)}")


@method_decorator(csrf_protect, name="dispatch")
class AuthorizationView(View):
    """OAuth 2.0 Authorization Endpoint (Authorization Code Flow with PKCE)"""

    def get(self, request):
        # Validate required parameters
        client_id = request.GET.get("client_id")
        redirect_uri = request.GET.get("redirect_uri")
        response_type = request.GET.get("response_type", "code")
        scope = request.GET.get("scope", "openid profile email")
        state = request.GET.get("state", "")
        code_challenge = request.GET.get("code_challenge", "")
        code_challenge_method = request.GET.get("code_challenge_method", "")
        nonce = request.GET.get("nonce", "")
        prompt = request.GET.get("prompt", "")
        max_age = request.GET.get("max_age", "")

        # Validate client
        try:
            client = OIDCClient.objects.get(client_id=client_id, is_active=True)
        except OIDCClient.DoesNotExist:
            return self._error_redirect(None, "invalid_client", "Invalid client_id", state)

        # Validate redirect_uri
        if not redirect_uri or not client.check_redirect_uri(redirect_uri):
            return self._error_redirect(None, "invalid_request", "Invalid redirect_uri", state)

        # Validate response_type
        if response_type != "code" or not client.check_response_type(response_type):
            return self._error_redirect(redirect_uri, "unsupported_response_type", "Only 'code' response type supported", state)

        # Validate scope
        if not client.check_scope(scope):
            return self._error_redirect(redirect_uri, "invalid_scope", "Requested scope not allowed", state)

        # Validate PKCE (S256 required)
        if not code_challenge or code_challenge_method != "S256":
            return self._error_redirect(redirect_uri, "invalid_request", "PKCE with S256 is required", state)

        # state and nonce required
        if not state:
            return self._error_redirect(redirect_uri, "invalid_request", "state is required", state)
        if not nonce:
            return self._error_redirect(redirect_uri, "invalid_request", "nonce is required", state)

        # Check if user is authenticated
        force_login = prompt == "login"
        idp_session = None
        user = None
        if not force_login:
            user, idp_session = _get_user_from_idp_session(request)
            if user is None and not force_login and not request.COOKIES.get(_idp_cookie_name()):
                user = self._get_user_from_session(request)
        if user is None and not force_login and not request.COOKIES.get(_idp_cookie_name()):
            user = self._get_user_from_jwt(request)

        # max_age handling
        if user is not None and max_age and idp_session is not None:
            try:
                max_age_int = int(max_age)
            except ValueError:
                max_age_int = 0
            from django.utils import timezone as _tz
            auth_time = getattr(idp_session, "authenticated_at", idp_session.created_at if hasattr(idp_session, "created_at") else None)
            # IdPSession has no created_at; use authenticated_at
            auth_time = idp_session.authenticated_at
            if (_tz.now() - auth_time).total_seconds() > max_age_int:
                if prompt == "none":
                    return self._error_redirect(redirect_uri, "login_required", "max_age exceeded", state)
                user = None

        if user is None:
            if prompt == "none":
                return self._error_redirect(redirect_uri, "login_required", "login required", state)
            # Preserve full authorize request server-side
            import secrets as _secrets
            resume_token = _secrets.token_urlsafe(16)
            request.session["oidc_pending_auth_requests"] = request.session.get("oidc_pending_auth_requests", {})
            request.session["oidc_pending_auth_requests"][resume_token] = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": response_type,
                "scope": scope,
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": code_challenge_method,
                "nonce": nonce,
            }
            request.session.modified = True
            login_url = f"{getattr(settings, 'FRONTEND_URL', 'http://localhost:5173')}/login"
            params = {"return_to": f"/oidc/resume/{resume_token}"}
            return HttpResponseRedirect(f"{login_url}?{urlencode(params)}")

        # Enforce account eligibility for OIDC (verified email, active, not locked)
        if not user.email_verified:
            return self._error_redirect(
                redirect_uri, "access_denied", "email_verified", state
            )
        from apps.auth.totp import is_mfa_locked, verify_mfa

        if not user.is_active or user.account_status != "ACTIVE":
            return self._error_redirect(
                redirect_uri, "access_denied", "account_inactive", state
            )
        if user.account_status == "LOCKED":
            return self._error_redirect(
                redirect_uri, "access_denied", "account_locked", state
            )

        # MFA check: if user requires MFA and has it enabled, require challenge
        if user.check_mfa_required():
            if is_mfa_locked(user):
                return self._error_redirect(redirect_uri, "access_denied", "mfa_locked", state)
            
            # Check if this is an MFA challenge submission
            if request.method == "POST" and request.POST.get("mfa_token"):
                mfa_token = request.POST.get("mfa_token")
                recovery_code = request.POST.get("recovery_code")
                
                if verify_mfa(user, token=mfa_token, recovery_code=recovery_code):
                    # MFA successful, store in session and continue
                    request.session["mfa_verified"] = True
                    request.session["mfa_verified_at"] = str(timezone.now())
                    return self._continue_after_mfa(request, user, client_id, redirect_uri, scope, state, code_challenge, code_challenge_method, nonce)
                else:
                    return self._render_mfa_challenge_page(request, client, scope, error="Invalid MFA token or recovery code")
            
            # Show MFA challenge page
            return self._render_mfa_challenge_page(request, client, scope)

        # Store auth request in session for POST confirmation
        request.session["oidc_auth_request"] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
            "nonce": nonce,
            "user_id": str(user.id),
            "idp_session_id": str(idp_session.id) if idp_session is not None else None,
        }

        # prompt=none: no UI; issue code directly for trusted clients
        if prompt == "none":
            if client.is_trusted or client.client_id in getattr(settings, "OIDC_TRUSTED_CLIENTS", []):
                return self._issue_code_direct(request, client, user, redirect_uri, scope, state, code_challenge, code_challenge_method, nonce)
            return self._error_redirect(redirect_uri, "consent_required", "consent required", state)

        # Render consent page (or auto-approve for first-party clients)
        resp = self._render_consent_page(request, client, scope)
        return _frame_headers(resp)

    def post(self, request):
        # Handle consent form submission
        auth_request = request.session.get("oidc_auth_request")
        if not auth_request:
            return HttpResponseBadRequest("No pending authorization request")

        action = request.POST.get("action")
        if action != "allow":
            # User denied consent
            redirect_uri = auth_request["redirect_uri"]
            state = auth_request["state"]
            return self._error_redirect(redirect_uri, "access_denied", "User denied consent", state)

        # Generate authorization code
        user = Identity.objects.filter(id=auth_request["user_id"]).first()
        if not user:
            return HttpResponseBadRequest("User not found")

        # Re-check eligibility at issuance time
        if not user.email_verified or not user.is_active or user.account_status != "ACTIVE" or user.account_status == "LOCKED":
            redirect_uri = auth_request["redirect_uri"]
            state = auth_request["state"]
            return self._error_redirect(redirect_uri, "access_denied", "account ineligible", state)

        # Verify linked PMLS session still active
        idp_session_id = auth_request.get("idp_session_id")
        if idp_session_id:
            idp_session = IdPSession.objects.filter(id=idp_session_id).first()
            if idp_session is None or not idp_session.is_active:
                redirect_uri = auth_request["redirect_uri"]
                state = auth_request["state"]
                return self._error_redirect(redirect_uri, "access_denied", "session revoked", state)

        client = OIDCClient.objects.get(client_id=auth_request["client_id"])
        raw_code = secrets.token_urlsafe(32)
        code = hashlib.sha256(raw_code.encode()).hexdigest()
        expires_at = timezone.now() + timedelta(seconds=60)

        AuthorizationCode.objects.create(
            code=code,
            client=client,
            user=user,
            redirect_uri=auth_request["redirect_uri"],
            scope=auth_request["scope"],
            code_challenge=auth_request["code_challenge"],
            code_challenge_method=auth_request["code_challenge_method"],
            nonce=auth_request["nonce"],
            expires_at=expires_at,
        )

        # Clear session
        del request.session["oidc_auth_request"]

        # Redirect back to client
        redirect_uri = auth_request["redirect_uri"]
        params = {"code": raw_code}
        if auth_request["state"]:
            params["state"] = auth_request["state"]
        return HttpResponseRedirect(f"{redirect_uri}?{urlencode(params)}")

    def _issue_code_direct(self, request, client, user, redirect_uri, scope, state, code_challenge, code_challenge_method, nonce):
        import secrets as _secrets
        raw_code = _secrets.token_urlsafe(32)
        code = hashlib.sha256(raw_code.encode()).hexdigest()
        expires_at = timezone.now() + timedelta(seconds=60)
        AuthorizationCode.objects.create(
            code=code,
            client=client,
            user=user,
            redirect_uri=redirect_uri,
            scope=scope,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            nonce=nonce,
            expires_at=expires_at,
        )
        params = {"code": raw_code}
        if state:
            params["state"] = state
        return HttpResponseRedirect(f"{redirect_uri}?{urlencode(params)}")

    def _get_user_from_session(self, request) -> Identity | None:
        # Try to get user from Django session (cookie-based)
        from apps.auth.models import Session
        session_id = request.session.get("plms_session_id")
        if session_id:
            session = Session.objects.filter(id=session_id, revoked_at__isnull=True).first()
            if session and session.is_active:
                return session.identity
        return None

    def _get_user_from_jwt(self, request) -> Identity | None:
        # Try to get user from JWT Bearer token (PLMS frontend auth)
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith("Bearer "):
            return None
        access_token = auth_header[7:]
        try:
            import jwt as pyjwt
            from django.conf import settings
            payload = pyjwt.decode(
                access_token,
                settings.JWT_SECRET,
                algorithms=[settings.JWT_ALGORITHM],
                issuer=settings.JWT_ISSUER,
                audience=settings.JWT_AUDIENCE,
            )
        except pyjwt.PyJWTError:
            return None
        if payload.get("typ") != "access":
            return None
        from apps.auth.models import Identity, Session
        session_id = payload.get("sid")
        session = Session.objects.filter(id=session_id).first()
        if session is None or not session.is_active:
            return None
        identity = Identity.objects.filter(id=payload.get("sub")).first()
        if identity is None:
            return None
        return identity

    def _render_consent_page(self, request, client: OIDCClient, scope: str):
        """Render the consent page (or auto-approve for trusted clients)."""
        trusted_clients = getattr(settings, "OIDC_TRUSTED_CLIENTS", [])
        if client.is_trusted or client.client_id in trusted_clients:
            # Auto-approve and redirect to POST handler
            from django.template.loader import render_to_string
            html = render_to_string(
                "oidc/auto_consent.html",
                {"action_url": request.path, "client": client, "scope": scope},
                request=request,
            )
            return HttpResponse(html)

        # Render consent page
        from django.template.loader import render_to_string
        html = render_to_string(
            "oidc/consent.html",
            {"client": client, "scope": scope, "action_url": request.path},
            request=request,
        )
        return HttpResponse(html)

    def _render_mfa_challenge_page(self, request, client: OIDCClient, scope: str, error: str = None):
        """Render the MFA challenge page."""
        from django.template.loader import render_to_string
        html = render_to_string(
            "oidc/mfa_challenge.html",
            {
                "client": client,
                "scope": scope,
                "action_url": request.path,
                "error": error,
            },
            request=request,
        )
        return HttpResponse(html)

    def _continue_after_mfa(self, request, user, client_id, redirect_uri, scope, state, code_challenge, code_challenge_method, nonce):
        """Continue authorization after successful MFA verification."""
        # Clear MFA verified flag
        request.session.pop("mfa_verified", None)
        request.session.pop("mfa_verified_at", None)
        
        # Store auth request in session for POST confirmation
        request.session["oidc_auth_request"] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scope,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": code_challenge_method,
            "nonce": nonce,
            "user_id": str(user.id),
        }
        
        # Render consent page (or auto-approve for first-party clients)
        from apps.oidc.models import OIDCClient
        try:
            client = OIDCClient.objects.get(client_id=client_id, is_active=True)
        except OIDCClient.DoesNotExist:
            return self._error_redirect(redirect_uri, "invalid_client", "Invalid client_id", state)

        return self._render_consent_page(request, client, scope)

    def _error_redirect(self, redirect_uri: str, error: str, description: str, state: str) -> HttpResponseRedirect:
        if not redirect_uri:
            resp = HttpResponseBadRequest(f"{error}: {description}")
            return _frame_headers(resp)
        params = {"error": error, "error_description": description}
        if state:
            params["state"] = state
        resp = HttpResponseRedirect(f"{redirect_uri}?{urlencode(params)}")
        return _frame_headers(resp)


@method_decorator(csrf_exempt, name="dispatch")
class TokenView(View):
    """OAuth 2.0 Token Endpoint"""

    @staticmethod
    def _client_credentials(request):
        """client_secret_basic (Authorization header) or client_secret_post (body)."""
        auth = request.META.get("HTTP_AUTHORIZATION", "")
        if auth.startswith("Basic "):
            try:
                decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError):
                return None, None
            client_id, sep, secret = decoded.partition(":")
            if not sep:
                return None, None
            # RFC 6749 section 2.3.1: both parts are form-urlencoded before encoding
            return unquote(client_id), unquote(secret)
        return request.POST.get("client_id"), request.POST.get("client_secret")

    def post(self, request):
        grant_type = request.POST.get("grant_type")

        if grant_type == "authorization_code":
            return self._handle_authorization_code(request)
        elif grant_type == "refresh_token":
            return self._handle_refresh_token(request)
        else:
            return JsonResponse(
                {"error": "unsupported_grant_type", "error_description": "Only authorization_code and refresh_token supported"},
                status=400,
            )

    def _handle_authorization_code(self, request):
        # Client authentication
        client_id, client_secret = self._client_credentials(request)
        code = request.POST.get("code")
        redirect_uri = request.POST.get("redirect_uri")
        code_verifier = request.POST.get("code_verifier", "")

        if not all([client_id, client_secret, code, redirect_uri]):
            return JsonResponse(
                {"error": "invalid_request", "error_description": "Missing required parameters"},
                status=400,
            )

        try:
            client = OIDCClient.objects.get(client_id=client_id, is_active=True)
        except OIDCClient.DoesNotExist:
            return JsonResponse(
                {"error": "invalid_client", "error_description": "Invalid client credentials"},
                status=401,
            )

        import hmac
        if not hmac.compare_digest(client.client_secret, client_secret or ""):
            return JsonResponse(
                {"error": "invalid_client", "error_description": "Invalid client credentials"},
                status=401,
            )

        try:
            hashed_code = hashlib.sha256(code.encode()).hexdigest()
            auth_code = AuthorizationCode.objects.get(code=hashed_code, client=client, is_used=False)
        except AuthorizationCode.DoesNotExist:
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "Invalid or expired authorization code"},
                status=400,
            )

        if auth_code.is_expired():
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "Authorization code expired"},
                status=400,
            )

        if auth_code.redirect_uri != redirect_uri:
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "Redirect URI mismatch"},
                status=400,
            )

        # Verify PKCE
        if auth_code.code_challenge and not auth_code.verify_pkce(code_verifier):
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "PKCE verification failed"},
                status=400,
            )

        if not _user_is_eligible(auth_code.user):
            auth_code.is_used = True
            auth_code.save(update_fields=["is_used"])
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "User is not eligible for token issuance"},
                status=400,
            )

        # Mark code as used
        auth_code.is_used = True
        auth_code.save(update_fields=["is_used"])

        # Generate tokens
        return self._generate_tokens(client, auth_code.user, auth_code.scope, auth_code.nonce)

    def _handle_refresh_token(self, request):
        client_id, client_secret = self._client_credentials(request)
        refresh_token = request.POST.get("refresh_token")

        if not all([client_id, client_secret, refresh_token]):
            return JsonResponse(
                {"error": "invalid_request", "error_description": "Missing required parameters"},
                status=400,
            )

        try:
            client = OIDCClient.objects.get(client_id=client_id, is_active=True)
        except OIDCClient.DoesNotExist:
            return JsonResponse(
                {"error": "invalid_client", "error_description": "Invalid client credentials"},
                status=401,
            )

        import hmac
        if not hmac.compare_digest(client.client_secret, client_secret or ""):
            return JsonResponse(
                {"error": "invalid_client", "error_description": "Invalid client credentials"},
                status=401,
            )

        try:
            hashed_refresh = hashlib.sha256(refresh_token.encode()).hexdigest()
            token_obj = OIDCToken.objects.get(
                token=hashed_refresh, client=client, token_type="refresh", is_revoked=False
            )
        except OIDCToken.DoesNotExist:
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "Invalid refresh token"},
                status=400,
            )

        if token_obj.is_expired():
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "Refresh token expired"},
                status=400,
            )

        if not _user_is_eligible(token_obj.user):
            token_obj.is_revoked = True
            token_obj.save(update_fields=["is_revoked"])
            return JsonResponse(
                {"error": "invalid_grant", "error_description": "User is not eligible for token issuance"},
                status=400,
            )

        # Revoke old refresh token (rotation)
        token_obj.is_revoked = True
        token_obj.save(update_fields=["is_revoked"])

        # Generate new tokens
        return self._generate_tokens(client, token_obj.user, token_obj.scope, "")

    def _generate_tokens(self, client: OIDCClient, user: Identity, scope: str, nonce: str):
        key = get_active_signing_key()
        now = timezone.now()
        access_expires = now + timedelta(minutes=15)
        refresh_expires = now + timedelta(days=7)

        # Create access token (JWT)
        import jwt
        issuer = get_issuer_url()
        access_payload = {
            "iss": issuer,
            "sub": str(user.id),
            "aud": client.client_id,
            "iat": int(now.timestamp()),
            "exp": int(access_expires.timestamp()),
            "scope": scope,
            "sid": str(uuid.uuid4()),
        }
        access_token = jwt.encode(access_payload, key.private_key_pem, algorithm="RS256", headers={"kid": key.kid})

        # Create ID token
        id_payload = {
            "iss": issuer,
            "sub": str(user.id),
            "aud": client.client_id,
            "iat": int(now.timestamp()),
            "exp": int(access_expires.timestamp()),
            "email": user.email,
            "email_verified": user.email_verified,
            "name": user.name,
            "preferred_username": user.email.split("@")[0],
        }
        if nonce:
            id_payload["nonce"] = nonce
        id_token = jwt.encode(id_payload, key.private_key_pem, algorithm="RS256", headers={"kid": key.kid})

        # Create refresh token (opaque)
        refresh_token = secrets.token_urlsafe(32)
        refresh_hash = hashlib.sha256(refresh_token.encode()).hexdigest()

        OIDCToken.objects.create(
            token=refresh_hash,
            token_type="refresh",
            client=client,
            user=user,
            scope=scope,
            expires_at=refresh_expires,
        )

        return JsonResponse(
            {
                "access_token": access_token,
                "token_type": "Bearer",
                "expires_in": 900,
                "refresh_token": refresh_token,
                "id_token": id_token,
                "scope": scope,
            }
        )


class UserInfoView(View):
    """OpenID Connect UserInfo Endpoint"""

    def get(self, request):
        # Validate Bearer token
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith("Bearer "):
            return JsonResponse(
                {"error": "invalid_token", "error_description": "Missing or invalid Authorization header"},
                status=401,
            )

        access_token = auth_header[7:]

        try:
            import jwt
            unverified = jwt.decode(access_token, options={"verify_signature": False})
        except jwt.PyJWTError as e:
            return JsonResponse({"error": "invalid_token", "error_description": str(e)}, status=401)

        aud = unverified.get("aud")
        if aud not in OIDCClient.objects.filter(is_active=True).values_list("client_id", flat=True):
            return JsonResponse({"error": "invalid_token", "error_description": "Unknown audience"}, status=401)

        header = jwt.get_unverified_header(access_token)
        key = OIDCKey.objects.filter(kid=header.get("kid")).first() or get_active_signing_key()

        try:
            payload = jwt.decode(
                access_token,
                key.public_key_pem,
                algorithms=["RS256"],
                issuer=get_issuer_url(),
                audience=aud,
            )
        except jwt.PyJWTError as e:
            return JsonResponse({"error": "invalid_token", "error_description": str(e)}, status=401)

        # Get user
        user_id = payload.get("sub")
        try:
            user = Identity.objects.get(id=user_id)
        except Identity.DoesNotExist:
            return JsonResponse(
                {"error": "invalid_token", "error_description": "User not found"},
                status=401,
            )

        # Return claims based on scope
        scope = payload.get("scope", "")
        claims = {"sub": str(user.id)}

        if "email" in scope:
            claims["email"] = user.email
            claims["email_verified"] = user.email_verified
        if "profile" in scope:
            claims["name"] = user.name
            claims["preferred_username"] = user.email.split("@")[0]

        return JsonResponse(claims)


@method_decorator(csrf_protect, name="dispatch")
class LogoutView(View):
    """OpenID Connect End Session Endpoint (POST only, CSRF protected)"""

    def get(self, request):
        return HttpResponse(status=405)

    def post(self, request):
        id_token_hint = request.POST.get("id_token_hint") or request.GET.get("id_token_hint")
        post_logout_redirect_uri = request.POST.get("post_logout_redirect_uri") or request.GET.get("post_logout_redirect_uri")
        state = request.POST.get("state") or request.GET.get("state")

        # Only redirect to addresses registered by an active client (no open redirect).
        if post_logout_redirect_uri:
            allowed = {
                uri
                for uris in OIDCClient.objects.filter(is_active=True).values_list("post_logout_redirect_uris", flat=True)
                for uri in (uris or [])
            }
            if post_logout_redirect_uri not in allowed:
                post_logout_redirect_uri = None

        # Revoke IdP sessions for current user if present
        raw = request.COOKIES.get(_idp_cookie_name())
        if raw:
            hashed = hashlib.sha256(raw.encode()).hexdigest()
            idp_session = IdPSession.objects.filter(token_hash=hashed).first()
            if idp_session is not None:
                idp_session.revoke("LOGOUT")
                if idp_session.pmls_session is not None:
                    idp_session.pmls_session.revoked_at = timezone.now()
                    idp_session.pmls_session.revoke_reason = "LOGOUT"
                    idp_session.pmls_session.save(update_fields=["revoked_at", "revoke_reason"])
        # Clear Django session
        if hasattr(request, "session"):
            request.session.flush()

        resp = None
        if post_logout_redirect_uri:
            params = {}
            if state:
                params["state"] = state
            resp = HttpResponseRedirect(f"{post_logout_redirect_uri}?{urlencode(params)}")
        else:
            from django.template.loader import render_to_string
            html = render_to_string("oidc/logout.html", request=request)
            resp = HttpResponse(html)
        resp = _clear_idp_cookie(resp)
        return _frame_headers(resp)