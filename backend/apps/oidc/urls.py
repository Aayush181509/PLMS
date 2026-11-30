from django.urls import path

from apps.oidc.views import (
    AuthorizationView,
    DiscoveryView,
    JWKSView,
    LogoutView,
    ResumeView,
    TokenView,
    UserInfoView,
)

urlpatterns = [
    # Discovery
    path(".well-known/openid-configuration", DiscoveryView.as_view(), name="oidc_discovery"),
    # JWKS
    path("jwks", JWKSView.as_view(), name="oidc_jwks"),
    # Authorization endpoint
    path("authorize", AuthorizationView.as_view(), name="oidc_authorize"),
    path("resume/<str:token>", ResumeView.as_view(), name="oidc_resume"),
    # Token endpoint
    path("token", TokenView.as_view(), name="oidc_token"),
    # UserInfo endpoint
    path("userinfo", UserInfoView.as_view(), name="oidc_userinfo"),
    # End session endpoint
    path("logout", LogoutView.as_view(), name="oidc_logout"),
]