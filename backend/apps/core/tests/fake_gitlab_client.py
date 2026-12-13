"""In-memory stand-in for apps.core.gitlab_client.GitLabClient (tests only)."""
from apps.core.gitlab_client import GitLabError, GitLabRepo, GitLabUser


class FakeGitLabClient:
    BOT_ID = 1

    def __init__(self):
        self.users: dict[int, GitLabUser] = {}
        self.identities: dict[int, tuple[str, str]] = {}
        self.groups: dict[str, dict] = {"plms": {"id": 100, "full_path": "plms"}}
        self.projects: dict[int, dict] = {}
        self.members: dict[int, dict[int, int]] = {}
        self.calls: list[str] = []
        self._next = 1000
        self._fail = None
        self.down = False  # every call fails like a network outage

    def fail_with(self, error: Exception):
        self._fail = error

    def _tick(self, name):
        self.calls.append(name)
        if self.down:
            raise GitLabError("Network error calling GitLab: down")
        if self._fail:
            err, self._fail = self._fail, None
            raise err
        self._next += 1
        return self._next

    # users
    def _out(self, user):
        """Return a user the way the admin API does: with its SSO identities."""
        if user is not None:
            link = self.identities.get(user.id)
            user.identities = [{"provider": link[0], "extern_uid": link[1]}] if link else []
        return user

    def current_user_id(self):
        return self.BOT_ID

    def find_user_by_id(self, user_id):
        self._tick("find_user_by_id")
        return self._out(self.users.get(user_id))

    def find_user_by_email(self, email):
        self._tick("find_user_by_email")
        return self._out(next((u for u in self.users.values() if u.email.lower() == email.lower()), None))

    def find_user_by_username(self, username):
        self._tick("find_user_by_username")
        return self._out(next((u for u in self.users.values() if u.username == username), None))

    def find_user_by_extern_uid(self, provider, extern_uid):
        self._tick("find_user_by_extern_uid")
        uid = next((i for i, v in self.identities.items() if v == (provider, extern_uid)), None)
        return self._out(self.users.get(uid))

    def create_user(self, email, username, name, *, provider="", extern_uid=""):
        uid = self._tick("create_user")
        if any(u.username == username for u in self.users.values()):
            raise GitLabError("Username has already been taken", status_code=409)
        self.users[uid] = GitLabUser(uid, username, email, name, "active", f"http://gitlab/{username}")
        if provider:
            self.identities[uid] = (provider, extern_uid)
        return self._out(self.users[uid])

    def link_identity(self, user_id, provider, extern_uid):
        self._tick("link_identity")
        self.identities[user_id] = (provider, extern_uid)

    def block_user(self, user_id):
        self._tick("block_user")
        self.users[user_id].state = "blocked"

    def unblock_user(self, user_id):
        self._tick("unblock_user")
        self.users[user_id].state = "active"

    def create_personal_access_token(self, user_id, name, scopes, expires_at=None):
        self._tick("create_personal_access_token")
        return "glpat-fake"

    def revoke_all_personal_access_tokens(self, user_id):
        self._tick("revoke_all_personal_access_tokens")

    def set_user_password(self, user_id, password):
        self._tick("set_user_password")

    # groups and projects
    def get_group(self, full_path):
        self._tick("get_group")
        return self.groups.get(full_path)

    def create_group(self, name, path, parent_id):
        gid = self._tick("create_group")
        parent = next(g for g in self.groups.values() if g["id"] == parent_id)
        group = {"id": gid, "name": name, "full_path": f"{parent['full_path']}/{path}"}
        self.groups[group["full_path"]] = group
        return group

    @staticmethod
    def _repo(pid, full):
        return GitLabRepo(pid, f"http://gitlab/{full}", f"ssh://git@gitlab/{full}.git",
                          f"http://gitlab/{full}.git", full.rsplit("/", 1)[-1], full)

    def create_repo(self, name, path, *, description="", visibility="private", namespace_id=None):
        pid = self._tick("create_repo")
        ns = next(g for g in self.groups.values() if g["id"] == namespace_id)
        full = f"{ns['full_path']}/{path}"
        if any(p["full_path"] == full for p in self.projects.values()):
            raise GitLabError("has already been taken", status_code=400)
        self.projects[pid] = {"id": pid, "full_path": full, "name": name, "description": description}
        self.members[pid] = {self.BOT_ID: 50}
        return self._repo(pid, full)

    def get_project(self, full_path):
        self._tick("get_project")
        p = next((p for p in self.projects.values() if p["full_path"] == full_path), None)
        return self._repo(p["id"], full_path) if p else None

    def archive(self, project_id):
        self._tick("archive")
        self.projects[project_id]["archived"] = True
        return {}

    def list_members(self, project_id):
        self._tick("list_members")
        return dict(self.members.get(project_id, {}))

    def set_member(self, project_id, user_id, access_level):
        self._tick("set_member")
        self.members.setdefault(project_id, {})[user_id] = access_level
        return {}

    def remove_member(self, project_id, user_id):
        self._tick("remove_member")
        self.members.get(project_id, {}).pop(user_id, None)

    # repository browsing used by API views
    def list_commits(self, project_id, ref=None, per_page=50):
        return []

    def get_repository_tree(self, project_id, path="", ref=None, recursive=False, per_page=100):
        return []

    def list_branches(self, project_id, per_page=50):
        return [{"name": "main"}]

    def get_default_branch(self, project_id):
        return "main"
