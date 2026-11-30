from django.apps import AppConfig


class OIDCConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.oidc"
    verbose_name = "OpenID Connect Provider"