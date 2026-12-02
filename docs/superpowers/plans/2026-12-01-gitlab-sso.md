# GitLab Service + PLMS Single Sign-On Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run self-hosted GitLab CE in the PLMS docker compose (locally and on the server at `git.kingscollege.edu.np`) and let users sign in to GitLab with their PLMS account ("Sign in with PLMS", OIDC).

**Architecture:** GitLab runs as an optional `gitlab` compose profile next to the existing `dev`/`prod` profiles, behind the server's own nginx (Cloudflare in front). PLMS is the OpenID Connect provider (existing `apps/oidc`); GitLab's omniauth `openid_connect` provider sends browsers to PLMS `/oidc/authorize` on the public origin and calls `/oidc/token`, `/oidc/userinfo`, `/oidc/jwks` server-to-server at `http://backend:8000` on the compose network. Repository provisioning and role sync are **out of scope** — they are Plan 2 (`2026-12-0x-gitlab-repo-provisioning.md`).

**Tech Stack:** Docker Compose profiles, `gitlab/gitlab-ce` Omnibus image, Django 5 + django-ninja, PyJWT RS256, React 19 + Vite, host nginx, Cloudflare (proxied DNS, Full (strict) TLS).

## Global Constraints

- GitLab image: `gitlab/gitlab-ce:19.5.9-ce.0` (override with `GITLAB_IMAGE`); never `latest`.
- Public hostnames: PLMS `https://module.kingscollege.edu.np`, GitLab `https://git.kingscollege.edu.np`. Local: PLMS `http://localhost:5173`, GitLab `http://localhost:8929`.
- GitLab is only for PLMS. Users sign in **only** through PLMS SSO; root keeps password login as break-glass (`/users/sign_in?auto_sign_in=false`).
- All config comes from the single root `.env`; no secret is printed to logs or committed.
- Container/volume naming follows the compose file: container `plms-gitlab`, volumes `gitlab_config`, `gitlab_logs`, `gitlab_data` (→ `plms_gitlab_*`).
- Host ports bind to `127.0.0.1` except Git-over-SSH (`GITLAB_SSH_PORT`, default `2222`), which must be public.
- OIDC client id `gitlab`, redirect URI `${GITLAB_EXTERNAL_URL}/users/auth/openid_connect/callback`.
- Run backend tests with: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test <labels>` (in-memory SQLite). Never run `apps.core.tests.test_gitlab_commands` unfiltered — `test_backfill_handles_gitlab_error_gracefully` loops forever (Plan 2 fixes it).

---

## File Structure

| File | Responsibility | Change |
|---|---|---|
| `backend/config/settings.py` | Template dirs; `GITLAB_PUBLIC_URL` fallback | Modify |
| `backend/apps/oidc/views.py` | Render templates with `request`; token endpoint client auth (Basic + POST); logout redirect allow-list | Modify |
| `backend/apps/oidc/tests/oidc_phase1_base.py` | Drop hard-coded Windows template path | Modify |
| `backend/apps/oidc/tests/test_oidc_sso_flow.py` | New tests: Basic client auth, logout allow-list, auto-consent CSRF token | Create |
| `backend/apps/oidc/management/commands/create_oidc_client.py` | Idempotent, trusted client; never print a provided secret | Modify |
| `backend/apps/oidc/tests/test_create_oidc_client.py` | Command tests | Create |
| `backend/apps/auth/api.py` | Admin direct-create marks email verified (SSO eligibility) | Modify |
| `backend/apps/auth/tests/test_invite_flow.py` | Test for the above | Modify |
| `backend/entrypoint.sh` | Ensure OIDC client on startup when configured | Modify |
| `docker-compose.yml` | `gitlab` service (profile `gitlab`) + frontend build arg | Modify |
| `.env.example` | GitLab / OIDC variables | Modify |
| `frontend/vite.config.ts` | Proxy `/oidc` to backend in dev | Modify |
| `frontend/src/pages/Login.tsx` | Continue to `return_to` (`/oidc/...`) after login | Modify |
| `frontend/src/pages/Settings.tsx`, `frontend/src/components/projects/ProjectWorkspace.tsx` | "Open GitLab" links go straight to GitLab | Modify |
| `frontend/Dockerfile` | `VITE_GITLAB_PUBLIC_URL` build arg | Modify |
| `deploy/nginx-plms.conf.example` | Proxy `/oidc/` to backend | Modify |
| `deploy/nginx-gitlab.conf.example` | Host nginx site for `git.kingscollege.edu.np` | Create |
| `docs/RUNNING_AND_DEPLOYMENT.md` | Part F: GitLab (local + server) | Modify |

---

### Task 1: OIDC pages render (templates found, CSRF token present)

Today every OIDC HTML page fails with `TemplateDoesNotExist` (7 failing tests): `backend/templates` is not on `TEMPLATES["DIRS"]`, and the phase-1 tests point at a Windows path. Templates are also rendered without `request`, so `{% csrf_token %}` renders empty and the auto-consent POST would be rejected.

**Files:**
- Modify: `backend/config/settings.py` (TEMPLATES `DIRS`)
- Modify: `backend/apps/oidc/tests/oidc_phase1_base.py:38-52` (remove `TEMPLATES` override)
- Modify: `backend/apps/oidc/views.py` (`_render_consent_page`, `_render_mfa_challenge_page`, `LogoutView.post`)
- Create: `backend/apps/oidc/tests/test_oidc_sso_flow.py`

**Interfaces:**
- Produces: OIDC HTML pages render with a valid CSRF token; `test_oidc_sso_flow.py` with helper `_login_client()` reused by Tasks 2–3.

- [ ] **Step 1: Write the failing test**

Create `backend/apps/oidc/tests/test_oidc_sso_flow.py`:

```python
"""End-to-end-ish OIDC tests for the GitLab SSO flow."""
import base64
import hashlib
import re

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.auth.models import Identity, Session
from apps.oidc.models import OIDCClient
from apps.oidc.views import _issue_idp_session, _idp_cookie_name

REDIRECT = "http://localhost:8929/users/auth/openid_connect/callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


@override_settings(OIDC_ISSUER_URL="http://testserver", OIDC_TRUSTED_CLIENTS=["gitlab"], DEBUG=True)
class OidcSsoFlowTest(TestCase):
    def setUp(self):
        self.oidc_client = OIDCClient.objects.create(
            name="GitLab", client_id="gitlab", client_secret="s3cret",
            redirect_uris=[REDIRECT], post_logout_redirect_uris=["http://localhost:8929"],
            grant_types=["authorization_code", "refresh_token"], response_types=["code"],
            is_active=True, is_trusted=True,
        )
        self.user = Identity.objects.create(
            email="sso@example.com", name="SSO User", role="student",
            is_active=True, email_verified=True, account_status="ACTIVE",
        )

    def _login_client(self) -> Client:
        """A browser that is logged in to PLMS (has the IdP session cookie)."""
        c = Client(enforce_csrf_checks=True)
        pmls = Session.objects.create(identity=self.user, expires_at=timezone.now() + timezone.timedelta(days=1))
        raw = _issue_idp_session(self.user, pmls, None)
        c.cookies[_idp_cookie_name()] = raw
        return c

    def _authorize_params(self):
        return {
            "client_id": "gitlab", "redirect_uri": REDIRECT, "response_type": "code",
            "scope": "openid profile email", "state": "st", "nonce": "nn",
            "code_challenge": CHALLENGE, "code_challenge_method": "S256",
        }

    def _get_code(self, c: Client) -> str:
        page = c.get("/oidc/authorize", self._authorize_params())
        self.assertEqual(page.status_code, 200)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode())
        self.assertIsNotNone(token, "auto-consent form must carry a CSRF token")
        resp = c.post("/oidc/authorize", {"action": "allow", "csrfmiddlewaretoken": token.group(1)})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith(REDIRECT))
        return re.search(r"code=([^&]+)", resp["Location"]).group(1)

    def test_trusted_client_auto_consent_issues_code(self):
        self._get_code(self._login_client())
```

- [ ] **Step 2: Run it — expect failure**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.oidc.tests.test_oidc_sso_flow -v 2`
Expected: ERROR `TemplateDoesNotExist: oidc/auto_consent.html`.

- [ ] **Step 3: Add the template directory**

In `backend/config/settings.py`, inside `TEMPLATES[0]` replace `"DIRS": [],` with:

```python
        "DIRS": [BASE_DIR / "templates"],
```

In `backend/apps/oidc/tests/oidc_phase1_base.py`, delete the whole `TEMPLATES=[ ... ],` entry from `OIDC_TEST_SETTINGS` (lines with `"DIRS": ["C:/Users/Dell/..."]`), so the real settings are used.

- [ ] **Step 4: Run — expect the CSRF assertion to fail**

Run the same command. Expected: FAIL `auto-consent form must carry a CSRF token` (template found, but rendered without `request`).

- [ ] **Step 5: Render templates with the request**

In `backend/apps/oidc/views.py`, add `request=request` to each `render_to_string(...)` call:

```python
            html = render_to_string(
                "oidc/auto_consent.html",
                {"action_url": request.path, "client": client, "scope": scope},
                request=request,
            )
```

```python
        html = render_to_string(
            "oidc/consent.html",
            {"client": client, "scope": scope, "action_url": request.path},
            request=request,
        )
```

```python
        html = render_to_string(
            "oidc/mfa_challenge.html",
            {
                "client": client,
                "scope": scope,
                "action_url": request.path,
                "error": error,
            },
            request=request,
        )
```

and in `LogoutView.post`: `html = render_to_string("oidc/logout.html", request=request)`.

- [ ] **Step 6: Run the new test and the whole OIDC suite**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.oidc`
Expected: PASS — including the 7 tests that previously errored with `TemplateDoesNotExist`.

- [ ] **Step 7: Commit**

```bash
git add backend/config/settings.py backend/apps/oidc/views.py backend/apps/oidc/tests/oidc_phase1_base.py backend/apps/oidc/tests/test_oidc_sso_flow.py
git commit -m "fix(oidc): find backend/templates and render pages with request (CSRF token)"
```

---

### Task 2: Token endpoint accepts HTTP Basic client authentication

GitLab's `openid_connect` provider defaults to `client_secret_basic` (credentials in the `Authorization: Basic` header). Discovery already advertises `client_secret_basic`, but `TokenView` only reads `client_id`/`client_secret` from the POST body.

**Files:**
- Modify: `backend/apps/oidc/views.py` (`TokenView`)
- Test: `backend/apps/oidc/tests/test_oidc_sso_flow.py`

**Interfaces:**
- Consumes: `OidcSsoFlowTest._login_client`, `_get_code` (Task 1).
- Produces: `TokenView._client_credentials(request) -> tuple[str | None, str | None]`.

- [ ] **Step 1: Write the failing tests** (append to `OidcSsoFlowTest`)

```python
    def _token(self, code: str, basic: bool):
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": VERIFIER}
        headers = {}
        if basic:
            headers["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"gitlab:s3cret").decode()
        else:
            data.update(client_id="gitlab", client_secret="s3cret")
        return Client().post("/oidc/token", data, **headers)

    def test_token_with_basic_auth(self):
        resp = self._token(self._get_code(self._login_client()), basic=True)
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIn("id_token", body)
        info = Client().get("/oidc/userinfo", HTTP_AUTHORIZATION=f"Bearer {body['access_token']}")
        self.assertEqual(info.json()["email"], "sso@example.com")

    def test_token_with_post_body_still_works(self):
        resp = self._token(self._get_code(self._login_client()), basic=False)
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_token_rejects_wrong_basic_secret(self):
        code = self._get_code(self._login_client())
        resp = Client().post(
            "/oidc/token",
            {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "code_verifier": VERIFIER},
            HTTP_AUTHORIZATION="Basic " + base64.b64encode(b"gitlab:wrong").decode(),
        )
        self.assertEqual(resp.status_code, 401)
```

- [ ] **Step 2: Run — expect failure**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.oidc.tests.test_oidc_sso_flow`
Expected: `test_token_with_basic_auth` FAIL (400 `Missing required parameters`).

- [ ] **Step 3: Implement**

In `backend/apps/oidc/views.py` add imports at the top: `import base64`, `import binascii`, and `from urllib.parse import unquote` (extend the existing `urllib.parse` import). Add to `TokenView`:

```python
    @staticmethod
    def _client_credentials(request):
        """client_secret_basic (Authorization header) or client_secret_post (body)."""
        auth = request.META.get("HTTP_AUTHORIZATION", "")
        if auth.startswith("Basic "):
            try:
                decoded = base64.b64decode(auth[6:].strip()).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError):
                return None, None
            client_id, sep, secret = decoded.partition(":")
            if not sep:
                return None, None
            # RFC 6749 §2.3.1: both parts are form-urlencoded before encoding
            return unquote(client_id), unquote(secret)
        return request.POST.get("client_id"), request.POST.get("client_secret")
```

In both `_handle_authorization_code` and `_handle_refresh_token`, replace

```python
        client_id = request.POST.get("client_id")
        client_secret = request.POST.get("client_secret")
```

with

```python
        client_id, client_secret = self._client_credentials(request)
```

- [ ] **Step 4: Run tests — expect pass**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.oidc`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/apps/oidc/views.py backend/apps/oidc/tests/test_oidc_sso_flow.py
git commit -m "feat(oidc): accept client_secret_basic at the token endpoint"
```

---

### Task 3: Logout only redirects to registered post-logout URIs

`LogoutView` redirects to any `post_logout_redirect_uri` (open redirect).

**Files:**
- Modify: `backend/apps/oidc/views.py` (`LogoutView.post`)
- Test: `backend/apps/oidc/tests/test_oidc_sso_flow.py`

- [ ] **Step 1: Write the failing tests** (append to `OidcSsoFlowTest`)

```python
    def test_logout_redirects_to_registered_uri(self):
        resp = Client().post("/oidc/logout", {"post_logout_redirect_uri": "http://localhost:8929"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp["Location"].startswith("http://localhost:8929"))

    def test_logout_ignores_unregistered_uri(self):
        resp = Client().post("/oidc/logout", {"post_logout_redirect_uri": "https://evil.example"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("evil.example", resp.content.decode())
```

- [ ] **Step 2: Run — expect `test_logout_ignores_unregistered_uri` to fail (302)**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.oidc.tests.test_oidc_sso_flow`

- [ ] **Step 3: Implement**

In `LogoutView.post`, directly after reading `post_logout_redirect_uri`, add:

```python
        if post_logout_redirect_uri:
            allowed = {
                uri
                for uris in OIDCClient.objects.filter(is_active=True).values_list("post_logout_redirect_uris", flat=True)
                for uri in (uris or [])
            }
            if post_logout_redirect_uri not in allowed:
                post_logout_redirect_uri = None
```

- [ ] **Step 4: Run — expect pass**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.oidc`

- [ ] **Step 5: Commit**

```bash
git add backend/apps/oidc/views.py backend/apps/oidc/tests/test_oidc_sso_flow.py
git commit -m "fix(oidc): only redirect after logout to registered URIs"
```

---

### Task 4: Accounts are SSO-eligible; OIDC client is bootstrapped on startup

The OIDC provider only issues tokens to `email_verified` users. Admin-created accounts (invite **with** a password) are created with `email_verified=False`, so they could never use GitLab. The OIDC client must also exist with the right redirect URI on every deployment, without printing its secret.

**Files:**
- Modify: `backend/apps/auth/api.py` (`_invite_identity`, direct-create branch)
- Modify: `backend/apps/auth/tests/test_invite_flow.py`
- Modify: `backend/apps/oidc/management/commands/create_oidc_client.py`
- Create: `backend/apps/oidc/tests/test_create_oidc_client.py`
- Modify: `backend/entrypoint.sh`

**Interfaces:**
- Produces: `python manage.py create_oidc_client --client-secret S --redirect-uri U --post-logout-redirect-uri P` — idempotent, sets `is_trusted=True`, prints the secret only when it generated one.
- Produces: env vars consumed by the entrypoint: `OIDC_CLIENT_SECRET`, `GITLAB_EXTERNAL_URL`.

- [ ] **Step 1: Write the failing tests**

Append to `InviteEmailFlowTest` in `backend/apps/auth/tests/test_invite_flow.py`:

```python
    def test_direct_create_marks_email_verified(self):
        res = self.client.post(
            "/api/auth/invite",
            data={"email": "direct@example.com", "name": "Direct", "role": "student", "password": "LongEnough123!"},
            content_type="application/json",
            **self.admin_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(Identity.objects.get(email="direct@example.com").email_verified)
```

Create `backend/apps/oidc/tests/test_create_oidc_client.py`:

```python
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.oidc.models import OIDCClient

CB = "https://git.kingscollege.edu.np/users/auth/openid_connect/callback"


class CreateOidcClientTest(TestCase):
    def _run(self, *args):
        out = StringIO()
        call_command("create_oidc_client", *args, stdout=out)
        return out.getvalue()

    def test_provided_secret_is_not_printed_and_client_is_trusted(self):
        out = self._run("--client-secret", "do-not-log-me", "--redirect-uri", CB,
                        "--post-logout-redirect-uri", "https://git.kingscollege.edu.np")
        self.assertNotIn("do-not-log-me", out)
        client = OIDCClient.objects.get(client_id="gitlab")
        self.assertTrue(client.is_trusted)
        self.assertEqual(client.redirect_uris, [CB])
        self.assertEqual(client.client_secret, "do-not-log-me")

    def test_rerun_updates_instead_of_duplicating(self):
        self._run("--client-secret", "a", "--redirect-uri", CB)
        self._run("--client-secret", "b", "--redirect-uri", CB)
        self.assertEqual(OIDCClient.objects.filter(client_id="gitlab").count(), 1)
        self.assertEqual(OIDCClient.objects.get(client_id="gitlab").client_secret, "b")

    def test_generated_secret_is_printed_once(self):
        out = self._run("--redirect-uri", CB)
        secret = OIDCClient.objects.get(client_id="gitlab").client_secret
        self.assertIn(secret, out)
```

- [ ] **Step 2: Run — expect failures**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.auth.tests.test_invite_flow apps.oidc.tests.test_create_oidc_client`
Expected: `test_direct_create_marks_email_verified` FAIL; `test_provided_secret_is_not_printed_and_client_is_trusted` FAIL.

- [ ] **Step 3: Implement**

In `backend/apps/auth/api.py` `_invite_identity`, direct-create branch, add `email_verified=True,` to `Identity.objects.create(...)`:

```python
            created = Identity.objects.create(
                email=payload.email.lower(),
                name=payload.name or "",
                role=payload.role,
                org_id=org_id,
                is_active=True,
                email_verified=True,  # admin-created accounts are trusted (needed for GitLab SSO)
            )
```

Replace the body of `handle` in `backend/apps/oidc/management/commands/create_oidc_client.py` from `client, created = ...` to the end with:

```python
        generated = not options["client_secret"]
        client, created = OIDCClient.objects.update_or_create(
            client_id=client_id,
            defaults={
                "name": name,
                "client_secret": client_secret,
                "redirect_uris": redirect_uris,
                "post_logout_redirect_uris": post_logout_redirect_uris,
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "scope": "openid profile email",
                "is_active": True,
                "is_trusted": True,
            },
        )
        verb = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{verb} OIDC client: {client.name} ({client.client_id})"))
        self.stdout.write(f"Redirect URIs: {', '.join(redirect_uris)}")
        if generated:
            self.stdout.write(f"Generated client secret (store it as OIDC_CLIENT_SECRET): {client_secret}")
```

(Delete the old `GITLAB_OMNIBUS_CONFIG` printout — it echoed the secret. GitLab config now lives in `docker-compose.yml`.)

In `backend/entrypoint.sh`, after the seeding block and before starting the server, add:

```bash
# Register GitLab as an OIDC client of PLMS (idempotent) when GitLab is configured.
if [ -n "${OIDC_CLIENT_SECRET:-}" ] && [ -n "${GITLAB_EXTERNAL_URL:-}" ]; then
    echo "==> Ensuring OIDC client 'gitlab'..."
    python manage.py create_oidc_client \
        --client-secret "${OIDC_CLIENT_SECRET}" \
        --redirect-uri "${GITLAB_EXTERNAL_URL%/}/users/auth/openid_connect/callback" \
        --post-logout-redirect-uri "${GITLAB_EXTERNAL_URL%/}"
fi
```

- [ ] **Step 4: Run — expect pass**

Run: `cd backend && DJANGO_DEBUG=True REDIS_URL= python manage.py test apps.auth.tests.test_invite_flow apps.oidc`

- [ ] **Step 5: Commit**

```bash
git add backend/apps/auth/api.py backend/apps/auth/tests/test_invite_flow.py backend/apps/oidc/management/commands/create_oidc_client.py backend/apps/oidc/tests/test_create_oidc_client.py backend/entrypoint.sh
git commit -m "feat(oidc): bootstrap trusted GitLab client on startup; admin-created users are SSO-eligible"
```

---

### Task 5: Login page continues the SSO flow; GitLab links go to GitLab

When GitLab sends a logged-out user to PLMS, `/oidc/authorize` redirects to `/login?return_to=/oidc/resume/<token>`. The login page ignores `return_to`. The "Open GitLab" links point at `/api/core/gitlab/open` with a doubled `/api` prefix and no auth header (always fails); GitLab's auto sign-in makes a direct link enough.

**Files:**
- Modify: `frontend/src/pages/Login.tsx` (`handleLogin`)
- Modify: `frontend/src/pages/Settings.tsx:121-123, 218-226`
- Modify: `frontend/src/components/projects/ProjectWorkspace.tsx:1067-1075`
- Modify: `frontend/vite.config.ts`
- Modify: `frontend/Dockerfile`

**Interfaces:**
- Consumes: backend serves `/oidc/*` on the same origin as the app (Vite proxy in dev, nginx in prod — Task 6/7).
- Produces: build-time env `VITE_GITLAB_PUBLIC_URL`.

- [ ] **Step 1: Continue to `return_to` after login**

In `frontend/src/pages/Login.tsx`, add above `export function Login()`:

```tsx
/** Only same-origin OIDC paths are allowed as a post-login target (no open redirect). */
function oidcReturnTo(search: string): string | null {
  const value = new URLSearchParams(search).get('return_to');
  if (!value || !value.startsWith('/oidc/') || value.startsWith('//') || value.includes('\\')) return null;
  return value;
}
```

and in `handleLogin` replace `navigate('/');` with:

```tsx
      const returnTo = oidcReturnTo(location.search);
      if (returnTo) {
        // Full page load: /oidc/* is served by the backend, not the SPA.
        window.location.assign(returnTo);
        return;
      }
      navigate('/');
```

- [ ] **Step 2: Point GitLab links at GitLab**

`frontend/src/pages/Settings.tsx`: change the "Open GitLab" anchor to

```tsx
                <a
                  href={getGitlabPublicUrl()}
```

`frontend/src/components/projects/ProjectWorkspace.tsx`: change the "Open in GitLab" anchor's `href` to

```tsx
                    href={project.repo_url || '#'}
```

(GitLab's auto sign-in sends the browser through PLMS SSO; `repo_url` is the public project URL set at provisioning.)

- [ ] **Step 3: Proxy `/oidc` in dev and pass the GitLab URL to the build**

`frontend/vite.config.ts` — add a second proxy entry next to `/api`:

```ts
      '/oidc': {
        target: process.env.API_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: false,
      },
```

`frontend/Dockerfile`, in the `build` stage after `ENV VITE_API_URL=$VITE_API_URL`:

```dockerfile
ARG VITE_GITLAB_PUBLIC_URL=
ENV VITE_GITLAB_PUBLIC_URL=$VITE_GITLAB_PUBLIC_URL
```

- [ ] **Step 4: Typecheck**

Run: `docker run --rm -v "$PWD/frontend:/app" -v /app/node_modules plms-frontend-dev npx tsc -b`
Expected: exit 0.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/Login.tsx frontend/src/pages/Settings.tsx frontend/src/components/projects/ProjectWorkspace.tsx frontend/vite.config.ts frontend/Dockerfile
git commit -m "feat(frontend): resume OIDC flow after login; link straight to GitLab"
```

---

### Task 6: GitLab service in docker compose (local)

**Files:**
- Modify: `docker-compose.yml`
- Modify: `.env.example`
- Modify: `backend/config/settings.py` (`GITLAB_PUBLIC_URL` fallback)

**Interfaces:**
- Consumes: Task 4 entrypoint (`OIDC_CLIENT_SECRET`, `GITLAB_EXTERNAL_URL`), Task 5 Vite `/oidc` proxy.
- Produces: `COMPOSE_PROFILES=dev,gitlab` starts GitLab at `http://localhost:8929` with "Sign in with PLMS".

- [ ] **Step 1: Add the `gitlab` service**

In `docker-compose.yml`, after the `frontend-dev` service, add:

```yaml
  # ---- GitLab (add "gitlab" to COMPOSE_PROFILES, e.g. dev,gitlab) ----------

  gitlab:
    image: ${GITLAB_IMAGE:-gitlab/gitlab-ce:19.5.9-ce.0}
    profiles: [gitlab]
    container_name: plms-gitlab
    hostname: gitlab
    shm_size: 256m
    environment:
      GITLAB_EXTERNAL_URL: ${GITLAB_EXTERNAL_URL:-http://localhost:8929}
      GITLAB_SSH_HOST: ${GITLAB_SSH_HOST:-localhost}
      GITLAB_SSH_PORT: ${GITLAB_SSH_PORT:-2222}
      # Plain defaults, not ${VAR:?}: compose interpolates every service even when
      # the gitlab profile is off, so :? would break dev/prod without GitLab.
      GITLAB_ROOT_PASSWORD: ${GITLAB_ROOT_PASSWORD:-}
      OIDC_ISSUER_URL: ${OIDC_ISSUER_URL:-http://localhost:5173}
      OIDC_CLIENT_ID: ${OIDC_CLIENT_ID:-gitlab}
      OIDC_CLIENT_SECRET: ${OIDC_CLIENT_SECRET:-}
      GITLAB_OMNIBUS_CONFIG: |
        external_url ENV['GITLAB_EXTERNAL_URL']
        # TLS ends at the host nginx / Cloudflare; GitLab listens on plain HTTP :80.
        nginx['listen_port'] = 80
        nginx['listen_https'] = false
        if ENV['GITLAB_EXTERNAL_URL'].start_with?('https://')
          nginx['proxy_set_headers'] = { 'X-Forwarded-Proto' => 'https', 'X-Forwarded-Ssl' => 'on' }
        end
        nginx['real_ip_trusted_addresses'] = ['172.30.250.0/24']
        nginx['real_ip_header'] = 'X-Forwarded-For'
        nginx['real_ip_recursive'] = 'on'
        letsencrypt['enable'] = false
        gitlab_rails['initial_root_password'] = ENV['GITLAB_ROOT_PASSWORD']
        gitlab_rails['gitlab_ssh_host'] = ENV['GITLAB_SSH_HOST']
        gitlab_rails['gitlab_shell_ssh_port'] = ENV['GITLAB_SSH_PORT'].to_i
        # Sign in only through PLMS (root: /users/sign_in?auto_sign_in=false)
        gitlab_rails['omniauth_enabled'] = true
        gitlab_rails['omniauth_allow_single_sign_on'] = ['openid_connect']
        gitlab_rails['omniauth_auto_link_user'] = ['openid_connect']
        gitlab_rails['omniauth_block_auto_created_users'] = false
        gitlab_rails['omniauth_auto_sign_in_with_provider'] = 'openid_connect'
        gitlab_rails['omniauth_providers'] = [{
          name: 'openid_connect',
          label: 'PLMS',
          args: {
            name: 'openid_connect',
            scope: ['openid', 'profile', 'email'],
            response_type: 'code',
            issuer: ENV['OIDC_ISSUER_URL'],
            discovery: false,
            uid_field: 'sub',
            pkce: true,
            client_auth_method: 'basic',
            send_scope_to_token_endpoint: false,
            client_options: {
              identifier: ENV['OIDC_CLIENT_ID'],
              secret: ENV['OIDC_CLIENT_SECRET'],
              redirect_uri: "#{ENV['GITLAB_EXTERNAL_URL']}/users/auth/openid_connect/callback",
              # Browser-facing: same public origin as the PLMS app
              authorization_endpoint: "#{ENV['OIDC_ISSUER_URL']}/oidc/authorize",
              end_session_endpoint: "#{ENV['OIDC_ISSUER_URL']}/oidc/logout",
              # Server-to-server over the compose network
              token_endpoint: 'http://backend:8000/oidc/token',
              userinfo_endpoint: 'http://backend:8000/oidc/userinfo',
              jwks_uri: 'http://backend:8000/oidc/jwks',
            }
          }
        }]
    ports:
      - "127.0.0.1:${GITLAB_HTTP_PORT:-8929}:80"
      - "${GITLAB_SSH_PORT:-2222}:22"
    volumes:
      - gitlab_config:/etc/gitlab
      - gitlab_logs:/var/log/gitlab
      - gitlab_data:/var/opt/gitlab
    restart: unless-stopped
```

Add to the `volumes:` section: `gitlab_config:`, `gitlab_logs:`, `gitlab_data:`.

In the `frontend` (prod) service `build.args`, add `VITE_GITLAB_PUBLIC_URL: ${GITLAB_EXTERNAL_URL:-}`; in `frontend-dev.environment`, add `VITE_GITLAB_PUBLIC_URL: ${GITLAB_EXTERNAL_URL:-http://localhost:8929}`.

- [ ] **Step 2: Let Django fall back to `GITLAB_EXTERNAL_URL`**

In `backend/config/settings.py` replace the `GITLAB_PUBLIC_URL = ...` line with:

```python
GITLAB_PUBLIC_URL = (
    os.environ.get("GITLAB_PUBLIC_URL")
    or os.environ.get("GITLAB_EXTERNAL_URL")
    or "http://localhost:8929"
)
```

- [ ] **Step 3: Document the variables in `.env.example`**

Replace the trailing `# GitLab integration is disabled ...` block with:

```env
# ---------------------------------------------------------------------------
# GitLab + single sign-on (optional). Enable by adding ",gitlab" to
# COMPOSE_PROFILES (e.g. COMPOSE_PROFILES=dev,gitlab).
# ---------------------------------------------------------------------------
# PLMS public origin that browsers use for sign-in (the OIDC issuer)
# dev: http://localhost:5173   prod: https://module.kingscollege.edu.np
OIDC_ISSUER_URL=http://localhost:5173
OIDC_CLIENT_ID=gitlab
# Shared secret between PLMS and GitLab (generate a random value)
OIDC_CLIENT_SECRET=
# GitLab public URL. dev: http://localhost:8929   prod: https://git.kingscollege.edu.np
GITLAB_EXTERNAL_URL=http://localhost:8929
GITLAB_HTTP_PORT=8929
# Host + port for git clone over SSH (prod: a DNS-only, non-Cloudflare-proxied name)
GITLAB_SSH_HOST=localhost
GITLAB_SSH_PORT=2222
# Initial password of GitLab's "root" admin (break-glass login only)
GITLAB_ROOT_PASSWORD=
# Repository provisioning token (Plan 2) — keep empty for now
GITLAB_SYNC_TOKEN=
```

- [ ] **Step 4: Validate the compose file**

Run: `COMPOSE_PROFILES=dev,gitlab docker compose --env-file deploy/dev.env config --services`
Expected: lists `gitlab` together with `db redis backend-dev frontend-dev`.

Run: `COMPOSE_PROFILES=dev docker compose --env-file deploy/dev.env config --services`
Expected: no error and no `gitlab` (the profile is optional).

- [ ] **Step 5: Commit**

```bash
git add docker-compose.yml .env.example backend/config/settings.py
git commit -m "feat: optional GitLab service with PLMS SSO in docker compose"
```

---

### Task 7: Local end-to-end SSO check

No code; proves Tasks 1–6 work together. Requires ~4 GB free for Docker.

- [ ] **Step 1: Configure the local `.env`**

Use the dev config (`cp deploy/dev.env .env` if the root `.env` is the production one) and set:

```env
COMPOSE_PROFILES=dev,gitlab
OIDC_ISSUER_URL=http://localhost:5173
GITLAB_EXTERNAL_URL=http://localhost:8929
OIDC_CLIENT_SECRET=<random>
GITLAB_ROOT_PASSWORD=<random, 12+ chars>
```

- [ ] **Step 2: Start and wait for GitLab (first boot 3–5 min)**

```bash
docker compose up -d --build
docker compose logs backend-dev | grep "OIDC client"           # "Created OIDC client: GitLab (gitlab)"
# /-/readiness answers 404 outside GitLab's monitoring allow-list — use the container health instead
until docker compose ps gitlab | grep -q '(healthy)'; do sleep 10; done; echo ready
```

- [ ] **Step 3: Disable GitLab self-registration (once)**

```bash
docker compose exec gitlab gitlab-rails runner "ApplicationSetting.current.update!(signup_enabled: false)"
```

- [ ] **Step 4: Sign in through PLMS**

In a private browser window open `http://localhost:8929`. Expected sequence: GitLab → `http://localhost:5173/login?return_to=/oidc/resume/...` → log in as `faculty.tech@kings.edu.np` (seeded test account) → back on GitLab, signed in, username derived from the email.

Check server side: `docker compose logs backend-dev | grep -E "oidc/(token|userinfo)"` shows `200` responses.

- [ ] **Step 5: Sign in again while already logged in to PLMS**

Sign out of GitLab, click "Sign in with PLMS": expected immediate sign-in without the PLMS login form (IdP session cookie).

- [ ] **Step 6: Break-glass root login works**

Open `http://localhost:8929/users/sign_in?auto_sign_in=false`, sign in as `root` / `GITLAB_ROOT_PASSWORD`.

---

### Task 8: Server deployment config (nginx + docs)

**Files:**
- Modify: `deploy/nginx-plms.conf.example` (add `/oidc/`)
- Create: `deploy/nginx-gitlab.conf.example`
- Modify: `docs/RUNNING_AND_DEPLOYMENT.md` (new Part F)

- [ ] **Step 1: Proxy `/oidc/` on the PLMS site**

In `deploy/nginx-plms.conf.example`, inside the `443` server block, add before `location / {`:

```nginx
    # Single sign-on endpoints for GitLab -> backend container
    location /oidc/ {
        proxy_pass http://127.0.0.1:8005;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }
```

- [ ] **Step 2: Create `deploy/nginx-gitlab.conf.example`**

```nginx
# GitLab site for the server's own nginx — https://git.kingscollege.edu.np
#
# Cloudflare: A record "git" -> 103.235.196.92 (Proxied); the origin certificate
# must include git.kingscollege.edu.np (e.g. one certificate for
# module.kingscollege.edu.np + git.kingscollege.edu.np, or *.kingscollege.edu.np).
#
# Install:
#   sudo cp deploy/nginx-gitlab.conf.example /etc/nginx/sites-available/gitlab
#   sudo ln -s /etc/nginx/sites-available/gitlab /etc/nginx/sites-enabled/gitlab
#   sudo nginx -t && sudo systemctl reload nginx

server {
    listen 80;
    listen [::]:80;
    server_name git.kingscollege.edu.np;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name git.kingscollege.edu.np;

    ssl_certificate     /etc/ssl/cloudflare/kingscollege.edu.np.pem;
    ssl_certificate_key /etc/ssl/cloudflare/kingscollege.edu.np.key;

    # Same Cloudflare real-IP handling as the PLMS site
    include /etc/nginx/snippets/cloudflare-real-ip.conf;

    # Pushes over HTTPS (Cloudflare caps request bodies at 100 MB on the free plan)
    client_max_body_size 512m;
    proxy_read_timeout 300;

    location / {
        proxy_pass http://127.0.0.1:8929;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-Ssl on;
    }
}
```

Move the `set_real_ip_from` / `real_ip_header` lines from `deploy/nginx-plms.conf.example` into a new `deploy/nginx-cloudflare-real-ip.conf.example` and replace them in the PLMS site with `include /etc/nginx/snippets/cloudflare-real-ip.conf;`, so both sites share one list.

- [ ] **Step 3: Validate both sites**

Run (dummy certs, both files, nginx 1.24):

```bash
docker run --rm \
  -v "$PWD/deploy/nginx-plms.conf.example:/etc/nginx/conf.d/plms.conf:ro" \
  -v "$PWD/deploy/nginx-gitlab.conf.example:/etc/nginx/conf.d/gitlab.conf:ro" \
  -v "$PWD/deploy/nginx-cloudflare-real-ip.conf.example:/etc/nginx/snippets/cloudflare-real-ip.conf:ro" \
  nginx:1.24 sh -c 'apt-get update -qq >/dev/null && apt-get install -yqq openssl >/dev/null 2>&1; mkdir -p /etc/ssl/cloudflare && cd /etc/ssl/cloudflare && for n in module.kingscollege.edu.np kingscollege.edu.np; do openssl req -x509 -nodes -newkey rsa:2048 -subj /CN=t -keyout $n.key -out $n.pem -days 1 2>/dev/null; done; nginx -t'
```

Expected: `test is successful`.

- [ ] **Step 4: Write Part F of the guide**

Add `## Part F — GitLab with PLMS sign-in` to `docs/RUNNING_AND_DEPLOYMENT.md` covering, with commands:
local (Task 7 steps 1–6); server: Cloudflare `git` record + origin certificate covering both hostnames, a **DNS-only** record for Git-over-SSH (e.g. `ssh.git.kingscollege.edu.np` → `103.235.196.92`, firewall `sudo ufw allow 2222/tcp`), production `.env` values (`COMPOSE_PROFILES=prod,gitlab`, `OIDC_ISSUER_URL=https://module.kingscollege.edu.np`, `GITLAB_EXTERNAL_URL=https://git.kingscollege.edu.np`, `GITLAB_SSH_HOST=ssh.git.kingscollege.edu.np`, `OIDC_CLIENT_SECRET`, `GITLAB_ROOT_PASSWORD`), enabling both nginx sites, disabling sign-up (Task 7 step 3), backup (`docker compose exec gitlab gitlab-backup create` + copying `gitlab_config`), and upgrades (bump `GITLAB_IMAGE` along GitLab's upgrade path). Also add the new `/oidc/` location to Part C's nginx description.

- [ ] **Step 5: Commit**

```bash
git add deploy/ docs/RUNNING_AND_DEPLOYMENT.md
git commit -m "docs: GitLab at git.kingscollege.edu.np behind nginx/Cloudflare with PLMS SSO"
```

---

### Task 9: Full regression run

- [ ] **Step 1: Backend suite**

```bash
cd backend
LABELS=$(find apps -path '*/tests/test_*.py' | grep -v test_gitlab_commands | sed 's/\.py$//; s#/#.#g')
DJANGO_DEBUG=True REDIS_URL= python manage.py test $LABELS
```

Expected: only the 2 known `test_repo_access` failures that need a live GitLab (Plan 2 mocks them); all OIDC tests pass (previously 7 errors).

- [ ] **Step 2: Frontend build**

Run: `docker run --rm -v "$PWD/frontend:/app" -v /app/node_modules plms-frontend-dev sh -c 'npx tsc -b && npx vite build --outDir /tmp/dist'`
Expected: exit 0.

- [ ] **Step 3: Update the defects memory / known-issues notes** to drop the fixed OIDC items (templates, open redirect, return_to, GitLab links).

---

## Out of scope (Plan 2: repository provisioning)

- Consolidate `apps/auth/gitlab_sync.py` into `apps/core/gitlab_users.py`; GitLab service account + `GITLAB_SYNC_TOKEN` bootstrap.
- Create a GitLab repo when a PLMS project is created; roles: student → Developer (frozen → Reporter), mentor → Reporter, classroom/owner faculty → Maintainer; remove members on removal.
- Outbox worker as a compose service; fix `next_retry_at` NULL filter, `--apply` flags, and the infinite-loop test.
- Mock GitLab in `test_repo_access` provisioning tests.
- Hash `OIDCClient.client_secret` at rest.
