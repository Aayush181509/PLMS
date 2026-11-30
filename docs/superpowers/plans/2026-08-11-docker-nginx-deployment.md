> **Superseded (2026-11-30).** This describes the earlier setup (nginx container on port 3050, `docker-compose.prod.yml`). The current setup is a single `docker-compose.yml` behind the server's own nginx — see [docs/RUNNING_AND_DEPLOYMENT.md](../../RUNNING_AND_DEPLOYMENT.md). Kept for history.

# Docker + nginx Production Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deploy the PLMS app to `103.235.196.92` behind a single nginx container exposed on host port 3050, with Postgres exposed on 5432 and backend/frontend reachable only through nginx's internal docker network — eliminating CORS/cross-origin-cookie failures by making frontend and API same-origin.

**Architecture:** One new nginx image (multi-stage: builds the React frontend, then serves it statically and reverse-proxies `/api/` to the backend). A new `docker-compose.prod.yml` wires `db` (published), `backend` (internal-only), and `nginx` (published on 3050) together, alongside a hardened backend production image (gunicorn instead of the dev server) and a fix that decouples the refresh-token cookie's `Secure` flag from `DEBUG` so login works over plain HTTP.

**Tech Stack:** Django 5 + django-ninja (backend), React + Vite + TypeScript (frontend), PostgreSQL 16, gunicorn, nginx:alpine, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-08-11-docker-nginx-deployment-design.md`

## Global Constraints

- nginx is the **only** container publishing an HTTP host port: `3050:80`.
- Postgres is published as `5432:5432` (explicit user decision — intentionally open to the internet).
- `backend` and `frontend` publish **no** host ports in production — reachable only via the internal docker network as `backend:8000`.
- No domain/TLS yet — raw IP over HTTP (`http://103.235.196.92:3050`). `COOKIE_SECURE=False` for this deployment.
- Frontend and API must be same-origin through nginx (`/` → frontend static files, `/api/` → backend) so no CORS configuration is relied upon.
- Production entrypoint keeps running `seed_accounts` on startup (explicit decision — test accounts stay seeded for now).
- `backend/` and `frontend/` are **separate git repositories** (remotes `PLMSBackend`, `PLMSFrontend`) nested inside this root repo, which `.gitignore`s them entirely. Commits to files under `backend/` go to the `PLMSBackend` repo; commits under `frontend/` go to `PLMSFrontend`; everything else (root `docker-compose.prod.yml`, `nginx/`, root `.gitignore`, this plan) goes to the root repo. Each task below states which repo its commit belongs to.

---

### Task 1: Decouple refresh-cookie `Secure` flag from `DEBUG` (repo: `backend`)

**Files:**
- Modify: `backend/config/settings.py:24` (Core section, right after the `DEBUG` line)
- Modify: `backend/apps/auth/api.py:61` (inside `_set_refresh_cookie`)
- Create: `backend/apps/auth/tests/__init__.py`
- Create: `backend/apps/auth/tests/test_cookie_security.py`

**Interfaces:**
- Produces: `settings.COOKIE_SECURE` (bool), read from env var `COOKIE_SECURE` (`"True"`/`"False"` string, default `"True"`) — same idiom as `settings.DEBUG`.
- Consumes: nothing from other tasks.

**Context:** Today `backend/apps/auth/api.py:61` sets `secure=not settings.DEBUG` on the refresh-token cookie. With `DJANGO_DEBUG=False` in production this becomes a browser-enforced `Secure` cookie, which is silently dropped over plain HTTP — breaking session refresh on this HTTP-only deployment. This task adds an independent `COOKIE_SECURE` setting so cookie security and debug mode can be controlled separately.

- [ ] **Step 1: Ensure the local dev DB is reachable for running backend tests**

Django's test runner needs to create/drop a test database against Postgres. From the repo root:

```bash
docker compose up -d db
```

Expected: `db` container starts (or is already running) and becomes healthy (`docker compose ps` shows `plms-db` as `healthy`).

- [ ] **Step 2: Write the failing test**

Create `backend/apps/auth/tests/__init__.py` (empty file).

Create `backend/apps/auth/tests/test_cookie_security.py`:

```python
"""
Tests for the refresh-token cookie's Secure flag being controlled by the
dedicated COOKIE_SECURE setting, independent of DEBUG.
"""
from django.test import TestCase, override_settings

REFRESH_COOKIE_KEY = "plms_refresh_token"


class RefreshCookieSecureFlagTest(TestCase):
    def _register(self, email):
        return self.client.post(
            "/api/auth/register",
            data={"email": email, "password": "SuperSecret123!", "role": "student"},
            content_type="application/json",
        )

    @override_settings(COOKIE_SECURE=False)
    def test_refresh_cookie_not_secure_when_disabled(self):
        response = self._register("cookie-test-insecure@example.com")
        self.assertEqual(response.status_code, 200)
        cookie = response.cookies[REFRESH_COOKIE_KEY]
        self.assertFalse(cookie["secure"])

    @override_settings(COOKIE_SECURE=True)
    def test_refresh_cookie_secure_when_enabled(self):
        response = self._register("cookie-test-secure@example.com")
        self.assertEqual(response.status_code, 200)
        cookie = response.cookies[REFRESH_COOKIE_KEY]
        self.assertTrue(cookie["secure"])
```

- [ ] **Step 3: Run the test to verify it fails**

The host machine has no local Python/Django install and `backend/.env`'s `DB_HOST=db` only resolves inside the docker-compose network — so run tests through the existing dev `backend` container (from the root `docker-compose.yml`), which has dependencies installed and sits on that network with the code bind-mounted:

Run: `docker compose run --rm backend python manage.py test apps.auth.tests.test_cookie_security -v 2`
Expected: `FAIL` — `override_settings(COOKIE_SECURE=...)` raises because `COOKIE_SECURE` doesn't exist on `settings` yet (or the `secure` flag doesn't reflect it), i.e. at least one of the two test methods fails.

- [ ] **Step 4: Add the `COOKIE_SECURE` setting**

In `backend/config/settings.py`, change:

```python
DEBUG = os.environ.get("DJANGO_DEBUG", "True") == "True"
```

to:

```python
DEBUG = os.environ.get("DJANGO_DEBUG", "True") == "True"

# Independent of DEBUG so the refresh-token cookie's Secure flag can be
# controlled explicitly (e.g. False on an HTTP-only deployment with no TLS
# yet, without having to turn DEBUG on to match).
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "True") == "True"
```

- [ ] **Step 5: Use the new setting in `_set_refresh_cookie`**

In `backend/apps/auth/api.py`, change line 61 from:

```python
        secure=not settings.DEBUG,
```

to:

```python
        secure=settings.COOKIE_SECURE,
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `docker compose run --rm backend python manage.py test apps.auth.tests.test_cookie_security -v 2`
Expected: `OK` — both tests pass.

- [ ] **Step 7: Run the full backend test suite to check for regressions**

Run: `docker compose run --rm backend python manage.py test`
Expected: `OK` (same pass/fail count as before this change, plus the 2 new passing tests).

- [ ] **Step 8: Commit (in the `backend` repo)**

```bash
cd backend
git add config/settings.py apps/auth/api.py apps/auth/tests/__init__.py apps/auth/tests/test_cookie_security.py
git commit -m "Decouple refresh-cookie Secure flag from DEBUG via COOKIE_SECURE setting"
```

---

### Task 2: Production backend image (gunicorn) (repo: `backend`)

**Files:**
- Modify: `backend/requirements.txt`
- Create: `backend/Dockerfile.prod`
- Create: `backend/entrypoint.prod.sh`

**Interfaces:**
- Produces: a buildable image (tag it `plms-backend-prod` locally for testing) that runs migrations, seeds accounts, then serves on `0.0.0.0:8000` via gunicorn using `config.wsgi:application` (confirmed to exist at `backend/config/wsgi.py`).
- Consumes: nothing from Task 1 (independent; both modify `backend/` but different files).

- [ ] **Step 1: Add gunicorn to requirements**

In `backend/requirements.txt`, add a new line:

```
gunicorn>=23.0
```

- [ ] **Step 2: Write the production entrypoint script**

Create `backend/entrypoint.prod.sh`:

```bash
#!/usr/bin/env bash
set -e

echo "==> Running Django migrations..."
python manage.py migrate --noinput

echo "==> Seeding test accounts (idempotent)..."
python manage.py seed_accounts

echo "==> Starting gunicorn..."
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3
```

- [ ] **Step 3: Write the production Dockerfile**

Create `backend/Dockerfile.prod`:

```dockerfile
# Production image for the PLMS Django backend — bakes in app code and runs
# gunicorn instead of the dev server used by the local docker-compose setup.
FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN chmod +x /app/entrypoint.prod.sh

EXPOSE 8000

ENTRYPOINT ["bash", "/app/entrypoint.prod.sh"]
```

- [ ] **Step 4: Build the image**

Run: `cd backend && docker build -f Dockerfile.prod -t plms-backend-prod:test .`
Expected: build completes successfully, ending with `naming to docker.io/library/plms-backend-prod:test`.

- [ ] **Step 5: Verify gunicorn is installed and the entrypoint is executable**

Run: `docker run --rm --entrypoint gunicorn plms-backend-prod:test --version`
Expected: prints a gunicorn version string (e.g. `gunicorn (version 23.x.x)`), confirming gunicorn installed correctly and the base image is sound.

- [ ] **Step 6: Commit (in the `backend` repo)**

```bash
cd backend
git add requirements.txt Dockerfile.prod entrypoint.prod.sh
git commit -m "Add production Docker image running gunicorn"
```

---

### Task 3: Production backend env file (repo: `backend`)

**Files:**
- Create: `backend/.env.prod` (secrets — not committed)
- Modify: `backend/.gitignore`

**Interfaces:**
- Produces: `backend/.env.prod`, consumed by the `backend` service's `env_file:` in Task 5's `docker-compose.prod.yml`. Must define `DB_PASSWORD` matching the value put in the root `.env.prod` created in Task 5.
- Consumes: nothing from Tasks 1–2.

- [ ] **Step 1: Add `.env.prod` to `.gitignore`**

`backend/.gitignore` currently contains an exact-match `.env` entry, which does **not** glob-match `.env.prod`. Add it explicitly. Edit `backend/.gitignore` to add a new line:

```
.env.prod
```

- [ ] **Step 2: Verify the ignore rule works**

Run: `cd backend && touch .env.prod && git check-ignore -v .env.prod`
Expected: prints `.gitignore:<line>:.env.prod	.env.prod` (confirms it's ignored), not an error/empty output.

- [ ] **Step 3: Generate strong secrets**

Run these three times to get three independent random values (used below):

```bash
openssl rand -base64 48
```

Use one output for `DJANGO_SECRET_KEY`, one for `JWT_SECRET`, and a shorter one (or `openssl rand -base64 24`) for `DB_PASSWORD`. **Use the same `DB_PASSWORD` value here as in the root `.env.prod` created in Task 5** — Postgres is configured from the root file, Django connects to it using this file.

- [ ] **Step 4: Write `backend/.env.prod`**

Create `backend/.env.prod` (replace the bracketed values with the secrets generated above):

```
DJANGO_SECRET_KEY=[paste generated value]
DJANGO_DEBUG=False
DJANGO_TIME_ZONE=Asia/Kathmandu
ALLOWED_HOSTS=103.235.196.92,backend,localhost
ALLOWED_ORIGINS=http://103.235.196.92:3050
COOKIE_SECURE=False

DB_NAME=plms
DB_USER=plms
DB_PASSWORD=[same value as root .env.prod's DB_PASSWORD]
DB_HOST=db
DB_PORT=5432

JWT_SECRET=[paste generated value]
JWT_ISSUER=plms-api
JWT_AUDIENCE=plms-app
ACCESS_TOKEN_TTL_MINUTES=15
REFRESH_TOKEN_TTL_DAYS=7
REFRESH_ROTATION_GRACE_SECONDS=60
MAX_SESSIONS_PER_IDENTITY=10
LOCKOUT_MAX_ATTEMPTS=5
LOCKOUT_DURATION_MINUTES=30

FRONTEND_URL=http://103.235.196.92:3050

INVITE_TOKEN_EXPIRY_HOURS=48

RESEND_API_KEY=re_your_api_key_here

RATE_LIMIT_LOGIN_IP=5
RATE_LIMIT_LOGIN_ACCOUNT=5
RATE_LIMIT_REGISTER=5
RATE_LIMIT_INVITE=3
RATE_LIMIT_INVITE_ACCEPT=3
RATE_LIMIT_REFRESH=10
RATE_LIMIT_PASSWORD_RESET_REQUEST=3
RATE_LIMIT_PASSWORD_RESET_CONFIRM=3
```

Replace `RESEND_API_KEY` with your real production key before deploying if outbound email (invites/password reset) needs to work.

- [ ] **Step 5: Confirm the file won't be committed**

Run: `cd backend && git status --short`
Expected: `.env.prod` does **not** appear in the output (confirms it's ignored, not just untracked).

- [ ] **Step 6: Commit the gitignore change (in the `backend` repo)**

```bash
cd backend
git add .gitignore
git commit -m "Ignore backend/.env.prod"
```

(`.env.prod` itself is never committed — it must be created directly on the deployment target, or copied over a secure channel such as `scp`.)

---

### Task 4: nginx image — build frontend, serve it, proxy `/api/` (repo: root)

**Files:**
- Create: `nginx/Dockerfile`
- Create: `nginx/nginx.conf`

**Interfaces:**
- Produces: a buildable image (tag `plms-nginx-prod` locally for testing) listening on port 80, serving the built frontend at `/` and proxying `/api/` to `http://backend:8000/api/`.
- Consumes: `frontend/` source tree (read-only, via `COPY` in the Docker build context) and `VITE_API_URL` build arg. Does not modify anything in `frontend/`.

- [ ] **Step 1: Write the nginx server config**

Create `nginx/nginx.conf`:

```nginx
server {
    listen 80;
    server_name _;

    root /usr/share/nginx/html;
    index index.html;

    location /api/ {
        proxy_pass http://backend:8000/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

- [ ] **Step 2: Write the multi-stage Dockerfile**

Create `nginx/Dockerfile` (note: build context will be the **repo root**, not `nginx/`, so it can read `frontend/` — this is set in Task 5's compose file):

```dockerfile
# Stage 1 — build the React frontend as static assets.
FROM node:20-alpine AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ARG VITE_API_URL=/api
ENV VITE_API_URL=$VITE_API_URL
RUN npm run build

# Stage 2 — serve the built assets and proxy /api/ to the backend.
FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
```

- [ ] **Step 3: Build the image**

Run from the repo root:

```bash
docker build -f nginx/Dockerfile -t plms-nginx-prod:test .
```

Expected: both stages complete successfully (the `build` stage runs `npm ci` and `tsc -b && vite build`; the final stage copies `dist/` and the config), ending with `naming to docker.io/library/plms-nginx-prod:test`.

- [ ] **Step 4: Smoke-test static serving in isolation**

Run: `docker run --rm -d -p 8080:80 --name plms-nginx-smoketest plms-nginx-prod:test`

Then: `curl -sf http://localhost:8080/ | grep -o '<title>[^<]*</title>'`
Expected: prints the frontend's `<title>` tag (confirms `index.html` is being served). The `/api/` location will fail with a connection error here since no `backend` host exists in this standalone run — that's expected and checked in Task 5.

Then clean up: `docker stop plms-nginx-smoketest`

- [ ] **Step 5: Commit (in the root repo)**

```bash
git add nginx/Dockerfile nginx/nginx.conf
git commit -m "Add nginx image: serves built frontend, proxies /api/ to backend"
```

---

### Task 5: Wire it together — `docker-compose.prod.yml` (repo: root)

**Files:**
- Create: `docker-compose.prod.yml`
- Create: `.env.prod` (root-level, secrets — not committed)
- Modify: `.gitignore` (root)

**Interfaces:**
- Consumes: `backend/Dockerfile.prod` + `backend/.env.prod` (Tasks 2–3), `nginx/Dockerfile` + `nginx/nginx.conf` (Task 4).
- Produces: a running stack reachable at `http://localhost:3050` (locally) / `http://103.235.196.92:3050` (on the target server), with Postgres reachable at `localhost:5432` / `103.235.196.92:5432`.

- [ ] **Step 1: Add root `.env.prod` to `.gitignore`**

The root `.gitignore` currently has an exact-match `.env` entry, same issue as Task 3. Edit root `.gitignore` to add:

```
.env.prod
```

- [ ] **Step 2: Write the root `.env.prod`**

Create `.env.prod` at the repo root, using the **same** `DB_PASSWORD` value you put in `backend/.env.prod` in Task 3:

```
DB_NAME=plms
DB_USER=plms
DB_PASSWORD=[same value as backend/.env.prod's DB_PASSWORD]
```

- [ ] **Step 3: Write `docker-compose.prod.yml`**

Create `docker-compose.prod.yml` at the repo root:

```yaml
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: ${DB_NAME}
      POSTGRES_USER: ${DB_USER}
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    ports:
      - "5432:5432"
    volumes:
      - plms_pg_data_prod:/var/lib/postgresql/data
    container_name: plms-db-prod
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${DB_USER} -d ${DB_NAME}"]
      interval: 3s
      timeout: 3s
      retries: 10

  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile.prod
    env_file:
      - ./backend/.env.prod
    depends_on:
      db:
        condition: service_healthy
    container_name: plms-backend-prod

  nginx:
    build:
      context: .
      dockerfile: nginx/Dockerfile
      args:
        VITE_API_URL: /api
    depends_on:
      - backend
    ports:
      - "3050:80"
    container_name: plms-nginx-prod

volumes:
  plms_pg_data_prod:
```

- [ ] **Step 4: Validate the compose file**

Run: `docker compose -f docker-compose.prod.yml --env-file .env.prod config`
Expected: prints the fully resolved compose configuration with no errors, and `${DB_PASSWORD}` etc. are substituted with real values (not left as literal `${...}`).

- [ ] **Step 5: Bring the stack up**

Run: `docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build`
Expected: all three services (`plms-db-prod`, `plms-backend-prod`, `plms-nginx-prod`) start; `docker compose -f docker-compose.prod.yml ps` shows `db` as `healthy` and `backend`/`nginx` as `running`.

- [ ] **Step 6: Verify only 3050 and 5432 are published**

Run: `docker compose -f docker-compose.prod.yml ps --format "table {{.Name}}\t{{.Ports}}"`
Expected: `plms-nginx-prod` shows `0.0.0.0:3050->80/tcp`, `plms-db-prod` shows `0.0.0.0:5432->5432/tcp`, and `plms-backend-prod` shows **no** host port mapping.

- [ ] **Step 7: Verify the API is reachable only through nginx**

Run: `curl -sf http://localhost:3050/api/health`
Expected: `{"status": "ok"}`

Run: `curl -s -o /dev/null -w "%{errno}\n" http://localhost:8000/api/health || echo "connection refused as expected"`
Expected: connection fails (backend port 8000 is not published to the host).

- [ ] **Step 8: Verify the frontend loads**

Run: `curl -sf http://localhost:3050/ | grep -o '<title>[^<]*</title>'`
Expected: prints the frontend's `<title>` tag.

- [ ] **Step 9: Verify same-origin login + refresh cookie works over HTTP**

Run:

```bash
curl -i -sS -X POST http://localhost:3050/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"student@plms.edu","password":"password123"}'
```

Expected: `HTTP/1.1 200 OK`, a JSON body with `accessToken`, and a `Set-Cookie: plms_refresh_token=...` header **without** a `Secure` attribute (confirms Task 1's fix is effective end-to-end: the cookie is being set and will be stored by a browser over plain HTTP).

- [ ] **Step 10: Verify Postgres is reachable directly**

Run: `psql -h localhost -p 5432 -U plms -d plms -c '\dt' ` (password: the `DB_PASSWORD` from `.env.prod`; skip if `psql` isn't installed locally — `docker exec -it plms-db-prod psql -U plms -d plms -c '\dt'` works from inside the container as a fallback).
Expected: connects successfully and lists tables.

- [ ] **Step 11: Tear down the local verification stack**

Run: `docker compose -f docker-compose.prod.yml down`
(Keep the named volume `plms_pg_data_prod` if you want to preserve local test data, or add `-v` to remove it too — your call, not required for the deployment itself.)

- [ ] **Step 12: Commit (in the root repo)**

```bash
git add docker-compose.prod.yml .gitignore
git commit -m "Add production docker-compose stack: nginx (3050) + internal backend + published db (5432)"
```

(`.env.prod` itself is never committed.)

---

### Task 6: Deploy to `103.235.196.92`

This task is a manual runbook (not code) — SSH access to the target server is required and is outside what an agent/automated worker can do without credentials being supplied at execution time.

**Files:** none (deployment steps only).

**Interfaces:** Consumes the artifacts from Tasks 1–5 (root repo, `backend` repo, `nginx/`), all already committed to their respective git remotes.

- [ ] **Step 1: Push all three repos**

```bash
cd backend  && git push origin main
cd ../frontend && git push origin main   # only if frontend/ had changes; this plan makes none
cd .. && git push origin main
```

- [ ] **Step 2: On the target server, clone all three repos into the same layout**

```bash
ssh <user>@103.235.196.92
git clone <root-repo-url> plms && cd plms
git clone git@github.com:Pathway-IQ/PLMSBackend.git backend
git clone git@github.com:Pathway-IQ/PLMSFrontend.git frontend
```

(The root repo's `.gitignore` excludes `backend/`/`frontend/` from itself, matching the existing local layout — clone them as siblings inside the root repo's directory, not as part of the root repo's own history.)

- [ ] **Step 3: Recreate the two `.env.prod` files on the server**

Create `backend/.env.prod` and `.env.prod` (root) directly on the server with the same content written in Tasks 3 and 5 (use the same generated secrets, or generate fresh ones for the real deployment — either is fine, they just need to match between the two files' `DB_PASSWORD`). Do **not** commit or `scp` these in plaintext over an untrusted channel; use `scp` over SSH or paste directly via an editor on the server.

- [ ] **Step 4: Bring the stack up**

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

- [ ] **Step 5: Verify from your local machine**

```bash
curl -sf http://103.235.196.92:3050/api/health
```

Expected: `{"status": "ok"}`

Open `http://103.235.196.92:3050` in a browser, log in with a seeded test account (e.g. `student@plms.edu` / `password123`), and confirm the session survives a page reload (checks the cookie fix from Task 1 works over the real network path, not just `localhost`).

- [ ] **Step 6: Verify Postgres is reachable from outside**

```bash
psql -h 103.235.196.92 -p 5432 -U plms -d plms -c '\dt'
```

Expected: connects and lists tables (confirms the intentional public DB exposure works as configured).

---

## Self-Review Notes

- **Spec coverage:** nginx single entry on 3050 (Task 4/5), Postgres on 5432 (Task 5), backend/frontend internal-only (Task 5), same-origin routing to kill CORS (Task 4/5), cookie-security decoupling (Task 1), separate-repo commit boundaries (called out per task), verification plan from the spec (Task 5 steps 4–11, Task 6). Explicitly-out-of-scope items from the spec (TLS, restricting 5432, removing seeded accounts) are intentionally not tasked.
- **Placeholder scan:** the only bracketed values (`[paste generated value]`) are secrets that cannot be generated ahead of time in a plan document — each is paired with the exact command to generate it and the exact file/line to place it in, which is the standard way to handle secrets in a plan.
- **Type/name consistency:** `COOKIE_SECURE` (Task 1) is referenced identically in `backend/.env.prod` (Task 3) and nowhere else. `REFRESH_COOKIE_KEY = "plms_refresh_token"` (existing code, confirmed) matches the test in Task 1. `backend:8000` (nginx proxy target, Task 4) matches the `backend` service name and lack of custom port in Task 5's compose file. `VITE_API_URL` build arg (Task 4's Dockerfile) matches the value passed in Task 5's compose `build.args`.
