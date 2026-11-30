"""
GitLab API client for repository and user management.

Uses PRIVATE-TOKEN authentication with a 15s timeout.
All methods raise on error; callers should catch and handle.
"""

import logging
import secrets
import string
from dataclasses import dataclass
from typing import Optional

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

# GitLab access levels
GUEST = 10
REPORTER = 20
DEVELOPER = 30
MAINTAINER = 40
OWNER = 50


@dataclass
class GitLabRepo:
    id: int
    web_url: str
    ssh_url_to_repo: str
    http_url_to_repo: str
    path: str
    full_path: str


@dataclass
class GitLabCommit:
    id: str
    short_id: str
    title: str
    author_name: str
    author_email: str
    created_at: str
    web_url: str


@dataclass
class GitLabTreeItem:
    id: str
    name: str
    type: str  # "tree" or "blob"
    path: str
    mode: str


@dataclass
class GitLabFile:
    file_name: str
    file_path: str
    size: int
    encoding: str
    content: str
    content_sha256: str
    ref: str
    blob_id: str
    commit_id: str
    last_commit_id: str


@dataclass
class GitLabUser:
    id: int
    username: str
    email: str
    name: str
    state: str
    web_url: str


class GitLabError(Exception):
    """Raised when GitLab API returns an error."""

    def __init__(self, message: str, status_code: int = 0, response_body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class GitLabClient:
    """Thin wrapper around GitLab REST API v4."""

    def __init__(self) -> None:
        self.base_url = (settings.GITLAB_URL or "http://gitlab:8929").rstrip("/")
        self.token = getattr(settings, "GITLAB_SYNC_TOKEN", "")
        if not self.token:
            raise ImproperlyConfigured(
                "GITLAB_SYNC_TOKEN must be set in settings. "
                "This token must have 'api' scope only (no sudo), 90-day max expiry."
            )
        self.group_id = settings.GITLAB_GROUP_ID or ""
        self.timeout = 15
        self.session = requests.Session()
        self.session.headers.update({
            "PRIVATE-TOKEN": self.token,
            "Content-Type": "application/json",
        })

    def _call(
        self,
        method: str,
        path: str,
        *,
        json: Optional[dict] = None,
        params: Optional[dict] = None,
    ) -> dict:
        url = f"{self.base_url}/api/v4{path}"
        try:
            resp = self.session.request(
                method, url, json=json, params=params, timeout=self.timeout
            )
        except requests.RequestException as e:
            logger.error("GitLab request failed: %s %s - %s", method, path, e)
            raise GitLabError(f"Network error calling GitLab: {e}") from e

        if resp.status_code >= 400:
            logger.error(
                "GitLab API error: %s %s -> %s %s",
                method,
                path,
                resp.status_code,
                resp.text,
            )
            raise GitLabError(
                f"GitLab API error: {resp.status_code}",
                status_code=resp.status_code,
                response_body=resp.text,
            )

        if resp.status_code == 204:
            return {}
        return resp.json()

    def create_repo(
        self,
        name: str,
        path: str,
        *,
        description: str = "",
        visibility: str = "private",
    ) -> GitLabRepo:
        """Create a new project in the configured group."""
        payload = {
            "name": name,
            "path": path,
            "description": description,
            "visibility": visibility,
            "initialize_with_readme": True,
            "namespace_id": self.group_id,
        }
        data = self._call("POST", "/projects", json=payload)
        return GitLabRepo(
            id=data["id"],
            web_url=data["web_url"],
            ssh_url_to_repo=data["ssh_url_to_repo"],
            http_url_to_repo=data["http_url_to_repo"],
            path=data["path"],
            full_path=data["path_with_namespace"],
        )

    def set_member(
        self,
        project_id: int,
        user_id: int,
        access_level: int,
    ) -> dict:
        """Add or update a project member. Uses POST, falls back to PUT on 409."""
        path = f"/projects/{project_id}/members"
        payload = {"user_id": user_id, "access_level": access_level}
        try:
            return self._call("POST", path, json=payload)
        except GitLabError as e:
            if e.status_code == 409:
                return self._call("PUT", f"{path}/{user_id}", json=payload)
            raise

    def invite_email(
        self,
        project_id: int,
        email: str,
        access_level: int,
    ) -> dict:
        """Invite a user by email to the project."""
        path = f"/projects/{project_id}/invitations"
        payload = {"email": email, "access_level": access_level}
        return self._call("POST", path, json=payload)

    def remove_member(self, project_id: int, user_id: int) -> None:
        """Remove a member from the project."""
        self._call("DELETE", f"/projects/{project_id}/members/{user_id}")

    def list_commits(
        self,
        project_id: int,
        ref: Optional[str] = None,
        per_page: int = 50,
    ) -> list[GitLabCommit]:
        """List commits for a project, optionally filtered by ref."""
        params = {"per_page": per_page}
        if ref:
            params["ref_name"] = ref
        data = self._call("GET", f"/projects/{project_id}/repository/commits", params=params)
        return [
            GitLabCommit(
                id=c["id"],
                short_id=c["short_id"],
                title=c["title"],
                author_name=c["author_name"],
                author_email=c["author_email"],
                created_at=c["created_at"],
                web_url=c["web_url"],
            )
            for c in data
        ]

    def get_repository_tree(
        self,
        project_id: int,
        path: str = "",
        ref: Optional[str] = None,
        recursive: bool = False,
        per_page: int = 100,
    ) -> list[GitLabTreeItem]:
        """Get repository tree (files and directories)."""
        params = {"per_page": per_page}
        if path:
            params["path"] = path
        if ref:
            params["ref_name"] = ref
        if recursive:
            params["recursive"] = "true"
        data = self._call("GET", f"/projects/{project_id}/repository/tree", params=params)
        return [
            GitLabTreeItem(
                id=item["id"],
                name=item["name"],
                type=item["type"],
                path=item["path"],
                mode=item["mode"],
            )
            for item in data
        ]

    def get_file(
        self,
        project_id: int,
        file_path: str,
        ref: Optional[str] = None,
    ) -> GitLabFile:
        """Get file contents from repository."""
        params = {}
        if ref:
            params["ref"] = ref
        # GitLab requires file_path to be URL encoded
        from urllib.parse import quote
        encoded_path = quote(file_path, safe="")
        data = self._call("GET", f"/projects/{project_id}/repository/files/{encoded_path}", params=params)
        return GitLabFile(
            file_name=data["file_name"],
            file_path=data["file_path"],
            size=data["size"],
            encoding=data["encoding"],
            content=data["content"],
            content_sha256=data["content_sha256"],
            ref=data["ref"],
            blob_id=data["blob_id"],
            commit_id=data["commit_id"],
            last_commit_id=data["last_commit_id"],
        )

    def get_file_raw(
        self,
        project_id: int,
        file_path: str,
        ref: Optional[str] = None,
    ) -> bytes:
        """Get raw file contents (binary)."""
        params = {}
        if ref:
            params["ref"] = ref
        from urllib.parse import quote
        encoded_path = quote(file_path, safe="")
        url = f"{self.base_url}/api/v4/projects/{project_id}/repository/files/{encoded_path}/raw"
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as e:
            logger.error("GitLab request failed: GET %s - %s", url, e)
            raise GitLabError(f"Network error calling GitLab: {e}") from e

        if resp.status_code >= 400:
            logger.error(
                "GitLab API error: GET %s -> %s %s",
                url,
                resp.status_code,
                resp.text,
            )
            raise GitLabError(
                f"GitLab API error: {resp.status_code}",
                status_code=resp.status_code,
                response_body=resp.text,
            )
        return resp.content

    def list_branches(
        self,
        project_id: int,
        per_page: int = 50,
    ) -> list[dict]:
        """List repository branches."""
        params = {"per_page": per_page}
        data = self._call("GET", f"/projects/{project_id}/repository/branches", params=params)
        return data

    def get_default_branch(self, project_id: int) -> str:
        """Get the default branch name for a project."""
        data = self._call("GET", f"/projects/{project_id}")
        return data.get("default_branch", "main")

    def archive(self, project_id: int) -> dict:
        """Archive a project (soft delete)."""
        return self._call("POST", f"/projects/{project_id}/archive")

    # --- User management methods ---

    def find_user_by_email(self, email: str) -> Optional[GitLabUser]:
        """Find a user by email address. Returns None if not found."""
        data = self._call("GET", "/users", params={"search": email})
        for u in data:
            if u.get("email", "").lower() == email.lower():
                return GitLabUser(
                    id=u["id"],
                    username=u["username"],
                    email=u["email"],
                    name=u["name"],
                    state=u["state"],
                    web_url=u["web_url"],
                )
        return None

    def find_user_by_id(self, user_id: int) -> Optional[GitLabUser]:
        """Find a user by ID. Returns None if not found."""
        try:
            data = self._call("GET", f"/users/{user_id}")
            return GitLabUser(
                id=data["id"],
                username=data["username"],
                email=data["email"],
                name=data["name"],
                state=data["state"],
                web_url=data["web_url"],
            )
        except GitLabError as e:
            if e.status_code == 404:
                return None
            raise

    def find_user_by_username(self, username: str) -> Optional[GitLabUser]:
        """Find a user by username. Returns None if not found."""
        data = self._call("GET", "/users", params={"username": username})
        if data:
            u = data[0]
            return GitLabUser(
                id=u["id"],
                username=u["username"],
                email=u["email"],
                name=u["name"],
                state=u["state"],
                web_url=u["web_url"],
            )
        return None

    def _generate_random_password(self, length: int = 32) -> str:
        """Generate a cryptographically secure random password."""
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        return "".join(secrets.choice(alphabet) for _ in range(length))

    def _generate_username_from_email(self, email: str) -> str:
        """Generate a valid GitLab username from email local part."""
        local_part = email.split("@")[0].lower()
        # GitLab username: lowercase letters, digits, underscores, dots, hyphens
        # Must start with letter or digit, 1-255 chars
        allowed = set(string.ascii_lowercase + string.digits + "_.-")
        username = "".join(c for c in local_part if c in allowed)
        # Ensure starts with alphanumeric
        if username and not username[0].isalnum():
            username = "u" + username
        # Truncate to reasonable length
        username = username[:60]
        return username or "user"

    def create_user(
        self,
        email: str,
        username: str,
        name: str,
    ) -> GitLabUser:
        """Create a new user with random password, skip confirmation."""
        password = self._generate_random_password()
        payload = {
            "email": email,
            "username": username,
            "name": name,
            "password": password,
            "password_confirmation": password,
            "skip_confirmation": True,
            "force_random_password": True,
            "can_create_group": False,
            "projects_limit": 0,
        }
        data = self._call("POST", "/users", json=payload)
        # Password is never logged or returned
        return GitLabUser(
            id=data["id"],
            username=data["username"],
            email=data["email"],
            name=data["name"],
            state=data["state"],
            web_url=data["web_url"],
        )

    def update_user(self, user_id: int, **kwargs) -> GitLabUser:
        """Update user attributes. Allowed: name, username, email, avatar, etc."""
        data = self._call("PUT", f"/users/{user_id}", json=kwargs)
        return GitLabUser(
            id=data["id"],
            username=data["username"],
            email=data["email"],
            name=data["name"],
            state=data["state"],
            web_url=data["web_url"],
        )

    def block_user(self, user_id: int) -> None:
        """Block a user (prevents login, keeps data)."""
        self._call("POST", f"/users/{user_id}/block")

    def unblock_user(self, user_id: int) -> None:
        """Unblock a previously blocked user."""
        self._call("POST", f"/users/{user_id}/unblock")

    def set_user_password(self, user_id: int, password: str) -> None:
        """Set a new password for a user."""
        self._call("PUT", f"/users/{user_id}", json={"password": password, "password_confirmation": password})

    def create_personal_access_token(
        self,
        user_id: int,
        name: str,
        scopes: list[str],
        expires_at: Optional[str] = None,
    ) -> str:
        """
        Create a personal access token for a user (admin endpoint, no sudo scope).
        Returns the token value ONCE (never stored).
        """
        payload = {
            "name": name,
            "scopes": scopes,
        }
        if expires_at:
            payload["expires_at"] = expires_at
        data = self._call("POST", f"/users/{user_id}/personal_access_tokens", json=payload)
        return data["token"]

    def revoke_all_personal_access_tokens(self, user_id: int) -> None:
        """
        Revoke all personal access tokens for a user.
        Called when a user is deactivated in PLMS.
        """
        try:
            tokens = self._call("GET", f"/users/{user_id}/personal_access_tokens")
            for token in tokens:
                token_id = token.get("id")
                if token_id:
                    self._call("DELETE", f"/users/{user_id}/personal_access_tokens/{token_id}")
            logger.info("Revoked %d personal access tokens for user %d", len(tokens), user_id)
        except GitLabError as e:
            if e.status_code == 404:
                # User not found, nothing to revoke
                return
            logger.warning("Failed to revoke PATs for user %d: %s", user_id, e)
            raise



class FakeGitLabClient:
    """In-memory fake GitLab client for testing.

    Mimics the GitLabClient interface without network calls.
    """
    def __init__(self):
        self._users = {}  # user_id -> GitLabUser
        self._users_by_email = {}
        self._users_by_username = {}
        self._next_user_id = 1000
        self._fail_next = None

    def set_fail(self, error):
        self._fail_next = error

    def _check_fail(self):
        if self._fail_next:
            err = self._fail_next
            self._fail_next = None
            raise err

    def find_user_by_email(self, email: str):
        self._check_fail()
        return self._users_by_email.get(email.lower())

    def find_user_by_id(self, user_id: int):
        self._check_fail()
        return self._users.get(user_id)

    def find_user_by_username(self, username: str):
        self._check_fail()
        return self._users_by_username.get(username.lower())

    def create_user(self, email: str, username: str, name: str):
        self._check_fail()
        user_id = self._next_user_id
        self._next_user_id += 1
        user = GitLabUser(
            id=user_id,
            username=username,
            email=email,
            name=name,
            state="active",
            web_url=f"http://gitlab.localtest.me:8929/{username}",
        )
        self._users[user_id] = user
        self._users_by_email[email.lower()] = user
        self._users_by_username[username.lower()] = user
        return user

    def update_user(self, user_id: int, **kwargs):
        self._check_fail()
        user = self._users.get(user_id)
        if not user:
            raise GitLabError("User not found", status_code=404)
        # Update fields
        for k, v in kwargs.items():
            if hasattr(user, k):
                setattr(user, k, v)
        if "username" in kwargs:
            old_un = user.username
            user.username = kwargs["username"]
            self._users_by_username.pop(old_un.lower(), None)
            self._users_by_username[user.username.lower()] = user
        if "email" in kwargs:
            old_em = user.email
            user.email = kwargs["email"]
            self._users_by_email.pop(old_em.lower(), None)
            self._users_by_email[user.email.lower()] = user
        return user

    def block_user(self, user_id: int):
        self._check_fail()
        user = self._users.get(user_id)
        if user:
            user.state = "blocked"

    def unblock_user(self, user_id: int):
        self._check_fail()
        user = self._users.get(user_id)
        if user:
            user.state = "active"

    def set_user_password(self, user_id: int, password: str):
        self._check_fail()
        # No-op for fake

    def create_personal_access_token(self, user_id: int, name: str, scopes: list[str], expires_at: str = None):
        self._check_fail()
        return "fake-pat-" + str(user_id)

    def revoke_all_personal_access_tokens(self, user_id: int):
        self._check_fail()
        # No-op for fake
        return

    def create_repo(self, name: str, path: str, description: str = "", visibility: str = "private"):
        self._check_fail()
        return GitLabRepo(
            id=self._next_user_id,
            web_url=f"http://gitlab.localtest.me:8929/test/{path}",
            ssh_url_to_repo=f"git@gitlab.localtest.me:2224/test/{path}.git",
            http_url_to_repo=f"http://gitlab.localtest.me:8929/test/{path}.git",
            path=path,
            full_path=f"test/{path}",
        )

    def set_member(self, project_id: int, user_id: int, access_level: int):
        self._check_fail()
        return {}

    def remove_member(self, project_id: int, user_id: int):
        self._check_fail()

    def list_commits(self, project_id: int, ref: str = None, per_page: int = 50):
        self._check_fail()
        return []

    def get_repository_tree(self, project_id: int, path: str = "", ref: str = None, recursive: bool = False, per_page: int = 100):
        self._check_fail()
        return []

    def get_file(self, project_id: int, file_path: str, ref: str = None):
        self._check_fail()
        return GitLabFile(
            file_name="test.txt",
            file_path=file_path,
            size=10,
            encoding="base64",
            content="dGVzdA==",
            content_sha256="abc",
            ref="main",
            blob_id="abc",
            commit_id="abc",
            last_commit_id="abc",
        )

    def get_file_raw(self, project_id: int, file_path: str, ref: str = None):
        self._check_fail()
        return b"test"

    def list_branches(self, project_id: int, per_page: int = 50):
        self._check_fail()
        return [{"name": "main"}]

    def get_default_branch(self, project_id: int):
        self._check_fail()
        return "main"

    def archive(self, project_id: int):
        self._check_fail()
        return {}


def is_configured() -> bool:
    """True when a GitLab service token is set.

    GitLab is optional: with GITLAB_SYNC_TOKEN empty, PLMS runs without repo
    provisioning or account sync instead of failing requests.
    """
    return bool(getattr(settings, "GITLAB_SYNC_TOKEN", ""))


def get_client() -> GitLabClient:
    """Get a configured GitLabClient instance."""
    return GitLabClient()