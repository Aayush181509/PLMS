import logging

from django.conf import settings
from django.urls import path, include
from ninja import NinjaAPI

logger = logging.getLogger(__name__)


api = NinjaAPI(
    title="PLMS API",
    version="1.0.0",
    description="Backend API for the Project Lifecycle Management System",
)


@api.exception_handler(Exception)
def handle_api_exception(request, exc):
    logger.exception("Unhandled API exception on %s %s", request.method, request.path)
    if settings.DEBUG:
        detail = f"{type(exc).__name__}: {exc}"
    else:
        detail = "Internal server error."
    return api.create_response(request, {"detail": detail}, status=500)


@api.get("/health", tags=["health"])
def health_check(request):
    """Simple liveness check — confirms the server is up."""
    return {"status": "ok"}


from apps.auth.api import router as auth_router

api.add_router("/auth", auth_router)

from apps.admin_panel.api import router as admin_router

api.add_router("/admin", admin_router)

from apps.core.api import router as core_router

api.add_router("/core", core_router)

urlpatterns = [
    path("api/", api.urls),
    path("oidc/", include("apps.oidc.urls")),
]
