import hashlib
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class OIDCClient(models.Model):
    """OpenID Connect Client (Relying Party)"""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    client_id = models.CharField(max_length=100, unique=True, db_index=True)
    client_secret = models.CharField(max_length=255)
    redirect_uris = models.JSONField(default=list)
    post_logout_redirect_uris = models.JSONField(default=list, blank=True)
    grant_types = models.JSONField(default=list)
    response_types = models.JSONField(default=list)
    scope = models.TextField(default="openid profile email")
    is_active = models.BooleanField(default=True)
    is_trusted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "oidc_clients"

    def __str__(self):
        return f"{self.name} ({self.client_id})"

    def check_redirect_uri(self, uri: str) -> bool:
        return uri in self.redirect_uris

    def check_grant_type(self, grant_type: str) -> bool:
        return grant_type in self.grant_types

    def check_response_type(self, response_type: str) -> bool:
        return response_type in self.response_types

    def check_scope(self, scope: str) -> bool:
        requested = set(scope.split())
        allowed = set(self.scope.split())
        return requested.issubset(allowed)


class AuthorizationCode(models.Model):
    """OAuth 2.0 Authorization Code with PKCE support"""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=64, unique=True, db_index=True)
    client = models.ForeignKey(OIDCClient, on_delete=models.CASCADE, related_name="auth_codes")
    user = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="oidc_auth_codes"
    )
    redirect_uri = models.TextField()
    scope = models.TextField()
    code_challenge = models.CharField(max_length=255, blank=True, default="")
    code_challenge_method = models.CharField(max_length=20, blank=True, default="")
    nonce = models.CharField(max_length=255, blank=True, default="")
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "oidc_authorization_codes"

    @staticmethod
    def hash_code(code: str) -> str:
        return hashlib.sha256(code.encode()).hexdigest()

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    def verify_pkce(self, code_verifier: str) -> bool:
        if not self.code_challenge:
            return False
        import hashlib
        import base64

        if self.code_challenge_method == "S256":
            hashed = hashlib.sha256(code_verifier.encode()).digest()
            encoded = base64.urlsafe_b64encode(hashed).decode().rstrip("=")
            return encoded == self.code_challenge
        elif self.code_challenge_method == "plain":
            return code_verifier == self.code_challenge
        return False


class OIDCToken(models.Model):
    """OAuth 2.0 Access Token / Refresh Token"""

    TOKEN_TYPE_CHOICES = [
        ("access", "Access Token"),
        ("refresh", "Refresh Token"),
        ("id", "ID Token"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.CharField(max_length=512, unique=True, db_index=True)
    token_type = models.CharField(max_length=10, choices=TOKEN_TYPE_CHOICES)
    client = models.ForeignKey(OIDCClient, on_delete=models.CASCADE, related_name="tokens")
    user = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="oidc_tokens"
    )
    scope = models.TextField()
    expires_at = models.DateTimeField()
    is_revoked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "oidc_tokens"

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at


class OIDCKey(models.Model):
    """RSA Key pair for signing JWTs (JWKS)"""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kid = models.CharField(max_length=100, unique=True, db_index=True)
    private_key_pem = models.TextField()
    public_key_pem = models.TextField()
    algorithm = models.CharField(max_length=10, default="RS256")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "oidc_keys"

    def __str__(self):
        return f"Key {self.kid} ({self.algorithm})"

    def get_jwk(self) -> dict:
        from cryptography.hazmat.primitives import serialization
        public_key = serialization.load_pem_public_key(self.public_key_pem.encode())
        numbers = public_key.public_numbers()
        import base64

        def int_to_base64url(value: int) -> str:
            byte_length = (value.bit_length() + 7) // 8
            return base64.urlsafe_b64encode(value.to_bytes(byte_length, "big")).decode().rstrip("=")

        return {
            "kty": "RSA",
            "kid": self.kid,
            "use": "sig",
            "alg": self.algorithm,
            "n": int_to_base64url(numbers.n),
            "e": int_to_base64url(numbers.e),
        }


class IdPSession(models.Model):
    """Server-side OIDC IdP session, linked to a PMLS Session."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.ForeignKey(
        "auth.Identity", on_delete=models.CASCADE, related_name="idp_sessions"
    )
    pmls_session = models.ForeignKey(
        "auth.Session", on_delete=models.CASCADE, related_name="idp_sessions", null=True, blank=True
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    authenticated_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    absolute_expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=30, blank=True, null=True)

    class Meta:
        db_table = "oidc_idp_sessions"

    @property
    def is_active(self):
        from django.utils import timezone
        now = timezone.now()
        if self.revoked_at is not None:
            return False
        if self.expires_at <= now:
            return False
        if self.absolute_expires_at <= now:
            return False
        if self.pmls_session is not None and not self.pmls_session.is_active:
            return False
        return True

    def revoke(self, reason=None):
        from django.utils import timezone
        self.revoked_at = timezone.now()
        self.revoke_reason = reason
        self.save(update_fields=["revoked_at", "revoke_reason"])
