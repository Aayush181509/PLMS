from collections import OrderedDict

from django.shortcuts import get_object_or_404
from ninja import Router
from ninja.errors import HttpError

from apps.auth.auth import BearerAuth
from apps.auth.models import (
    Identity,
    RolePermissionOverride,
    UserPermissionOverride,
)
from apps.auth.permissions import DEFAULT_ROLE_PERMISSIONS
from apps.auth.roles import require_role
from apps.admin_panel.schemas import (
    PermissionModuleOut,
    RoleDetailOut,
    RolePermissionOut,
    RolePermissionUpdateIn,
    UserPermissionOut,
    UserPermissionUpdateIn,
)

router = Router()

ROLES = ["admin", "organization", "mentor", "faculty", "student"]


# ---------------------------------------------------------------------------
# Permissions catalog
# ---------------------------------------------------------------------------

# Module → permission strings, preserving definition order
_PERMISSION_MODULES: OrderedDict[str, list[str]] = OrderedDict()

for _attr in dir(__import__("apps.auth.permissions", fromlist=["Permission"])):
    pass

# Build modules by parsing the Permission class attributes
from apps.auth.permissions import Permission as _Perm

_MODULE_MAP = OrderedDict()
for _key in dir(_Perm):
    if _key.startswith("_"):
        continue
    _val = getattr(_Perm, _key)
    _module = _val.split(".")[0]
    _MODULE_MAP.setdefault(_module, []).append(_val)


@router.get("/permissions", response=list[PermissionModuleOut], auth=BearerAuth())
@require_role("admin")
def list_permissions(request):
    """Return all available permissions grouped by module."""
    return [{"module": m, "permissions": perms} for m, perms in _MODULE_MAP.items()]


# ---------------------------------------------------------------------------
# Role permissions
# ---------------------------------------------------------------------------

@router.get("/roles", response=list[RolePermissionOut], auth=BearerAuth())
@require_role("admin")
def list_roles(request):
    """Return every role with its effective permissions and override status."""
    result = []
    for role in ROLES:
        override = RolePermissionOverride.objects.filter(role=role).first()
        if override:
            perms = override.permissions
            is_overridden = True
        else:
            perms = DEFAULT_ROLE_PERMISSIONS.get(role, [])
            is_overridden = False
        result.append({"role": role, "permissions": sorted(perms), "isOverridden": is_overridden})
    return result


@router.get("/roles/{role}", response=RoleDetailOut, auth=BearerAuth())
@require_role("admin")
def get_role(request, role: str):
    """Return a single role's permissions, its override status, and the defaults."""
    if role not in ROLES:
        raise HttpError(404, f"Unknown role: {role}")

    override = RolePermissionOverride.objects.filter(role=role).first()
    if override:
        return {
            "role": role,
            "permissions": sorted(override.permissions),
            "isOverridden": True,
            "defaults": sorted(DEFAULT_ROLE_PERMISSIONS.get(role, [])),
        }
    return {
        "role": role,
        "permissions": sorted(DEFAULT_ROLE_PERMISSIONS.get(role, [])),
        "isOverridden": False,
        "defaults": sorted(DEFAULT_ROLE_PERMISSIONS.get(role, [])),
    }


@router.put("/roles/{role}", response=RolePermissionOut, auth=BearerAuth())
@require_role("admin")
def update_role(request, role: str, payload: RolePermissionUpdateIn):
    """Set the permission list for a role (creates or replaces the override row)."""
    if role not in ROLES:
        raise HttpError(404, f"Unknown role: {role}")

    all_valid = set().union(*_MODULE_MAP.values())
    invalid = set(payload.permissions) - all_valid
    if invalid:
        raise HttpError(400, f"Invalid permissions: {', '.join(sorted(invalid))}")

    override, _ = RolePermissionOverride.objects.update_or_create(
        role=role,
        defaults={
            "permissions": sorted(payload.permissions),
            "updated_by": request.auth.email,
        },
    )
    return {"role": role, "permissions": sorted(override.permissions), "isOverridden": True}


@router.post("/roles/{role}/reset", response=RolePermissionOut, auth=BearerAuth())
@require_role("admin")
def reset_role(request, role: str):
    """Delete the override row for a role, reverting to hardcoded defaults."""
    if role not in ROLES:
        raise HttpError(404, f"Unknown role: {role}")

    RolePermissionOverride.objects.filter(role=role).delete()
    return {"role": role, "permissions": sorted(DEFAULT_ROLE_PERMISSIONS.get(role, [])), "isOverridden": False}


# ---------------------------------------------------------------------------
# Per-user permission overrides
# ---------------------------------------------------------------------------

@router.get("/users/{user_id}/permissions", response=UserPermissionOut, auth=BearerAuth())
@require_role("admin")
def get_user_permissions(request, user_id: str):
    """Return a user's role permissions, granted/revoked overrides, and effective set."""
    identity = get_object_or_404(Identity, id=user_id)

    # Role-level permissions (respecting override if present)
    role_override = RolePermissionOverride.objects.filter(role=identity.role).first()
    role_perms = sorted(role_override.permissions if role_override else DEFAULT_ROLE_PERMISSIONS.get(identity.role, []))

    user_override = UserPermissionOverride.objects.filter(identity_id=identity.id).first()
    granted = sorted(user_override.granted) if user_override else []
    revoked = sorted(user_override.revoked) if user_override else []

    # Effective = role perms ∪ granted − revoked
    effective = sorted((set(role_perms) | set(granted)) - set(revoked))

    return {
        "userId": str(identity.id),
        "email": identity.email,
        "name": identity.name or None,
        "role": identity.role,
        "rolePermissions": role_perms,
        "granted": granted,
        "revoked": revoked,
        "effectivePermissions": effective,
    }


@router.put("/users/{user_id}/permissions", response=UserPermissionOut, auth=BearerAuth())
@require_role("admin")
def update_user_permissions(request, user_id: str, payload: UserPermissionUpdateIn):
    """Set per-user granted/revoked permission overrides."""
    identity = get_object_or_404(Identity, id=user_id)

    all_valid = set().union(*_MODULE_MAP.values())
    invalid = (set(payload.granted) | set(payload.revoked)) - all_valid
    if invalid:
        raise HttpError(400, f"Invalid permissions: {', '.join(sorted(invalid))}")

    user_override, _ = UserPermissionOverride.objects.update_or_create(
        identity=identity,
        defaults={
            "granted": sorted(payload.granted),
            "revoked": sorted(payload.revoked),
            "updated_by": request.auth.email,
        },
    )

    # Role-level permissions
    role_override = RolePermissionOverride.objects.filter(role=identity.role).first()
    role_perms = sorted(role_override.permissions if role_override else DEFAULT_ROLE_PERMISSIONS.get(identity.role, []))

    effective = sorted((set(role_perms) | set(user_override.granted)) - set(user_override.revoked))

    return {
        "userId": str(identity.id),
        "email": identity.email,
        "name": identity.name or None,
        "role": identity.role,
        "rolePermissions": role_perms,
        "granted": sorted(user_override.granted),
        "revoked": sorted(user_override.revoked),
        "effectivePermissions": effective,
    }
