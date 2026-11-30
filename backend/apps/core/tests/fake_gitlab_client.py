"""
Fake GitLab client for testing.

Mimics the GitLabClient interface without network calls.
"""

from apps.core.gitlab_client import GitLabError, GitLabUser, GitLabRepo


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

    # Additional methods for testing
    def create_user_with_id(self, user_id: int, email: str, username: str, name: str, state: str = "active"):
        """Create a user with a specific ID (for testing)."""
        if user_id in self._users:
            raise GitLabError("User ID already exists", status_code=409)
        user = GitLabUser(
            id=user_id,
            username=username,
            email=email,
            name=name,
            state=state,
            web_url=f"http://gitlab.localtest.me:8929/{username}",
        )
        self._users[user_id] = user
        self._users_by_email[email.lower()] = user
        self._users_by_username[username.lower()] = user
        if user_id >= self._next_user_id:
            self._next_user_id = user_id + 1
        return user

    def get_user(self, user_id: int):
        return self._users.get(user_id)

    def get_user_by_email(self, email: str):
        return self._users_by_email.get(email.lower())

    def get_user_by_username(self, username: str):
        return self._users_by_username.get(username.lower())