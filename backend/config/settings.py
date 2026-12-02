"""
Django settings for the PLMS backend.

This project uses PostgreSQL as the source of truth for both identity/auth
data (apps.auth) and — in later phases — PLMS domain data.
"""

import os
from pathlib import Path
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Load variables from .env into os.environ (real environment variables win).
# The single config file lives at the repository root; backend/.env is still
# honoured for older setups.
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "insecure-dev-key-change-me")

DEBUG = os.environ.get("DJANGO_DEBUG", "True") == "True"

# Independent of DEBUG so the refresh-token cookie's Secure flag can be
# controlled explicitly (e.g. False on an HTTP-only deployment with no TLS
# yet, without having to turn DEBUG on to match).
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "True") == "True"

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get(
        "ALLOWED_HOSTS", "localhost,127.0.0.1,pmls.localtest.me,gitlab.localtest.me"
    ).split(",")
    if h.strip()
]

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "corsheaders",
    "apps.auth",
    "apps.admin_panel",
    "apps.core",
    "apps.oidc",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    },
]

ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database — PostgreSQL
# ---------------------------------------------------------------------------

import sys

if "test" in sys.argv:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "plms"),
            "USER": os.environ.get("DB_USER", "plms"),
            "PASSWORD": os.environ.get("DB_PASSWORD", "plms"),
            "HOST": os.environ.get("DB_HOST", "localhost"),
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }

# ---------------------------------------------------------------------------
# CORS — allow the Vite dev server (and any configured origins) to call the API
# ---------------------------------------------------------------------------

CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "ALLOWED_ORIGINS",
        "http://pmls.localtest.me:5173,http://localhost:5173",
    ).split(",")
    if o.strip()
]
CORS_ALLOW_CREDENTIALS = True

# Origins allowed to POST state-changing auth requests (CSRF Origin check).
CSRF_TRUSTED_ORIGINS = [o.strip()
    for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://pmls.localtest.me:5173").split(",")
    if o.strip()
]

# ---------------------------------------------------------------------------
# Auth / JWT
#
# v1 scope: HS256 shared-secret JWTs (simpler than RS256+JWKS), opaque
# hashed+rotated refresh tokens, DB-tracked sessions. No Redis, no OAuth2,
# no key rotation yet — those can be layered in later per AUTHN_DESIGN.md.
# ---------------------------------------------------------------------------

JWT_SECRET = os.environ.get("JWT_SECRET", "insecure-dev-jwt-secret-change-me")
JWT_ALGORITHM = "HS256"

if not DEBUG:
    if JWT_SECRET == "insecure-dev-jwt-secret-change-me" or len(JWT_SECRET.encode("utf-8")) < 32:
        raise ImproperlyConfigured(
            "JWT_SECRET must be set to a non-default value of at least 32 bytes when DEBUG is False."
        )
JWT_ISSUER = os.environ.get("JWT_ISSUER", "plms-api")
JWT_AUDIENCE = os.environ.get("JWT_AUDIENCE", "plms-app")
ACCESS_TOKEN_TTL_MINUTES = int(os.environ.get("ACCESS_TOKEN_TTL_MINUTES", "15"))
REFRESH_TOKEN_TTL_DAYS = int(os.environ.get("REFRESH_TOKEN_TTL_DAYS", "7"))
REFRESH_ROTATION_GRACE_SECONDS = int(os.environ.get("REFRESH_ROTATION_GRACE_SECONDS", "60"))
MAX_SESSIONS_PER_IDENTITY = int(os.environ.get("MAX_SESSIONS_PER_IDENTITY", "10"))
LOCKOUT_MAX_ATTEMPTS = int(os.environ.get("LOCKOUT_MAX_ATTEMPTS", "5"))
LOCKOUT_DURATION_MINUTES = int(os.environ.get("LOCKOUT_DURATION_MINUTES", "30"))

# ---------------------------------------------------------------------------
# Frontend URL (for building invite links in emails)
# ---------------------------------------------------------------------------

FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:5173")

# ---------------------------------------------------------------------------
# GitLab integration (self-managed GitLab CE)
# ---------------------------------------------------------------------------

GITLAB_URL = os.environ.get("GITLAB_URL", "http://plms-gitlab")
GITLAB_PUBLIC_URL = (
    os.environ.get("GITLAB_PUBLIC_URL")
    or os.environ.get("GITLAB_EXTERNAL_URL")
    or "http://localhost:8929"
)
# plms-bot token (scope `api`, 364-day expiry), printed by deploy/gitlab-bootstrap.rb.
# Empty = GitLab integration off (PLMS keeps working without repos or account sync).
GITLAB_SYNC_TOKEN = os.environ.get("GITLAB_SYNC_TOKEN", "")
GITLAB_GROUP_ID = os.environ.get("GITLAB_GROUP_ID", "")

if "test" in sys.argv:
    # The dev container carries the live token in its environment; tests must
    # never see it. They use FakeGitLabClient, and outgoing HTTP is refused.
    GITLAB_SYNC_TOKEN = ""
    GITLAB_URL = "http://gitlab.invalid"
    TEST_RUNNER = "config.test_runner.NoNetworkTestRunner"

# ---------------------------------------------------------------------------
# Invite token expiry (hours)
# ---------------------------------------------------------------------------

INVITE_TOKEN_EXPIRY_HOURS = int(os.environ.get("INVITE_TOKEN_EXPIRY_HOURS", "48"))

# ---------------------------------------------------------------------------
# Resend — email delivery via Resend API (https://resend.com)
# ---------------------------------------------------------------------------

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")

# ---------------------------------------------------------------------------
# Email — console backend for local dev (prints to container logs).
#
# For production via Resend, set RESEND_API_KEY above. The console backend
# remains as a fallback when RESEND_API_KEY is not configured.
# ---------------------------------------------------------------------------

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@plms.local")

# ---------------------------------------------------------------------------
# Cache — used by the rate-limiter (apps.auth.ratelimit)
# ---------------------------------------------------------------------------

REDIS_URL = os.environ.get("REDIS_URL", "").strip()

if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "rl-rate-limiter",
        }
    }

if not DEBUG and not REDIS_URL:
    raise ImproperlyConfigured(
        "REDIS_URL must be set to a shared cache backend when DEBUG is False."
    )

# ---------------------------------------------------------------------------
# Rate-limiting (requests per minute) — consumed by apps.auth.ratelimit
# ---------------------------------------------------------------------------

RATE_LIMIT_LOGIN_IP = int(os.environ.get("RATE_LIMIT_LOGIN_IP", "5"))
RATE_LIMIT_LOGIN_ACCOUNT = int(os.environ.get("RATE_LIMIT_LOGIN_ACCOUNT", "5"))
RATE_LIMIT_REGISTER = int(os.environ.get("RATE_LIMIT_REGISTER", "5"))
RATE_LIMIT_INVITE = int(os.environ.get("RATE_LIMIT_INVITE", "10"))
RATE_LIMIT_INVITE_ACCEPT = int(os.environ.get("RATE_LIMIT_INVITE_ACCEPT", "3"))
RATE_LIMIT_REFRESH = int(os.environ.get("RATE_LIMIT_REFRESH", "10"))
RATE_LIMIT_PASSWORD_RESET_REQUEST = int(os.environ.get("RATE_LIMIT_PASSWORD_RESET_REQUEST", "3"))
RATE_LIMIT_PASSWORD_RESET_CONFIRM = int(os.environ.get("RATE_LIMIT_PASSWORD_RESET_CONFIRM", "3"))
TRUSTED_PROXIES = [ip.strip() for ip in os.environ.get("TRUSTED_PROXIES", "").split(",") if ip.strip()]
RATE_LIMIT_ENABLED = os.environ.get("RATE_LIMIT_ENABLED", "True") == "True"

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("DJANGO_TIME_ZONE", "Asia/Kathmandu")
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------

STATIC_URL = "static/"

# ---------------------------------------------------------------------------
# Media files — uploaded user content (milestone summaries, future attachments).
# Stored under MEDIA_ROOT on the container's /app (backend/media on the host)
# and served back through authenticated API endpoints, never as public URLs.
# ---------------------------------------------------------------------------

MEDIA_URL = os.environ.get("MEDIA_URL", "/media/")
MEDIA_ROOT = os.environ.get("MEDIA_ROOT", str(BASE_DIR / "media"))
MAX_SUMMARY_UPLOAD_SIZE = int(os.environ.get("MAX_SUMMARY_UPLOAD_SIZE", str(10 * 1024 * 1024)))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Logging — send everything to stdout so traces land in the server/container
# logs. DEBUG on: Django's request logger emits full 500 stack traces.
# ---------------------------------------------------------------------------

LOG_LEVEL = os.environ.get("DJANGO_LOG_LEVEL", "DEBUG" if DEBUG else "INFO")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": LOG_LEVEL,
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "django.db.backends": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

# ---------------------------------------------------------------------------
# OpenID Connect Provider
# ---------------------------------------------------------------------------

OIDC_ISSUER_URL = os.environ.get("OIDC_ISSUER_URL", "http://pmls.localtest.me:8000")
OIDC_TRUSTED_CLIENTS = [
    c.strip() for c in os.environ.get("OIDC_TRUSTED_CLIENTS", "gitlab").split(",") if c.strip()
]
