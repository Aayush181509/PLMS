from ninja import Schema


class PermissionModuleOut(Schema):
    module: str
    permissions: list[str]


class RolePermissionOut(Schema):
    role: str
    permissions: list[str]
    isOverridden: bool


class RoleDetailOut(Schema):
    role: str
    permissions: list[str]
    isOverridden: bool
    defaults: list[str]


class RolePermissionUpdateIn(Schema):
    permissions: list[str]


class UserPermissionOut(Schema):
    userId: str
    email: str
    name: str | None = None
    role: str
    rolePermissions: list[str]
    granted: list[str]
    revoked: list[str]
    effectivePermissions: list[str]


class UserPermissionUpdateIn(Schema):
    granted: list[str]
    revoked: list[str]
