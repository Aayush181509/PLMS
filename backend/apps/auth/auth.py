"""
BearerAuth: Django Ninja authentication backend for JWT access tokens.

Frontend sends: Authorization: Bearer <access-token>
Verifies the JWT signature/expiry, then checks the session referenced by
`sid` is still alive (not revoked/expired) — this lets logout take effect
immediately instead of waiting out the access token's TTL, since v1 has
no Redis jti blacklist.
"""

from django.utils import timezone
from ninja.security import HttpBearer

import jwt as pyjwt

from apps.auth.models import Identity, Session
from apps.auth.tokens import decode_access_token


class BearerAuth(HttpBearer):
    def authenticate(self, request, token):
        try:
            payload = decode_access_token(token)
        except pyjwt.PyJWTError:
            return None

        if payload.get("typ") != "access":
            return None

        session_id = payload.get("sid")
        session = Session.objects.filter(id=session_id).first()
        if session is None or not session.is_active:
            return None

        identity = Identity.objects.filter(id=payload.get("sub")).first()
        if identity is None or identity.account_status != "ACTIVE" or not identity.is_active:
            return None

        request.session_obj = session
        return identity
