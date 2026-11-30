from typing import Optional

from ninja import Schema


class RegisterIn(Schema):
    email: str
    password: str
    name: Optional[str] = ""
    role: str
    orgId: Optional[str] = None


class LoginIn(Schema):
    email: str
    password: str


class TokenOut(Schema):
    accessToken: str
    expiresIn: int


class RefreshIn(Schema):
    refreshToken: Optional[str] = None


class UpdateProfileIn(Schema):
    name: Optional[str] = None
    contactNo: Optional[str] = None


class UserProfileOut(Schema):
    id: str
    email: str
    role: str
    name: Optional[str] = None
    orgId: Optional[str] = None
    emailVerified: bool
    isVerified: Optional[bool] = None
    accountStatus: str
    permissions: list[str] = []


# ---------------------------------------------------------------------------
# Password management
# ---------------------------------------------------------------------------

class ChangePasswordIn(Schema):
    currentPassword: str
    newPassword: str


class PasswordResetRequestIn(Schema):
    email: str


class PasswordResetConfirmIn(Schema):
    uid: str
    token: str
    newPassword: str


# ---------------------------------------------------------------------------
# Admin-invite flow
# ---------------------------------------------------------------------------

class InviteIn(Schema):
    email: str
    name: Optional[str] = ""
    role: str
    orgId: Optional[str] = None
    password: Optional[str] = None


class InviteBatchIn(Schema):
    invites: list[InviteIn]


class InviteBatchResultOut(Schema):
    email: str
    success: bool
    error: Optional[str] = None
    id: Optional[str] = None
    emailSent: bool = False


class InviteVerifyOut(Schema):
    email: str
    name: Optional[str] = None


class InviteAcceptIn(Schema):
    token: str
    password: str


class SetPasswordIn(Schema):
    token: str
    password: str


class ResendInviteIn(Schema):
    userId: str


class UserListOut(Schema):
    id: str
    email: str
    name: Optional[str] = None
    role: str
    orgId: Optional[str] = None
    isActive: bool
    isRevoked: bool = False
    createdAt: str
