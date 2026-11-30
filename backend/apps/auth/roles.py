"""
Reusable role-based access control decorator for Django Ninja endpoints.

Usage::

    from apps.auth.roles import require_role

    @router.get("/admin-stuff", auth=BearerAuth())
    @require_role("admin")
    def admin_endpoint(request):
        ...
"""

from functools import wraps

from ninja.errors import HttpError


def require_role(*allowed_roles: str):
    """
    Decorator that checks request.auth.role against the allowed roles.
    Must be applied OUTSIDE @router so it runs after auth middleware resolves.
    Must be applied INSIDE @router so Django Ninja's auth layer runs first.

    Usage::

        @router.get("/foo", auth=BearerAuth())
        @require_role("admin", "organization")
        def my_view(request):
            ...
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            identity = getattr(request, "auth", None)
            if identity is None:
                raise HttpError(401, "Authentication required.")
            if identity.role not in allowed_roles:
                raise HttpError(403, "You do not have permission to perform this action.")
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
