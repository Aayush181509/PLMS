"""
Tests for the OpenID Connect Provider.

Uses mocked HTTP calls where appropriate. Never logs tokens or secrets.
"""

import json
import base64
import hashlib
from unittest.mock import patch, MagicMock

from django.test import TestCase, Client, override_settings
from pathlib import Path

# backend/templates (tests -> oidc -> apps -> backend)
TEMPLATE_DIR = str(Path(__file__).resolve().parents[3] / "templates")
from django.urls import reverse
from django.utils import timezone

from apps.auth.models import Identity, Session
from apps.auth.tokens import create_access_token
from apps.oidc.models import OIDCClient, OIDCKey, AuthorizationCode, OIDCToken


# Disable GitLab sync signals for all tests
import apps.core.signals as core_signals
core_signals._sync_gitlab_members = lambda project: None


def _get_auth_header(user):
    """Create a Bearer token for the given user."""
    from apps.auth.models import Session
    session = Session.objects.create(
        identity=user,
        expires_at=timezone.now() + timezone.timedelta(days=1),
    )
    access_token, _ = create_access_token(user, session.id)
    return f"Bearer {access_token}"


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class OIDCDiscoveryTest(TestCase):
    """Test the OIDC Discovery endpoint."""

    def setUp(self):
        self.client = Client()

    def test_discovery_endpoint(self):
        """Test .well-known/openid-configuration returns correct configuration."""
        response = self.client.get("/oidc/.well-known/openid-configuration")
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertEqual(data["issuer"], "http://testserver")
        self.assertEqual(data["authorization_endpoint"], "http://testserver/oidc/authorize")
        self.assertEqual(data["token_endpoint"], "http://testserver/oidc/token")
        self.assertEqual(data["jwks_uri"], "http://testserver/oidc/jwks")
        self.assertEqual(data["userinfo_endpoint"], "http://testserver/oidc/userinfo")
        self.assertEqual(data["end_session_endpoint"], "http://testserver/oidc/logout")
        self.assertIn("openid", data["scopes_supported"])
        self.assertIn("profile", data["scopes_supported"])
        self.assertIn("email", data["scopes_supported"])
        self.assertEqual(data["response_types_supported"], ["code"])
        self.assertIn("authorization_code", data["grant_types_supported"])
        self.assertIn("refresh_token", data["grant_types_supported"])
        self.assertEqual(data["id_token_signing_alg_values_supported"], ["RS256"])


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class JWKSTest(TestCase):
    """Test the JWKS endpoint."""

    def setUp(self):
        self.client = Client()
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

        self.key = OIDCKey.objects.create(
            kid="test-key-1",
            private_key_pem=private_pem,
            public_key_pem=public_pem,
            algorithm="RS256",
            is_active=True,
        )

    def test_jwks_endpoint(self):
        """Test JWKS returns the active signing keys."""
        response = self.client.get("/oidc/jwks")
        self.assertEqual(response.status_code, 200)

        data = response.json()
        self.assertIn("keys", data)
        self.assertEqual(len(data["keys"]), 1)
        key = data["keys"][0]
        self.assertEqual(key["kty"], "RSA")
        self.assertEqual(key["kid"], "test-key-1")
        self.assertEqual(key["use"], "sig")
        self.assertEqual(key["alg"], "RS256")
        self.assertIn("n", key)
        self.assertIn("e", key)


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class TokenEndpointTest(TestCase):
    """Test the Token endpoint."""

    def setUp(self):
        self.client = Client()
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab",
            client_id="gitlab",
            client_secret="test-secret-123",
            redirect_uris=["http://localhost:8929/users/auth/openid_connect/callback"],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
        )
        self.user = Identity.objects.create(
            email="test@example.com",
            name="Test User",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="ACTIVE",
        )

    def test_token_invalid_grant_type(self):
        """Invalid grant_type should return error."""
        response = self.client.post("/oidc/token", {
            "grant_type": "invalid",
            "client_id": "gitlab",
            "client_secret": "test-secret-123",
        })
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertEqual(data["error"], "unsupported_grant_type")

    def test_token_invalid_client_credentials(self):
        """Invalid client credentials should return error."""
        response = self.client.post("/oidc/token", {
            "grant_type": "authorization_code",
            "client_id": "gitlab",
            "client_secret": "wrong-secret",
            "code": "some-code",
            "redirect_uri": "http://localhost:8929/users/auth/openid_connect/callback",
        })
        self.assertEqual(response.status_code, 401)
        data = response.json()
        self.assertEqual(data["error"], "invalid_client")

    def test_token_missing_parameters(self):
        """Missing required parameters should return error."""
        response = self.client.post("/oidc/token", {
            "grant_type": "authorization_code",
            "client_id": "gitlab",
        })
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertEqual(data["error"], "invalid_request")

    def test_authorization_code_flow(self):
        """Test successful authorization code exchange."""
        auth_code = AuthorizationCode.objects.create(
            code=AuthorizationCode.hash_code("test-auth-code-123"),
            client=self.oidc_client,
            user=self.user,
            redirect_uri="http://localhost:8929/users/auth/openid_connect/callback",
            scope="openid profile email",
            code_challenge="",
            code_challenge_method="",
            nonce="test-nonce",
            expires_at=timezone.now() + timezone.timedelta(minutes=10),
        )

        response = self.client.post("/oidc/token", {
            "grant_type": "authorization_code",
            "client_id": "gitlab",
            "client_secret": "test-secret-123",
            "code": "test-auth-code-123",
            "redirect_uri": "http://localhost:8929/users/auth/openid_connect/callback",
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("access_token", data)
        self.assertIn("id_token", data)
        self.assertIn("refresh_token", data)
        self.assertEqual(data["token_type"], "Bearer")
        self.assertEqual(data["scope"], "openid profile email")

        auth_code.refresh_from_db()
        self.assertTrue(auth_code.is_used)

    def test_refresh_token_flow(self):
        """Test successful refresh token exchange."""
        refresh_token = OIDCToken.objects.create(
            token=OIDCToken.hash_token("test-refresh-token-123"),
            token_type="refresh",
            client=self.oidc_client,
            user=self.user,
            scope="openid profile email",
            expires_at=timezone.now() + timezone.timedelta(days=7),
        )

        response = self.client.post("/oidc/token", {
            "grant_type": "refresh_token",
            "client_id": "gitlab",
            "client_secret": "test-secret-123",
            "refresh_token": "test-refresh-token-123",
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("access_token", data)
        self.assertIn("id_token", data)
        self.assertIn("refresh_token", data)
        self.assertEqual(data["token_type"], "Bearer")

        refresh_token.refresh_from_db()
        self.assertTrue(refresh_token.is_revoked)


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class UserInfoEndpointTest(TestCase):
    """Test the UserInfo endpoint."""

    def setUp(self):
        self.client = Client()
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab",
            client_id="gitlab",
            client_secret="test-secret-123",
            redirect_uris=["http://localhost:8929/users/auth/openid_connect/callback"],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
        )
        self.user = Identity.objects.create(
            email="test@example.com",
            name="Test User",
            role="student",
            is_active=True,
            email_verified=True,
        )
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode()
        public_key = private_key.public_key()
        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode()

        self.key = OIDCKey.objects.create(
            kid="test-key-1",
            private_key_pem=private_pem,
            public_key_pem=public_pem,
            algorithm="RS256",
            is_active=True,
        )

    def _create_access_token(self, scope="openid profile email"):
        """Create a valid access token for testing."""
        import jwt
        now = timezone.now()
        payload = {
            "iss": "http://testserver",
            "sub": str(self.user.id),
            "aud": "gitlab",
            "iat": int(now.timestamp()),
            "exp": int((now + timezone.timedelta(minutes=15)).timestamp()),
            "scope": scope,
            "sid": "test-session",
        }
        return jwt.encode(payload, self.key.private_key_pem, algorithm="RS256", headers={"kid": self.key.kid})

    def test_userinfo_missing_authorization(self):
        """Missing Authorization header should return error."""
        response = self.client.get("/oidc/userinfo")
        self.assertEqual(response.status_code, 401)
        data = response.json()
        self.assertEqual(data["error"], "invalid_token")

    def test_userinfo_invalid_token(self):
        """Invalid token should return error."""
        response = self.client.get("/oidc/userinfo", HTTP_AUTHORIZATION="Bearer invalid-token")
        self.assertEqual(response.status_code, 401)
        data = response.json()
        self.assertEqual(data["error"], "invalid_token")

    def test_userinfo_valid_token_openid_scope(self):
        """Valid token with openid scope returns sub only."""
        token = self._create_access_token(scope="openid")
        response = self.client.get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["sub"], str(self.user.id))
        self.assertNotIn("email", data)
        self.assertNotIn("name", data)

    def test_userinfo_valid_token_email_scope(self):
        """Valid token with email scope returns email."""
        token = self._create_access_token(scope="openid email")
        response = self.client.get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["sub"], str(self.user.id))
        self.assertEqual(data["email"], "test@example.com")
        self.assertTrue(data["email_verified"])

    def test_userinfo_valid_token_profile_scope(self):
        """Valid token with profile scope returns name and preferred_username."""
        token = self._create_access_token(scope="openid profile")
        response = self.client.get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["sub"], str(self.user.id))
        self.assertEqual(data["name"], "Test User")
        self.assertEqual(data["preferred_username"], "test")


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class LogoutEndpointTest(TestCase):
    """Test the Logout endpoint."""

    def setUp(self):
        self.client = Client()

    def test_logout_renders_page(self):
        """Logout endpoint should render confirmation page."""
        response = self.client.post("/oidc/logout")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Logged Out", response.content.decode())

    def test_logout_with_post_logout_redirect(self):
        """Logout redirects to a post_logout_redirect_uri registered by a client."""
        OIDCClient.objects.create(
            name="GitLab", client_id="gitlab", client_secret="x",
            redirect_uris=[], post_logout_redirect_uris=["http://localhost:8929"],
            grant_types=["authorization_code"], response_types=["code"], is_active=True,
        )
        response = self.client.post("/oidc/logout", {"post_logout_redirect_uri": "http://localhost:8929"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "http://localhost:8929?")


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class GitLabRepositoryProxyTest(TestCase):
    """Test the GitLab repository proxy endpoints."""

    def setUp(self):
        self.client = Client()
        self.user = Identity.objects.create(
            email="test@example.com",
            name="Test User",
            role="student",
            is_active=True,
        )
        self.auth_header = _get_auth_header(self.user)

        # Mock the GitLab client
        self.gitlab_client_patcher = patch("apps.core.gitlab_client.GitLabClient")
        self.mock_gitlab_client_class = self.gitlab_client_patcher.start()
        self.mock_gitlab_client = MagicMock()
        self.mock_gitlab_client_class.return_value = self.mock_gitlab_client

        from apps.core import models
        self.org = models.Organization.objects.create(name="Test Org", slug="test-org")
        self.project = models.Project.objects.create(
            org=self.org,
            title="Test Project",
            description="Test Description",
            owner=self.user,
            start_date="2024-01-01",
            end_date="2024-12-31",
            gitlab_project_id=123,
            repo_status=models.RepoStatus.READY,
            repo_url="http://localhost:8929/test-org/test-project",
        )
        models.ProjectMember.objects.create(
            project=self.project,
            member=self.user,
            role=models.ProjectMemberRole.CONTRIBUTOR,
            joined_at="2024-01-01",
            repo_access=models.RepoAccessLevel.WRITE,
        )

    def tearDown(self):
        self.gitlab_client_patcher.stop()

    def _request(self, method, url, **kwargs):
        """Make a request with the auth header."""
        kwargs.setdefault("HTTP_AUTHORIZATION", self.auth_header)
        return getattr(self.client, method)(url, **kwargs)

    def test_repo_commits_endpoint(self):
        """Test /core/projects/{id}/repo/commits endpoint."""
        from apps.core.gitlab_client import GitLabCommit
        self.mock_gitlab_client.get_default_branch.return_value = "main"
        self.mock_gitlab_client.list_commits.return_value = [
            GitLabCommit(
                id="abc123",
                short_id="abc123",
                title="Initial commit",
                author_name="Test User",
                author_email="test@example.com",
                created_at="2024-01-01T00:00:00Z",
                web_url="http://localhost:8929/test-org/test-project/-/commit/abc123",
            )
        ]

        response = self._request("get", f"/api/core/projects/{self.project.id}/repo/commits")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("commits", data)
        self.assertEqual(len(data["commits"]), 1)
        self.assertEqual(data["commits"][0]["sha"], "abc123")

    def test_repo_tree_endpoint(self):
        """Test /core/projects/{id}/repo/tree endpoint."""
        from apps.core.gitlab_client import GitLabTreeItem
        self.mock_gitlab_client.get_default_branch.return_value = "main"
        self.mock_gitlab_client.get_repository_tree.return_value = [
            GitLabTreeItem(id="1", name="README.md", type="blob", path="README.md", mode="100644"),
            GitLabTreeItem(id="2", name="src", type="tree", path="src", mode="040000"),
        ]

        response = self._request("get", f"/api/core/projects/{self.project.id}/repo/tree")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("items", data)
        self.assertEqual(len(data["items"]), 2)

    def test_repo_file_endpoint(self):
        """Test /core/projects/{id}/repo/file endpoint."""
        from apps.core.gitlab_client import GitLabFile
        self.mock_gitlab_client.get_default_branch.return_value = "main"
        self.mock_gitlab_client.get_file.return_value = GitLabFile(
            file_name="README.md",
            file_path="README.md",
            size=100,
            encoding="base64",
            content="IyBUZXN0IFByb2plY3Q=",  # base64 encoded
            content_sha256="sha256-hash",
            ref="main",
            blob_id="blob123",
            commit_id="commit123",
            last_commit_id="commit123",
        )

        response = self._request("get", f"/api/core/projects/{self.project.id}/repo/file", data={"path": "README.md"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["file_name"], "README.md")
        self.assertEqual(data["file_path"], "README.md")

    def test_repo_branches_endpoint(self):
        """Test /core/projects/{id}/repo/branches endpoint."""
        self.mock_gitlab_client.list_branches.return_value = [
            {"name": "main", "commit": {"id": "abc123", "short_id": "abc123", "title": "Initial"}, "protected": True, "default": True},
            {"name": "feature", "commit": {"id": "def456", "short_id": "def456", "title": "Feature"}, "protected": False, "default": False},
        ]

        response = self._request("get", f"/api/core/projects/{self.project.id}/repo/branches")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("branches", data)
        self.assertEqual(len(data["branches"]), 2)

    def test_repo_access_denied_for_non_member(self):
        """Non-project members should be denied access."""
        other_user = Identity.objects.create(
            email="other@example.com",
            name="Other User",
            role="student",
            is_active=True,
        )
        other_auth_header = _get_auth_header(other_user)

        response = self.client.get(
            f"/api/core/projects/{self.project.id}/repo/tree",
            HTTP_AUTHORIZATION=other_auth_header,
        )
        self.assertEqual(response.status_code, 403)


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    FRONTEND_URL="http://localhost:5173",
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class AuthorizationEndpointTest(TestCase):
    """Test the Authorization endpoint."""

    def setUp(self):
        self.client = Client()
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab",
            client_id="gitlab",
            client_secret="test-secret-123",
            redirect_uris=["http://localhost:8929/users/auth/openid_connect/callback"],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
        )
        self.user = Identity.objects.create(
            email="test@example.com",
            name="Test User",
            role="student",
            is_active=True,
            email_verified=True,
        )
        self.redirect_uri = "http://localhost:8929/users/auth/openid_connect/callback"

    def _get_base_auth_params(self):
        return {
            "client_id": "gitlab",
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "test-state",
            "nonce": "test-nonce",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
        }

    def test_authorize_without_login_redirects_to_frontend_login(self):
        """Unauthenticated user should be redirected to frontend login."""
        params = self._get_base_auth_params()
        response = self.client.get("/oidc/authorize", params)
        self.assertEqual(response.status_code, 302)
        self.assertIn("http://localhost:5173/login", response.url)
        self.assertIn("return_to", response.url)

    def test_authorize_with_django_session(self):
        """User with Django session should see consent page."""
        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        django_session = self.client.session
        django_session["plms_session_id"] = str(session.id)
        django_session.save()

        params = self._get_base_auth_params()
        response = self.client.get("/oidc/authorize", params)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Redirecting to GitLab", response.content.decode())

    def test_authorize_with_jwt_bearer_token(self):
        """User with valid JWT Bearer token should see consent page."""
        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(self.user, session.id)

        params = self._get_base_auth_params()
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Redirecting to GitLab", response.content.decode())

    def test_authorize_with_invalid_jwt(self):
        """Invalid JWT should redirect to login."""
        params = self._get_base_auth_params()
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION="Bearer invalid-token",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("http://localhost:5173/login", response.url)

    def test_authorize_unverified_email_rejected(self):
        """User with unverified email should be rejected."""
        unverified_user = Identity.objects.create(
            email="unverified@example.com",
            name="Unverified User",
            role="student",
            is_active=True,
            email_verified=False,
        )
        session = Session.objects.create(
            identity=unverified_user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(unverified_user, session.id)

        params = self._get_base_auth_params()
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=access_denied", response.url)
        self.assertIn("email_verified", response.url)

    def test_authorize_inactive_account_rejected(self):
        """User with inactive account should be rejected."""
        inactive_user = Identity.objects.create(
            email="inactive@example.com",
            name="Inactive User",
            role="student",
            is_active=False,
            email_verified=True,
        )
        session = Session.objects.create(
            identity=inactive_user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(inactive_user, session.id)

        params = self._get_base_auth_params()
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=access_denied", response.url)

    def test_authorize_locked_account_rejected(self):
        """User with locked account should be rejected."""
        locked_user = Identity.objects.create(
            email="locked@example.com",
            name="Locked User",
            role="student",
            is_active=True,
            email_verified=True,
            account_status="LOCKED",
        )
        session = Session.objects.create(
            identity=locked_user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(locked_user, session.id)

        params = self._get_base_auth_params()
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("error=access_denied", response.url)


@override_settings(
    OIDC_ISSUER_URL="http://testserver",
    OIDC_TRUSTED_CLIENTS=["gitlab"],
    INSTALLED_APPS=[
        "django.contrib.sessions",
        "django.contrib.staticfiles",
        "corsheaders",
        "apps.auth",
        "apps.admin_panel",
        "apps.core",
        "apps.oidc",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "corsheaders.middleware.CorsMiddleware",
        "django.middleware.common.CommonMiddleware",
    ],
    TEMPLATES=[{
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [TEMPLATE_DIR],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
            ],
        },
    }],
)
class PKCETest(TestCase):
    """Test PKCE support in authorization code flow."""

    def setUp(self):
        self.client = Client()
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab",
            client_id="gitlab",
            client_secret="test-secret-123",
            redirect_uris=["http://localhost:8929/users/auth/openid_connect/callback"],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope="openid profile email",
            is_active=True,
        )
        self.user = Identity.objects.create(
            email="test@example.com",
            name="Test User",
            role="student",
            is_active=True,
            email_verified=True,
        )
        self.redirect_uri = "http://localhost:8929/users/auth/openid_connect/callback"

    def _create_pkce_challenge(self, verifier: str, method: str = "S256") -> str:
        if method == "S256":
            hashed = hashlib.sha256(verifier.encode()).digest()
            return base64.urlsafe_b64encode(hashed).decode().rstrip("=")
        return verifier

    def test_authorize_with_pkce_s256(self):
        """Authorization with PKCE S256 should work."""
        code_verifier = "test-code-verifier-12345678901234567890123456789012"
        code_challenge = self._create_pkce_challenge(code_verifier, "S256")

        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(self.user, session.id)

        params = {
            "client_id": "gitlab",
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "test-state",
            "nonce": "test-nonce",
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 200)

        # Extract authorization code from session
        auth_request = self.client.session.get("oidc_auth_request")
        self.assertIsNotNone(auth_request)
        self.assertEqual(auth_request["code_challenge"], code_challenge)
        self.assertEqual(auth_request["code_challenge_method"], "S256")

    def test_authorize_with_pkce_plain_rejected(self):
        """Authorization with PKCE plain should be rejected (S256 required)."""
        code_verifier = "test-code-verifier-plain"
        code_challenge = self._create_pkce_challenge(code_verifier, "plain")

        session = Session.objects.create(
            identity=self.user,
            expires_at=timezone.now() + timezone.timedelta(days=1),
        )
        access_token, _ = create_access_token(self.user, session.id)

        params = {
            "client_id": "gitlab",
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": "openid profile email",
            "state": "test-state",
            "nonce": "test-nonce",
            "code_challenge": code_challenge,
            "code_challenge_method": "plain",
        }
        response = self.client.get(
            "/oidc/authorize",
            params,
            HTTP_AUTHORIZATION=f"Bearer {access_token}",
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("invalid_request", response.url)

    def test_token_exchange_with_valid_pkce(self):
        """Token exchange with valid PKCE verifier should succeed."""
        code_verifier = "test-code-verifier-12345678901234567890123456789012"
        code_challenge = self._create_pkce_challenge(code_verifier, "S256")

        auth_code = AuthorizationCode.objects.create(
            code=AuthorizationCode.hash_code("test-auth-code-pkce"),
            client=self.oidc_client,
            user=self.user,
            redirect_uri=self.redirect_uri,
            scope="openid profile email",
            code_challenge=code_challenge,
            code_challenge_method="S256",
            nonce="test-nonce",
            expires_at=timezone.now() + timezone.timedelta(minutes=10),
        )

        response = self.client.post("/oidc/token", {
            "grant_type": "authorization_code",
            "client_id": "gitlab",
            "client_secret": "test-secret-123",
            "code": "test-auth-code-pkce",
            "redirect_uri": self.redirect_uri,
            "code_verifier": code_verifier,
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("access_token", data)
        self.assertIn("id_token", data)

    def test_token_exchange_with_invalid_pkce(self):
        """Token exchange with invalid PKCE verifier should fail."""
        code_verifier = "test-code-verifier-12345678901234567890123456789012"
        code_challenge = self._create_pkce_challenge(code_verifier, "S256")

        auth_code = AuthorizationCode.objects.create(
            code=AuthorizationCode.hash_code("test-auth-code-pkce-invalid"),
            client=self.oidc_client,
            user=self.user,
            redirect_uri=self.redirect_uri,
            scope="openid profile email",
            code_challenge=code_challenge,
            code_challenge_method="S256",
            nonce="test-nonce",
            expires_at=timezone.now() + timezone.timedelta(minutes=10),
        )

        response = self.client.post("/oidc/token", {
            "grant_type": "authorization_code",
            "client_id": "gitlab",
            "client_secret": "test-secret-123",
            "code": "test-auth-code-pkce-invalid",
            "redirect_uri": self.redirect_uri,
            "code_verifier": "wrong-verifier",
        })
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertEqual(data["error"], "invalid_grant")
        self.assertIn("PKCE", data["error_description"])

    def test_token_exchange_without_pkce_when_challenge_exists(self):
        """Token exchange without verifier when challenge exists should fail."""
        code_verifier = "test-code-verifier-12345678901234567890123456789012"
        code_challenge = self._create_pkce_challenge(code_verifier, "S256")

        auth_code = AuthorizationCode.objects.create(
            code=AuthorizationCode.hash_code("test-auth-code-no-pkce"),
            client=self.oidc_client,
            user=self.user,
            redirect_uri=self.redirect_uri,
            scope="openid profile email",
            code_challenge=code_challenge,
            code_challenge_method="S256",
            nonce="test-nonce",
            expires_at=timezone.now() + timezone.timedelta(minutes=10),
        )

        response = self.client.post("/oidc/token", {
            "grant_type": "authorization_code",
            "client_id": "gitlab",
            "client_secret": "test-secret-123",
            "code": "test-auth-code-no-pkce",
            "redirect_uri": self.redirect_uri,
        })
        self.assertEqual(response.status_code, 400)
        data = response.json()
        self.assertEqual(data["error"], "invalid_grant")