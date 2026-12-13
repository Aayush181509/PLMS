# GitLab Repository Provisioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every PLMS project gets a private GitLab repository at `plms/<org slug>/<classroom>/<project>` whose members always match PLMS roles, and every PLMS user involved gets a GitLab account already linked to PLMS sign-in.

**Architecture:** A GitLab service account (`plms-bot`, created once by a `gitlab-rails runner` script) owns the top-level `plms` group and holds the API token. PLMS calls GitLab synchronously and never lets a GitLab failure break a PLMS action. One idempotent function per concern: `ensure_gitlab_user(identity)` (account + SSO link + blocked state), `provision(project)` (group path + repo), `sync_members(project)` (desired-vs-actual diff, including removals). Signals and API endpoints call them on change; a `gitlab_sync` management command run from cron repairs anything a failed call missed. The unused outbox, the duplicate `auth/gitlab_sync.py`, and the four old GitLab commands are deleted.

**Tech Stack:** Django 5, django-ninja, requests, GitLab CE 19.5 REST API v4, `gitlab-rails runner` (Ruby), Docker Compose.

## Global Constraints

- Access rules (decided by the user, verbatim intent):
  - Classroom faculty and faculty project owner: **Maintainer (40)**.
  - Students: **Developer (30)**; `repo_access=read` or project frozen: **Reporter (20)**; `repo_access=none`: **not a member**.
  - Mentors: **Reporter (20)**.
  - Organization admins (role `organization`, same org): **Reporter (20)** on every repo of their org.
  - PLMS super admins (role `admin`): **Reporter (20)** on every repo.
  - No human gets GitLab instance admin; only the break-glass `root` and the `plms-bot` service account are admins.
  - A person with several roles gets the highest level.
  - Inactive PLMS identities (`is_active=False` or `account_status != "ACTIVE"`) get no membership and their GitLab account is blocked.
- Repo layout: group per classroom — `plms/<org slug>/<classroom slug>-<6 hex of classroom id>/<project title slug, max 40>-<6 hex of project id>`. Projects without a classroom go in `plms/<org slug>/no-classroom/`.
- GitLab users are created with `provider=openid_connect`, `extern_uid=str(identity.id)` (the OIDC `sub`, no prefix), `skip_confirmation`, random password, `projects_limit=0`, `can_create_group=false`.
- PLMS must keep working when GitLab is down or `GITLAB_SYNC_TOKEN` is empty: GitLab functions never raise into API handlers.
- Never commit `.env`, `deploy/*.env`, `seed/`. Never print the sync token except in the bootstrap script output the operator runs.
- Tests: `cd backend && DJANGO_DEBUG=True REDIS_URL= DJANGO_LOG_LEVEL=CRITICAL <venv>/bin/python manage.py test <labels>`. No test may call a real GitLab.

---

## File Structure

| File | Responsibility |
|---|---|
| `deploy/gitlab-bootstrap.rb` (new) | One-off Ruby run inside the GitLab container: create `plms-bot` admin, `plms` group, new API token; print env lines. |
| `backend/apps/core/gitlab_client.py` | REST wrapper. Add groups, member listing, extern_uid lookup, user creation with SSO identity. Remove in-module `FakeGitLabClient`. |
| `backend/apps/core/tests/fake_gitlab_client.py` | The single in-memory fake (users, groups, projects, members). |
| `backend/apps/core/gitlab_users.py` | Rewritten small: `ensure_gitlab_user`, `block_gitlab_user`, push-token/password helpers. No outbox. |
| `backend/apps/auth/gitlab_sync.py` | Deleted (callers use `ensure_gitlab_user`). |
| `backend/apps/core/repo_service.py` | Rewritten: `namespace_for`, `desired_access`, `provision`, `sync_members`. |
| `backend/apps/core/signals.py` | Add classroom faculty-change sync. |
| `backend/apps/core/management/commands/gitlab_sync.py` (new) | Full reconcile. Replaces `provision_repos`, `gitlab_backfill`, `gitlab_reconcile`, `sync_gitlab_users`, `process_gitlab_outbox` (deleted). |
| `backend/apps/core/models.py` + migration | Drop `GitLabOutbox`, `GitLabOutboxEvent`. |
| `.env.example`, `docs/RUNNING_AND_DEPLOYMENT.md` | `GITLAB_URL`, `GITLAB_GROUP_ID`, bootstrap + cron instructions. |

---

### Task 1: GitLab service account bootstrap

**Files:**
- Create: `deploy/gitlab-bootstrap.rb`
- Modify: `.env.example` (GitLab block)

**Interfaces:**
- Produces: env vars `GITLAB_URL=http://gitlab`, `GITLAB_SYNC_TOKEN=<token>`, `GITLAB_GROUP_ID=<id of group plms>` consumed by `settings.GITLAB_URL / GITLAB_SYNC_TOKEN / GITLAB_GROUP_ID`.

- [ ] **Step 1: Write the script**

```ruby
# PLMS <-> GitLab bootstrap. Run inside the GitLab container:
#   docker compose cp deploy/gitlab-bootstrap.rb gitlab:/tmp/plms-bootstrap.rb
#   docker compose exec gitlab gitlab-rails runner /tmp/plms-bootstrap.rb
# Idempotent. Each run revokes the previous "plms-sync" token and prints a new one.
# Copy the two printed lines into .env, then: docker compose up -d backend (or backend-dev)

BOT_USERNAME = 'plms-bot'
GROUP_PATH   = 'plms'

def unwrap(result, key)
  result.respond_to?(:payload) ? result.payload[key] : result
end

org = defined?(Organizations::Organization) ? Organizations::Organization.default_organization : nil

bot = User.find_by_username(BOT_USERNAME)
unless bot
  password = SecureRandom.base64(48)
  params = {
    username: BOT_USERNAME, name: 'PLMS Sync', email: 'plms-bot@plms.invalid',
    password: password, password_confirmation: password,
    admin: true, skip_confirmation: true, can_create_group: true, projects_limit: 100_000
  }
  params[:organization_id] = org.id if org
  bot = unwrap(Users::CreateService.new(nil, params).execute, :user)
  raise "could not create #{BOT_USERNAME}: #{bot.errors.full_messages.join(', ')}" unless bot&.persisted?
end
bot.update!(admin: true) unless bot.admin?

group = Group.find_by_full_path(GROUP_PATH)
unless group
  params = { name: 'PLMS', path: GROUP_PATH, visibility_level: Gitlab::VisibilityLevel::PRIVATE }
  params[:organization_id] = org.id if org
  group = unwrap(Groups::CreateService.new(bot, params).execute, :group)
  raise "could not create group #{GROUP_PATH}: #{group.errors.full_messages.join(', ')}" unless group&.persisted?
end
group.add_owner(bot) unless group.owners.include?(bot)

bot.personal_access_tokens.active.where(name: 'plms-sync').each(&:revoke!)
token = bot.personal_access_tokens.create!(
  name: 'plms-sync', scopes: ['api'], expires_at: 364.days.from_now.to_date,
  **(org && PersonalAccessToken.column_names.include?('organization_id') ? { organization_id: org.id } : {})
)

puts "GITLAB_SYNC_TOKEN=#{token.token}"
puts "GITLAB_GROUP_ID=#{group.id}"
puts "# token expires #{token.expires_at} - rerun this script before then"
```

- [ ] **Step 2: Run it against the local GitLab (container `plms-gitlab` must be healthy)**

Run: `docker compose cp deploy/gitlab-bootstrap.rb gitlab:/tmp/plms-bootstrap.rb && docker compose exec gitlab gitlab-rails runner /tmp/plms-bootstrap.rb`
Expected: two lines `GITLAB_SYNC_TOKEN=glpat-...` and `GITLAB_GROUP_ID=<n>`. If a GitLab 19 API differs (service return type, token params), fix the script and rerun until it prints both lines; run it a second time to confirm idempotency.

- [ ] **Step 3: Wire env and verify the token**

Write the printed values plus `GITLAB_URL=http://gitlab` into the root `.env` (git-ignored; do not echo the token to chat). In `.env.example` replace the `GITLAB_SYNC_TOKEN` comment block with:

```bash
# Repository provisioning. Fill these from the bootstrap script output:
#   docker compose cp deploy/gitlab-bootstrap.rb gitlab:/tmp/plms-bootstrap.rb
#   docker compose exec gitlab gitlab-rails runner /tmp/plms-bootstrap.rb
# Empty token = PLMS runs without creating repositories.
GITLAB_URL=http://gitlab
GITLAB_SYNC_TOKEN=
GITLAB_GROUP_ID=
```

Run: `docker compose up -d backend-dev && docker compose exec backend-dev python -c "import os,requests;print(requests.get(os.environ['GITLAB_URL']+'/api/v4/user',headers={'PRIVATE-TOKEN':os.environ['GITLAB_SYNC_TOKEN']}).json()['username'])"`
Expected: `plms-bot`

- [ ] **Step 4: Commit**

```bash
git add deploy/gitlab-bootstrap.rb .env.example
git commit -m "feat(gitlab): bootstrap script for the plms-bot service account and plms group"
```

---

### Task 2: GitLab client additions and a single fake

**Files:**
- Modify: `backend/apps/core/gitlab_client.py`
- Rewrite: `backend/apps/core/tests/fake_gitlab_client.py`
- Test: `backend/apps/core/tests/test_gitlab_client.py` (new)

**Interfaces:**
- Produces (on both `GitLabClient` and `FakeGitLabClient`):
  - `find_user_by_extern_uid(provider: str, extern_uid: str) -> Optional[GitLabUser]`
  - `create_user(email: str, username: str, name: str, *, provider: str = "", extern_uid: str = "") -> GitLabUser`
  - `link_identity(user_id: int, provider: str, extern_uid: str) -> None`
  - `get_group(full_path: str) -> Optional[dict]` (`{"id", "full_path"}`)
  - `create_group(name: str, path: str, parent_id: int) -> dict`
  - `create_repo(name, path, *, description="", visibility="private", namespace_id=None) -> GitLabRepo`
  - `list_members(project_id: int) -> dict[int, int]` (user id → access level, direct members)
  - existing: `find_user_by_id`, `find_user_by_email`, `find_user_by_username`, `block_user`, `unblock_user`, `set_member`, `remove_member`, `create_personal_access_token`, `revoke_all_personal_access_tokens`, `set_user_password`, repo read methods.
- `FakeGitLabClient` extra test helpers: `.users` (id→GitLabUser), `.identities` (id→(provider, extern_uid)), `.groups` (full_path→dict), `.projects` (id→dict with `full_path`), `.members` (project id→{user id: level}), `.fail_with(error)` (next call raises).

- [ ] **Step 1: Write failing client tests (mock `requests.Session.request`)**

```python
# backend/apps/core/tests/test_gitlab_client.py
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from apps.core.gitlab_client import GitLabClient


def _resp(status=200, data=None):
    r = MagicMock(status_code=status, text="")
    r.json.return_value = data if data is not None else {}
    return r


USER = {"id": 7, "username": "ram", "email": "ram@kings.edu.np", "name": "Ram", "state": "active", "web_url": "u"}


@override_settings(GITLAB_URL="http://gitlab", GITLAB_SYNC_TOKEN="t", GITLAB_GROUP_ID="3")
class GitLabClientTest(SimpleTestCase):
    def test_create_user_sends_sso_identity(self):
        with patch("requests.Session.request", return_value=_resp(201, USER)) as req:
            GitLabClient().create_user("ram@kings.edu.np", "ram", "Ram", provider="openid_connect", extern_uid="abc")
        body = req.call_args.kwargs["json"]
        self.assertEqual(body["provider"], "openid_connect")
        self.assertEqual(body["extern_uid"], "abc")
        self.assertTrue(body["skip_confirmation"])
        self.assertEqual(body["projects_limit"], 0)
        self.assertNotIn("password", body)

    def test_find_user_by_extern_uid(self):
        with patch("requests.Session.request", return_value=_resp(200, [USER])) as req:
            user = GitLabClient().find_user_by_extern_uid("openid_connect", "abc")
        self.assertEqual(user.id, 7)
        self.assertEqual(req.call_args.kwargs["params"], {"provider": "openid_connect", "extern_uid": "abc"})

    def test_get_group_404_is_none(self):
        with patch("requests.Session.request", return_value=_resp(404)):
            self.assertIsNone(GitLabClient().get_group("plms/kings"))

    def test_get_group_encodes_path(self):
        with patch("requests.Session.request", return_value=_resp(200, {"id": 9, "full_path": "plms/kings"})) as req:
            GitLabClient().get_group("plms/kings")
        self.assertTrue(req.call_args.args[1].endswith("/api/v4/groups/plms%2Fkings"))

    def test_list_members_maps_levels(self):
        data = [{"id": 1, "access_level": 50}, {"id": 7, "access_level": 30}]
        with patch("requests.Session.request", return_value=_resp(200, data)):
            self.assertEqual(GitLabClient().list_members(5), {1: 50, 7: 30})

    def test_create_repo_uses_given_namespace(self):
        repo = {"id": 5, "web_url": "w", "ssh_url_to_repo": "s", "http_url_to_repo": "h",
                "path": "p", "path_with_namespace": "plms/k/c/p"}
        with patch("requests.Session.request", return_value=_resp(201, repo)) as req:
            GitLabClient().create_repo("P", "p", namespace_id=42)
        self.assertEqual(req.call_args.kwargs["json"]["namespace_id"], 42)
```

- [ ] **Step 2: Run, expect failures** (`create_user() got an unexpected keyword argument 'provider'`, missing methods)

Run: `manage.py test apps.core.tests.test_gitlab_client`

- [ ] **Step 3: Implement in `gitlab_client.py`**

Add `from urllib.parse import quote` and a helper `_user(u: dict) -> GitLabUser` returning `GitLabUser(id=u["id"], username=u["username"], email=u.get("email", ""), name=u["name"], state=u["state"], web_url=u["web_url"])`; use it in the existing `find_user_*`/`update_user` methods. Replace `create_user` and `create_repo`, add the new methods:

```python
    def create_user(self, email: str, username: str, name: str, *,
                    provider: str = "", extern_uid: str = "") -> GitLabUser:
        """Create a user that signs in through PLMS (no password is ever shown)."""
        payload = {
            "email": email, "username": username, "name": name,
            "force_random_password": True, "skip_confirmation": True,
            "can_create_group": False, "projects_limit": 0,
        }
        if provider and extern_uid:
            payload.update(provider=provider, extern_uid=extern_uid)
        return _user(self._call("POST", "/users", json=payload))

    def find_user_by_extern_uid(self, provider: str, extern_uid: str) -> Optional[GitLabUser]:
        data = self._call("GET", "/users", params={"provider": provider, "extern_uid": extern_uid})
        return _user(data[0]) if data else None

    def link_identity(self, user_id: int, provider: str, extern_uid: str) -> None:
        self._call("PUT", f"/users/{user_id}", json={"provider": provider, "extern_uid": extern_uid})

    def get_group(self, full_path: str) -> Optional[dict]:
        try:
            data = self._call("GET", f"/groups/{quote(full_path, safe='')}")
        except GitLabError as e:
            if e.status_code == 404:
                return None
            raise
        return {"id": data["id"], "full_path": data["full_path"]}

    def create_group(self, name: str, path: str, parent_id: int) -> dict:
        data = self._call("POST", "/groups", json={
            "name": name, "path": path, "parent_id": parent_id, "visibility": "private",
        })
        return {"id": data["id"], "full_path": data["full_path"]}

    def create_repo(self, name: str, path: str, *, description: str = "",
                    visibility: str = "private", namespace_id: Optional[int] = None) -> GitLabRepo:
        data = self._call("POST", "/projects", json={
            "name": name, "path": path, "description": description,
            "visibility": visibility, "initialize_with_readme": True,
            "namespace_id": namespace_id or self.group_id,
        })
        return GitLabRepo(id=data["id"], web_url=data["web_url"],
                          ssh_url_to_repo=data["ssh_url_to_repo"],
                          http_url_to_repo=data["http_url_to_repo"],
                          path=data["path"], full_path=data["path_with_namespace"])

    def list_members(self, project_id: int) -> dict[int, int]:
        """Direct members only (not inherited from groups): user id -> access level."""
        out: dict[int, int] = {}
        page = 1
        while True:
            data = self._call("GET", f"/projects/{project_id}/members",
                              params={"per_page": 100, "page": page})
            for m in data:
                out[m["id"]] = m["access_level"]
            if len(data) < 100:
                return out
            page += 1
```

Delete `invite_email`, `_generate_username_from_email`, and the in-module `FakeGitLabClient` class. Keep `_generate_random_password` (used by `set_gitlab_web_password`).

- [ ] **Step 4: Rewrite the fake** (`backend/apps/core/tests/fake_gitlab_client.py`)

```python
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

    def fail_with(self, error: Exception):
        self._fail = error

    def _tick(self, name):
        self.calls.append(name)
        if self._fail:
            err, self._fail = self._fail, None
            raise err
        self._next += 1
        return self._next

    # users
    def find_user_by_id(self, user_id):
        self._tick("find_user_by_id")
        return self.users.get(user_id)

    def find_user_by_email(self, email):
        self._tick("find_user_by_email")
        return next((u for u in self.users.values() if u.email.lower() == email.lower()), None)

    def find_user_by_username(self, username):
        self._tick("find_user_by_username")
        return next((u for u in self.users.values() if u.username == username), None)

    def find_user_by_extern_uid(self, provider, extern_uid):
        self._tick("find_user_by_extern_uid")
        uid = next((i for i, v in self.identities.items() if v == (provider, extern_uid)), None)
        return self.users.get(uid)

    def create_user(self, email, username, name, *, provider="", extern_uid=""):
        uid = self._tick("create_user")
        if any(u.username == username for u in self.users.values()):
            raise GitLabError("Username has already been taken", status_code=409)
        self.users[uid] = GitLabUser(uid, username, email, name, "active", f"http://gitlab/{username}")
        if provider:
            self.identities[uid] = (provider, extern_uid)
        return self.users[uid]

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
        group = {"id": gid, "full_path": f"{parent['full_path']}/{path}"}
        self.groups[group["full_path"]] = group
        return group

    def create_repo(self, name, path, *, description="", visibility="private", namespace_id=None):
        pid = self._tick("create_repo")
        ns = next(g for g in self.groups.values() if g["id"] == namespace_id)
        full = f"{ns['full_path']}/{path}"
        self.projects[pid] = {"id": pid, "full_path": full, "name": name}
        self.members[pid] = {self.BOT_ID: 50}
        return GitLabRepo(pid, f"http://gitlab/{full}", f"ssh://git@gitlab/{full}.git",
                          f"http://gitlab/{full}.git", path, full)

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
```

`GitLabUser` is a dataclass, so `state` is assignable.

- [ ] **Step 5: Run client tests**

Run: `manage.py test apps.core.tests.test_gitlab_client` — Expected: 6 tests OK.

- [ ] **Step 6: Commit**

```bash
git add backend/apps/core/gitlab_client.py backend/apps/core/tests/fake_gitlab_client.py backend/apps/core/tests/test_gitlab_client.py
git commit -m "feat(gitlab): client support for groups, member listing and SSO-linked users"
```

(Old tests that imported the removed in-module fake are deleted or migrated in Task 3.)

---

### Task 3: One user-sync module

**Files:**
- Rewrite: `backend/apps/core/gitlab_users.py`
- Delete: `backend/apps/auth/gitlab_sync.py`, `backend/apps/auth/tests/test_gitlab_sync.py`, `backend/apps/auth/tests/test_gitlab_sync_integration.py`, `backend/apps/core/tests/test_gitlab_users.py`
- Modify: `backend/apps/auth/api.py` (imports + calls at lines ~21-22, 203, 604, 740, 792, 991, 997, 1015), `backend/apps/core/api.py` (line ~45 import, ~2078 call), `backend/apps/auth/management/commands/seed_accounts.py`
- Test: `backend/apps/core/tests/test_gitlab_user_sync.py` (new)

**Interfaces:**
- Consumes: `FakeGitLabClient` (Task 2), `get_client()`, `is_configured()`.
- Produces:
  - `PROVIDER = "openid_connect"`
  - `ensure_gitlab_user(identity: Identity, client=None) -> Optional[GitLabUser]` — find (stored id, extern_uid, email) or create; link SSO identity; block/unblock to match PLMS status; record sync fields; never raises.
  - `block_gitlab_user(identity: Identity) -> None` — block + revoke tokens if linked; never raises.
  - `create_gitlab_push_token(identity) -> Optional[str]`, `set_gitlab_web_password(identity) -> Optional[str]` (unchanged behaviour).
  - `is_identity_active(identity) -> bool`

- [ ] **Step 1: Write failing tests**

```python
# backend/apps/core/tests/test_gitlab_user_sync.py
import uuid
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabError
from apps.core.gitlab_users import PROVIDER, block_gitlab_user, ensure_gitlab_user
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _identity(**kw):
    data = {"email": f"u{uuid.uuid4().hex[:6]}@kings.edu.np", "name": "Sita Sharma",
            "role": "student", "is_active": True, "account_status": "ACTIVE"}
    data.update(kw)
    return Identity.objects.create(**data)


@override_settings(GITLAB_SYNC_TOKEN="t")
class EnsureGitLabUserTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        p = patch("apps.core.gitlab_users.get_client", return_value=self.fake)
        p.start()
        self.addCleanup(p.stop)

    def test_creates_user_linked_to_plms_sign_in(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_user_id, user.id)
        self.assertEqual(ident.gitlab_extern_uid, str(ident.id))
        self.assertEqual(ident.gitlab_sync_status, "synced")
        self.assertEqual(self.fake.identities[user.id], (PROVIDER, str(ident.id)))

    def test_is_idempotent(self):
        ident = _identity()
        first = ensure_gitlab_user(ident)
        second = ensure_gitlab_user(ident)
        self.assertEqual(first.id, second.id)
        self.assertEqual(len(self.fake.users), 1)

    def test_links_existing_account_found_by_email(self):
        ident = _identity(email="ram@kings.edu.np")
        existing = self.fake.create_user("ram@kings.edu.np", "ram", "Ram")
        user = ensure_gitlab_user(ident)
        self.assertEqual(user.id, existing.id)
        self.assertEqual(self.fake.identities[existing.id], (PROVIDER, str(ident.id)))

    def test_username_collision_gets_suffix(self):
        self.fake.create_user("other@x.np", "sita", "Other")
        user = ensure_gitlab_user(_identity(email="sita@kings.edu.np"))
        self.assertEqual(user.username, "sita2")

    def test_inactive_identity_is_blocked(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        ident.account_status = "DEACTIVATED"
        ident.save()
        ensure_gitlab_user(ident)
        self.assertEqual(self.fake.users[user.id].state, "blocked")

    def test_gitlab_error_is_recorded_not_raised(self):
        ident = _identity()
        self.fake.fail_with(GitLabError("boom", status_code=502))
        self.assertIsNone(ensure_gitlab_user(ident))
        ident.refresh_from_db()
        self.assertEqual(ident.gitlab_sync_status, "failed")
        self.assertIn("boom", ident.gitlab_last_error)

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_noop_when_not_configured(self):
        self.assertIsNone(ensure_gitlab_user(_identity()))
        self.assertEqual(self.fake.calls, [])

    def test_block_gitlab_user(self):
        ident = _identity()
        user = ensure_gitlab_user(ident)
        block_gitlab_user(ident)
        self.assertEqual(self.fake.users[user.id].state, "blocked")
```

Check the deactivated status value first: `grep -n ACCOUNT_STATUS_CHOICES -A6 backend/apps/auth/models.py`; use a real non-ACTIVE value in `test_inactive_identity_is_blocked`.

- [ ] **Step 2: Run, expect ImportError** (`cannot import name 'PROVIDER'`)

- [ ] **Step 3: Rewrite `backend/apps/core/gitlab_users.py`**

```python
"""
GitLab accounts for PLMS identities.

PLMS is the identity source. Each PLMS user involved in a repository gets a
GitLab account linked to PLMS single sign-on (provider openid_connect,
extern_uid = PLMS identity id, which is the OIDC "sub"). Functions here never
raise: a GitLab outage must not break a PLMS action. `manage.py gitlab_sync`
repairs anything a failed call missed.
"""
import logging
import re
from datetime import date, timedelta
from typing import Optional

from django.utils import timezone

from apps.auth.models import Identity
from apps.core.gitlab_client import GitLabClient, GitLabError, GitLabUser, get_client, is_configured

logger = logging.getLogger(__name__)

PROVIDER = "openid_connect"


def is_identity_active(identity: Identity) -> bool:
    return bool(identity.is_active) and identity.account_status == "ACTIVE"


def _base_username(identity: Identity) -> str:
    base = re.sub(r"[^a-z0-9_.-]", "", identity.email.split("@")[0].lower())
    base = base.strip("._-")[:50]
    return base or "user"


def _unique_username(client, base: str) -> str:
    candidate, n = base, 1
    while client.find_user_by_username(candidate) is not None:
        n += 1
        candidate = f"{base}{n}"
    return candidate


def _record(identity: Identity, status: str, error: str = "") -> None:
    identity.gitlab_sync_status = status
    identity.gitlab_last_error = error[:1000]
    identity.gitlab_last_synced_at = timezone.now()
    identity.save(update_fields=[
        "gitlab_user_id", "gitlab_username", "gitlab_extern_uid",
        "gitlab_sync_status", "gitlab_last_error", "gitlab_last_synced_at", "updated_at",
    ])


def ensure_gitlab_user(identity: Identity, client=None) -> Optional[GitLabUser]:
    """Find or create the identity's GitLab account, link SSO, match blocked state."""
    if not identity.email or not is_configured():
        return None
    try:
        client = client or get_client()
        sub = str(identity.id)
        user = client.find_user_by_id(identity.gitlab_user_id) if identity.gitlab_user_id else None
        if user is None:
            user = client.find_user_by_extern_uid(PROVIDER, sub)
        if user is None:
            user = client.find_user_by_email(identity.email)
        if user is None:
            user = client.create_user(
                identity.email, _unique_username(client, _base_username(identity)),
                identity.name or identity.email.split("@")[0],
                provider=PROVIDER, extern_uid=sub,
            )
        elif identity.gitlab_extern_uid != sub or identity.gitlab_user_id != user.id:
            client.link_identity(user.id, PROVIDER, sub)

        if is_identity_active(identity) and user.state == "blocked":
            client.unblock_user(user.id)
            user.state = "active"
        elif not is_identity_active(identity) and user.state == "active":
            client.block_user(user.id)
            user.state = "blocked"

        identity.gitlab_user_id = user.id
        identity.gitlab_username = user.username
        identity.gitlab_extern_uid = sub
        _record(identity, "synced")
        return user
    except Exception as e:  # never break the PLMS action
        logger.warning("GitLab user sync failed for identity %s: %s", identity.id, e)
        _record(identity, "failed", str(e))
        return None


def block_gitlab_user(identity: Identity) -> None:
    """Block the linked GitLab account and revoke its tokens (best effort)."""
    if not identity.gitlab_user_id or not is_configured():
        return
    try:
        client = get_client()
        client.block_user(identity.gitlab_user_id)
        client.revoke_all_personal_access_tokens(identity.gitlab_user_id)
    except Exception as e:
        logger.warning("Failed to block GitLab user for identity %s: %s", identity.id, e)


def create_gitlab_push_token(identity: Identity) -> Optional[str]:
    """Personal access token for git over HTTPS (shown once, 90 days)."""
    if not identity.gitlab_user_id or not is_configured():
        return None
    try:
        return get_client().create_personal_access_token(
            user_id=identity.gitlab_user_id,
            name=f"plms-push-token-{identity.id}",
            scopes=["read_repository", "write_repository"],
            expires_at=(date.today() + timedelta(days=90)).isoformat(),
        )
    except Exception as e:
        logger.error("Failed to create push token for identity %s: %s", identity.id, e)
        return None


def set_gitlab_web_password(identity: Identity) -> Optional[str]:
    """Set a random GitLab password (shown once) for git clients without SSO."""
    if not identity.gitlab_user_id or not is_configured():
        return None
    try:
        client = get_client()
        password = GitLabClient._generate_random_password(client, length=24)
        client.set_user_password(identity.gitlab_user_id, password)
        return password
    except Exception as e:
        logger.error("Failed to set GitLab password for identity %s: %s", identity.id, e)
        return None
```

- [ ] **Step 4: Repoint callers**

- `backend/apps/auth/api.py`: replace the two imports with `from apps.core.gitlab_users import block_gitlab_user, ensure_gitlab_user`; replace every `sync_identity(x)` and every `sync_gitlab_user_on_identity_change(x)` with `ensure_gitlab_user(x)` only when `x.gitlab_user_id` is set or the identity is being created/activated; replace `block_gitlab_user_on_deletion(i)` with `block_gitlab_user(i)`. Read each call site (`grep -n "sync_identity\|sync_gitlab_user_on_identity_change\|block_gitlab_user_on_deletion" backend/apps/auth/api.py`) and keep the call position.
- `backend/apps/core/api.py`: remove `from apps.auth.gitlab_sync import sync_identity`; at the org-invite activation call (~line 2078) use `ensure_gitlab_user(auth_identity)` imported from `apps.core.gitlab_users`.
- `backend/apps/auth/management/commands/seed_accounts.py`: same replacement.
- Delete `backend/apps/auth/gitlab_sync.py` and the three old test modules listed above. Port any still-relevant assertion from `test_gitlab_account_endpoints.py` to the fake (patch `apps.core.gitlab_users.get_client`), keeping that file.

Run: `grep -rn "gitlab_sync\b\|sync_identity\|sync_gitlab_user_on_identity_change\|block_gitlab_user_on_deletion\|activate_gitlab_user\|GitLabOutbox" backend/apps --include='*.py'`
Expected: only hits in `models.py`, `migrations/`, and the old commands deleted in Task 5.

- [ ] **Step 5: Run tests**

Run: `manage.py test apps.core.tests.test_gitlab_user_sync apps.core.tests.test_gitlab_account_endpoints apps.auth`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add -A backend/apps/core/gitlab_users.py backend/apps/auth backend/apps/core/api.py backend/apps/core/tests
git commit -m "refactor(gitlab): one user-sync module; accounts linked to PLMS sign-in by OIDC sub"
```

---

### Task 4: Repository per project with exact membership

**Files:**
- Rewrite: `backend/apps/core/repo_service.py`
- Modify: `backend/apps/core/signals.py` (classroom faculty change)
- Rewrite: `backend/apps/core/tests/test_repo_access.py` provisioning tests (keep endpoint-permission tests and the `/gitlab/open` tests; replace every `@patch("apps.core.repo_service...")` mock with the fake)
- Test: `backend/apps/core/tests/test_repo_provisioning.py` (new)

**Interfaces:**
- Consumes: `ensure_gitlab_user`, `is_identity_active` (Task 3); fake (Task 2).
- Produces:
  - `namespace_for(client, project) -> int` — creates missing groups, returns the classroom-level group id.
  - `desired_access(project) -> dict[uuid.UUID, int]` — identity id → GitLab level.
  - `provision(project) -> None` — never raises; sets `repo_status` none/pending/ready/failed.
  - `sync_members(project) -> None` — never raises.

- [ ] **Step 1: Write failing tests**

```python
# backend/apps/core/tests/test_repo_provisioning.py
import uuid
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.auth.models import Identity
from apps.core import models
from apps.core.gitlab_client import DEVELOPER, MAINTAINER, REPORTER, GitLabError
from apps.core.repo_service import desired_access, provision, sync_members
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


def _identity(role, org="kings", **kw):
    data = {"email": f"{role}{uuid.uuid4().hex[:6]}@kings.edu.np", "name": role.title(),
            "role": role, "org_id": org, "is_active": True, "account_status": "ACTIVE"}
    data.update(kw)
    return Identity.objects.create(**data)


@override_settings(GITLAB_SYNC_TOKEN="t", GITLAB_GROUP_ID="100")
class RepoProvisioningTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        self.org = models.Organization.objects.create(
            name="Kings College", slug="kings", is_verified=True, firestore_id=str(uuid.uuid4()))
        self.faculty = _identity("faculty")
        self.classroom = models.Classroom.objects.create(
            org=self.org, faculty=self.faculty, name="Project Mentorship", firestore_id=str(uuid.uuid4()))
        self.student = _identity("student")
        self.mentor = _identity("mentor")
        self.org_admin = _identity("organization")
        self.super_admin = _identity("admin", org="")
        self.other_org_admin = _identity("organization", org="other")
        self.project = models.Project.objects.create(
            org=self.org, classroom=self.classroom, owner=self.faculty, title="Library System",
            start_date="2026-01-01", end_date="2026-12-31", firestore_id=str(uuid.uuid4()))
        models.ProjectMember.objects.create(project=self.project, member=self.student, joined_at="2026-01-01")
        models.ProjectMentor.objects.create(project=self.project, mentor=self.mentor)

    def _levels(self):
        self.project.refresh_from_db()
        by_gitlab_id = self.fake.members[self.project.gitlab_project_id]
        return {i.id: by_gitlab_id.get(i.gitlab_user_id)
                for i in Identity.objects.exclude(gitlab_user_id=None)}

    def test_repo_created_in_group_per_classroom(self):
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        full = self.fake.projects[self.project.gitlab_project_id]["full_path"]
        cls = f"project-mentorship-{self.classroom.id.hex[:6]}"
        self.assertEqual(full, f"plms/kings/{cls}/library-system-{self.project.id.hex[:6]}")
        self.assertTrue(self.project.repo_url.endswith(full))

    def test_role_mapping(self):
        provision(self.project)
        levels = self._levels()
        self.assertEqual(levels[self.faculty.id], MAINTAINER)
        self.assertEqual(levels[self.student.id], DEVELOPER)
        self.assertEqual(levels[self.mentor.id], REPORTER)
        self.assertEqual(levels[self.org_admin.id], REPORTER)
        self.assertEqual(levels[self.super_admin.id], REPORTER)
        self.assertNotIn(self.other_org_admin.id, levels)

    def test_frozen_and_read_and_none(self):
        provision(self.project)
        pm = models.ProjectMember.objects.get(project=self.project, member=self.student)
        pm.repo_access = models.RepoAccessLevel.READ
        pm.save()
        sync_members(self.project)
        self.assertEqual(self._levels()[self.student.id], REPORTER)
        pm.repo_access = models.RepoAccessLevel.NONE
        pm.save()
        sync_members(self.project)
        self.assertIsNone(self._levels()[self.student.id])
        pm.repo_access = models.RepoAccessLevel.WRITE
        pm.save()
        self.project.repo_frozen = True
        self.project.save()
        sync_members(self.project)
        self.assertEqual(self._levels()[self.student.id], REPORTER)

    def test_removed_member_loses_access_but_bot_stays(self):
        provision(self.project)
        models.ProjectMentor.objects.filter(project=self.project).delete()
        sync_members(self.project)
        self.assertIsNone(self._levels()[self.mentor.id])
        self.assertEqual(self.fake.members[self.project.gitlab_project_id][FakeGitLabClient.BOT_ID], 50)

    def test_highest_role_wins(self):
        models.ProjectMember.objects.create(project=self.project, member=self.mentor, joined_at="2026-01-01")
        self.assertEqual(desired_access(self.project)[self.mentor.id], DEVELOPER)

    def test_inactive_identity_has_no_access(self):
        self.student.is_active = False
        self.student.save()
        self.assertNotIn(self.student.id, desired_access(self.project))

    def test_project_without_classroom(self):
        self.project.classroom = None
        self.project.save()
        provision(self.project)
        full = self.fake.projects[self.project.gitlab_project_id]["full_path"]
        self.assertTrue(full.startswith("plms/kings/no-classroom/"))

    def test_failure_marks_failed_and_does_not_raise(self):
        self.fake.fail_with(GitLabError("down", status_code=502))
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.FAILED)

    def test_classroom_faculty_change_resyncs(self):
        provision(self.project)
        new_faculty = _identity("faculty")
        self.classroom.faculty = new_faculty
        self.classroom.save()
        levels = self._levels()
        self.assertEqual(levels[new_faculty.id], MAINTAINER)

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_not_configured_is_noop(self):
        provision(self.project)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.NONE)
```

Note: `test_classroom_faculty_change_resyncs` keeps the old faculty as owner (Maintainer via ownership) — the assertion only checks the new one.

- [ ] **Step 2: Run, expect ImportError** (`cannot import name 'desired_access'`)

- [ ] **Step 3: Rewrite `backend/apps/core/repo_service.py`**

```python
"""
One private GitLab repository per PLMS project, with members matching PLMS roles.

Layout: plms/<org slug>/<classroom slug>-<id6>/<project slug>-<id6>
Levels: classroom faculty / faculty owner 40, students 30 (read or frozen 20,
none = removed), mentors 20, org admins of the org 20, super admins 20.
Nothing here raises: GitLab problems leave repo_status="failed" or are logged,
and `manage.py gitlab_sync` repairs them later.
"""
import logging
import uuid

from django.conf import settings
from django.utils.text import slugify

from apps.auth.models import Identity
from apps.core import models as core_models
from apps.core.gitlab_client import DEVELOPER, MAINTAINER, REPORTER, get_client, is_configured
from apps.core.gitlab_users import ensure_gitlab_user, is_identity_active

logger = logging.getLogger(__name__)

NO_CLASSROOM = "no-classroom"


def _slug(text: str, ident: uuid.UUID, limit: int = 40) -> str:
    base = slugify(text)[:limit].strip("-")
    return f"{base}-{ident.hex[:6]}" if base else f"p-{ident.hex[:6]}"


def _group(client, parent: dict, name: str, path: str) -> dict:
    full_path = f"{parent['full_path']}/{path}"
    return client.get_group(full_path) or client.create_group(name, path, parent["id"])


def namespace_for(client, project: core_models.Project) -> int:
    root = client.get_group("plms")
    if root is None:
        raise RuntimeError("GitLab group 'plms' missing - run deploy/gitlab-bootstrap.rb")
    org = _group(client, root, project.org.name, project.org.slug)
    if project.classroom_id:
        c = project.classroom
        leaf = _group(client, org, c.name, _slug(c.name, c.id, 50))
    else:
        leaf = _group(client, org, "No classroom", NO_CLASSROOM)
    return leaf["id"]


def desired_access(project: core_models.Project) -> dict:
    """PLMS identity id -> GitLab access level for this project's repository."""
    levels: dict = {}

    def grant(identity, level):
        if identity is not None and is_identity_active(identity):
            levels[identity.id] = max(levels.get(identity.id, 0), level)

    if project.classroom_id and project.classroom.faculty_id:
        grant(project.classroom.faculty, MAINTAINER)
    if project.owner and project.owner.role == "faculty":
        grant(project.owner, MAINTAINER)
    for rel in project.mentor_assignments.select_related("mentor"):
        grant(rel.mentor, REPORTER)
    for pm in project.memberships.select_related("member"):
        if pm.repo_access == core_models.RepoAccessLevel.NONE:
            continue
        frozen_or_read = project.repo_frozen or pm.repo_access == core_models.RepoAccessLevel.READ
        grant(pm.member, REPORTER if frozen_or_read else DEVELOPER)
    for admin in Identity.objects.filter(role="organization", org_id=project.org.slug):
        grant(admin, REPORTER)
    for admin in Identity.objects.filter(role="admin"):
        grant(admin, REPORTER)
    return levels


def provision(project: core_models.Project) -> None:
    """Create the project's repository if it has none, then sync members."""
    if not is_configured():
        return
    if project.gitlab_project_id:
        sync_members(project)
        return
    project.repo_status = core_models.RepoStatus.PENDING
    project.save(update_fields=["repo_status", "updated_at"])
    try:
        client = get_client()
        repo = client.create_repo(
            name=project.title, path=_slug(project.title, project.id),
            description=project.description or "", visibility="private",
            namespace_id=namespace_for(client, project),
        )
        project.gitlab_project_id = repo.id
        project.repo_url = repo.web_url
        project.repo_status = core_models.RepoStatus.READY
        project.save(update_fields=["gitlab_project_id", "repo_url", "repo_status", "updated_at"])
    except Exception:
        logger.exception("Failed to provision repository for project %s", project.id)
        project.repo_status = core_models.RepoStatus.FAILED
        project.save(update_fields=["repo_status", "updated_at"])
        return
    sync_members(project)


def sync_members(project: core_models.Project) -> None:
    """Make the repository's direct members exactly match desired_access()."""
    if not project.gitlab_project_id or not is_configured():
        return
    try:
        client = get_client()
        want: dict[int, int] = {}
        levels = desired_access(project)
        for identity in Identity.objects.filter(id__in=levels):
            user = ensure_gitlab_user(identity, client)
            if user is not None:
                want[user.id] = levels[identity.id]
        current = client.list_members(project.gitlab_project_id)
        for user_id, level in want.items():
            if current.get(user_id) != level:
                client.set_member(project.gitlab_project_id, user_id, level)
        plms_users = set(
            Identity.objects.exclude(gitlab_user_id=None).values_list("gitlab_user_id", flat=True)
        )
        for user_id in current:
            if user_id not in want and user_id in plms_users:
                client.remove_member(project.gitlab_project_id, user_id)
    except Exception:
        logger.exception("Failed to sync repository members for project %s", project.id)
```

Members not linked to any PLMS identity (the bot, root) are never removed.

- [ ] **Step 4: Classroom faculty signal** — append to `backend/apps/core/signals.py` (add `Classroom` to the models import):

```python
@receiver(pre_save, sender=Classroom)
def classroom_pre_save(sender, instance, **kwargs):
    old = Classroom.objects.filter(pk=instance.pk).values_list("faculty_id", flat=True).first() if instance.pk else None
    instance._faculty_changed = instance.pk is not None and old != instance.faculty_id


@receiver(post_save, sender=Classroom)
def classroom_post_save(sender, instance, **kwargs):
    if getattr(instance, "_faculty_changed", False):
        for project in instance.projects.exclude(gitlab_project_id=None):
            _sync_gitlab_members(project)
```

Check the reverse name: `grep -n "classroom = models.ForeignKey" -A4 backend/apps/core/models.py`; use its `related_name` (fall back to `project_set`).

- [ ] **Step 5: Migrate `test_repo_access.py`**

Delete the provisioning/membership tests now covered by `test_repo_provisioning.py` (`test_faculty_created_project_triggers_create_repo`, `test_student_member_gets_write_mentor_gets_read_faculty_gets_maintainer`, `test_frozen_repo_downgrades_students_to_read`, `test_user_without_gitlab_user_id_gets_gitlab_account_created`, `test_management_command_provision_repos`). Keep the permission tests (403s, set access, freeze, retry, commits, `/gitlab/open`) and in their class `setUp` patch both `apps.core.repo_service.get_client` and `apps.core.gitlab_users.get_client` to a `FakeGitLabClient` instead of disconnecting signals. `test_retry_only_works_when_failed`: set `repo_status=FAILED` and assert retry returns 200 with status `ready` on the fake.

- [ ] **Step 6: Run tests**

Run: `manage.py test apps.core.tests.test_repo_provisioning apps.core.tests.test_repo_access apps.core.tests.test_rbac_scoping`
Expected: all pass, no network.

- [ ] **Step 7: Commit**

```bash
git add backend/apps/core/repo_service.py backend/apps/core/signals.py backend/apps/core/tests
git commit -m "feat(gitlab): repository per project in a group per classroom with exact role-based members"
```

---

### Task 5: `gitlab_sync` reconcile command; delete the outbox

**Files:**
- Create: `backend/apps/core/management/commands/gitlab_sync.py`
- Delete: `backend/apps/core/management/commands/{provision_repos,gitlab_backfill,gitlab_reconcile,sync_gitlab_users,process_gitlab_outbox}.py`, `backend/apps/core/tests/test_gitlab_commands.py`
- Modify: `backend/apps/core/models.py` (remove `GitLabOutboxEvent`, `GitLabOutbox`), new migration
- Test: `backend/apps/core/tests/test_gitlab_sync_command.py`

**Interfaces:**
- Consumes: `provision`, `sync_members`, `ensure_gitlab_user`, `block_gitlab_user`, `is_identity_active`.
- Produces: `python manage.py gitlab_sync` — exits 0, prints one summary line `gitlab_sync: repos created=N failed=N synced=N, users blocked=N`.

- [ ] **Step 1: Failing test**

```python
# backend/apps/core/tests/test_gitlab_sync_command.py
import io
import uuid
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.auth.models import Identity
from apps.core import models
from apps.core.tests.fake_gitlab_client import FakeGitLabClient


@override_settings(GITLAB_SYNC_TOKEN="t")
class GitLabSyncCommandTest(TestCase):
    def setUp(self):
        self.fake = FakeGitLabClient()
        for target in ("apps.core.repo_service.get_client", "apps.core.gitlab_users.get_client"):
            p = patch(target, return_value=self.fake)
            p.start()
            self.addCleanup(p.stop)
        org = models.Organization.objects.create(name="K", slug="kings", is_verified=True, firestore_id="o")
        self.faculty = Identity.objects.create(email="f@kings.edu.np", name="F", role="faculty", org_id="kings")
        self.project = models.Project.objects.create(
            org=org, owner=self.faculty, title="Old", start_date="2026-01-01",
            end_date="2026-12-31", firestore_id=str(uuid.uuid4()),
            repo_status=models.RepoStatus.FAILED)

    def test_provisions_failed_repos_and_blocks_inactive_users(self):
        gone = Identity.objects.create(email="g@kings.edu.np", name="G", role="student",
                                       org_id="kings", is_active=False)
        user = self.fake.create_user(gone.email, "g", "G")
        gone.gitlab_user_id = user.id
        gone.save()
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.project.refresh_from_db()
        self.assertEqual(self.project.repo_status, models.RepoStatus.READY)
        self.assertEqual(self.fake.users[user.id].state, "blocked")
        self.assertIn("repos created=1", out.getvalue())

    @override_settings(GITLAB_SYNC_TOKEN="")
    def test_not_configured(self):
        out = io.StringIO()
        call_command("gitlab_sync", stdout=out)
        self.assertIn("not configured", out.getvalue())
```

- [ ] **Step 2: Run, expect `Unknown command: 'gitlab_sync'`**

- [ ] **Step 3: Implement the command**

```python
"""Reconcile GitLab with PLMS: create missing repositories, fix members, block leavers.

Safe to run any time (idempotent). Production: run from cron every 15 minutes:
  */15 * * * * cd /srv/plms && docker compose exec -T backend python manage.py gitlab_sync
"""
from django.core.management.base import BaseCommand

from apps.auth.models import Identity
from apps.core import models
from apps.core.gitlab_client import is_configured
from apps.core.gitlab_users import ensure_gitlab_user, is_identity_active
from apps.core.repo_service import provision, sync_members


class Command(BaseCommand):
    help = "Create missing GitLab repositories, sync members, block inactive users."

    def handle(self, *args, **options):
        if not is_configured():
            self.stdout.write("gitlab_sync: GitLab not configured (GITLAB_SYNC_TOKEN empty); nothing to do")
            return
        created = failed = synced = blocked = 0
        projects = models.Project.objects.select_related("org", "classroom", "owner")
        for project in projects:
            if project.gitlab_project_id:
                sync_members(project)
                synced += 1
                continue
            provision(project)
            if project.repo_status == models.RepoStatus.READY:
                created += 1
            else:
                failed += 1
        for identity in Identity.objects.exclude(gitlab_user_id=None):
            if not is_identity_active(identity):
                ensure_gitlab_user(identity)  # blocks the account
                blocked += 1
        self.stdout.write(
            f"gitlab_sync: repos created={created} failed={failed} synced={synced}, users blocked={blocked}"
        )
```

- [ ] **Step 4: Delete outbox + old commands**

Delete the five command files and `test_gitlab_commands.py`. Remove `GitLabOutboxEvent` and `GitLabOutbox` from `backend/apps/core/models.py` (and any admin registration: `grep -rn GitLabOutbox backend/apps`).
Run: `cd backend && DJANGO_DEBUG=True <venv>/bin/python manage.py makemigrations core -n drop_gitlab_outbox`
Expected: a migration with `DeleteModel(name='GitLabOutbox')`.

- [ ] **Step 5: Run the full backend suite (now including every GitLab test)**

Run: all test modules (no exclusions needed any more).
Expected: 0 failures, 0 errors.

- [ ] **Step 6: Commit**

```bash
git add -A backend/apps/core
git commit -m "feat(gitlab): gitlab_sync reconcile command; remove unused outbox and old commands"
```

---

### Task 6: End-to-end on the local GitLab, docs

**Files:**
- Modify: `docs/RUNNING_AND_DEPLOYMENT.md` (Part F: bootstrap, `.env` lines, cron, access table, token renewal)
- Modify: `backend/entrypoint.sh` only if needed (no automatic sync on start)

- [ ] **Step 1: Restart and reconcile the seeded data**

Run: `docker compose up -d --build backend-dev && docker compose exec backend-dev python manage.py gitlab_sync`
Expected: `repos created=9 failed=0 ...` for the 9 seeded projects.

- [ ] **Step 2: Verify layout and access through the API (as plms-bot)**

Run inside `backend-dev`: list `GET /groups/plms/descendant_groups` and `GET /projects?membership=false&search=` to confirm `plms/kings/<classroom>-xxxxxx/<project>-xxxxxx`; for one project print `/projects/:id/members` and compare with the PLMS roles of its people (faculty 40, students 30, mentors 20, org admin 20, super admin 20).

- [ ] **Step 3: Verify as real users through SSO in the browser**

Sign in to `http://localhost:8929` through PLMS as one seeded student: the dashboard lists only that student's project repo and push is allowed. Sign in as a mentor: repo visible, read-only. Sign in as another classroom's student: repo not visible (404).

- [ ] **Step 4: Verify changes propagate**

In PLMS (UI or API) remove a student from a project and set another to `read`; refresh GitLab members: removed user gone, other at Reporter. Freeze the repo: all students Reporter.

- [ ] **Step 5: Document** — in Part F add: bootstrap commands (Task 1), the `.env` lines `GITLAB_URL=http://gitlab`, `GITLAB_SYNC_TOKEN`, `GITLAB_GROUP_ID`, the cron line from the command docstring, the access table from Global Constraints, the yearly token renewal (rerun bootstrap, update `.env`, `docker compose up -d backend`), and that existing projects get repositories on the first `gitlab_sync`.

- [ ] **Step 6: Commit**

```bash
git add docs/RUNNING_AND_DEPLOYMENT.md
git commit -m "docs: GitLab repository provisioning setup, sync and access rules"
```
