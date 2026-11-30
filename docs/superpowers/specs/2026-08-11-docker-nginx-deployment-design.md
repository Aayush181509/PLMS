> **Superseded (2026-11-30).** This describes the earlier setup (nginx container on port 3050, `docker-compose.prod.yml`). The current setup is a single `docker-compose.yml` behind the server's own nginx — see [docs/RUNNING_AND_DEPLOYMENT.md](../../RUNNING_AND_DEPLOYMENT.md). Kept for history.

# Docker + nginx production deployment — design

Date: 2026-08-11
Target server: `103.235.196.92`

## Goal

Deploy the PLMS app (Django+ninja backend, React/Vite frontend, Postgres) to the
target server such that:

- Frontend and backend run inside Docker, not directly exposed to the host.
- A single nginx container is the one exposed HTTP entry point, on host port
  **3050**.
- Postgres is exposed directly on **5432:5432** (explicit user choice — DB port
  is open to the public internet, protected only by its password).
- No CORS or cross-origin cookie failures — frontend and API must appear
  same-origin to the browser.

Access is via the raw IP over HTTP for now (no domain, no TLS yet).

## Repo layout constraint

`backend/` and `frontend/` are **separate git repositories** (own remotes:
`PLMSBackend`, `PLMSFrontend`), nested inside this root repo, which explicitly
`.gitignore`s them. Any file changes under `backend/` or `frontend/` commit to
those repos independently of the root repo. New root-level files (`nginx/`,
`docker-compose.prod.yml`, this doc) commit to the root repo. The implementation
plan must account for three separate commits/repos, not one.

## Architecture

```
Browser → http://103.235.196.92:3050
              │
              ▼
        ┌─────────────┐
        │   nginx     │  ONLY container publishing a host port (3050 → 80)
        │             │
        │  /          │──serves──▶ built React static files (baked into image)
        │  /api/*     │──proxy───▶ backend:8000 (internal docker network only)
        └─────────────┘
                              │
                              ▼
                        ┌───────────┐
                        │  backend  │ gunicorn + Django/ninja, no published port
                        └───────────┘
                              │
                              ▼
                        ┌───────────┐
                        │    db     │ postgres, published 5432:5432
                        └───────────┘
```

Frontend and API are served from the same origin
(`http://103.235.196.92:3050`), so the browser never issues a cross-origin
request — CORS is structurally avoided, not just configured around. The
existing `SameSite=Strict` refresh-token cookie also works correctly because
it is same-site by construction.

## Components

### 1. `nginx/` (new, root repo)

- `nginx/Dockerfile` — multi-stage:
  - Stage `build`: `node:20-alpine`, copies `frontend/`, `npm ci`, builds with
    `VITE_API_URL=/api` (build arg) so the frontend's compiled JS calls the
    API via a relative path — no absolute origin baked in.
  - Stage `final`: `nginx:alpine`, copies the built `dist/` into
    `/usr/share/nginx/html`, copies `nginx/nginx.conf`.
- `nginx/nginx.conf`:
  - `listen 80`
  - `location /` → serve static files, SPA fallback (`try_files $uri /index.html`)
  - `location /api/` → `proxy_pass http://backend:8000/api/;` with
    `proxy_set_header Host/X-Forwarded-For/X-Forwarded-Proto` set.
- This is the only service in `docker-compose.prod.yml` that publishes a host
  port (`3050:80`).

### 2. Backend — production entrypoint (`backend/` repo)

- Add `gunicorn` to `backend/requirements.txt`.
- New `backend/Dockerfile.prod`: same base as the existing dev `Dockerfile`,
  but `COPY`s the app code into the image (prod doesn't bind-mount source) and
  runs a production entrypoint.
- New `backend/entrypoint.prod.sh`: runs `migrate --noinput`, then
  `seed_accounts` (kept per explicit decision — test accounts stay seeded in
  this deployment for now), then
  `exec gunicorn config.wsgi:application --bind 0.0.0.0:8000` (confirmed:
  `backend/config/wsgi.py` exists).
- Not published to the host; reachable only via the internal docker network
  as `backend:8000`.

### 3. Backend — decouple cookie security from DEBUG (`backend/` repo)

Today `backend/apps/auth/api.py:61` sets the refresh-token cookie with
`secure=not settings.DEBUG`. With `DJANGO_DEBUG=False` in production this
becomes a `Secure` cookie, which the browser will refuse to store/send over
plain HTTP — silently breaking session refresh/login persistence on this
HTTP-only deployment.

Fix: add a `COOKIE_SECURE` setting in `settings.py`, sourced from a
`COOKIE_SECURE` env var (default `not DEBUG` to preserve current behavior
elsewhere), and use `settings.COOKIE_SECURE` instead of `not settings.DEBUG`
in `apps/auth/api.py`. For this deployment, `backend/.env.prod` sets
`COOKIE_SECURE=False` explicitly. When TLS/a domain is added later, flip it to
`True` — no other code change needed.

### 4. `docker-compose.prod.yml` (new, root repo)

Sits alongside the existing `docker-compose.yml` (untouched, still the local
dev workflow). Services:

- `db`: `postgres:16-alpine`, `ports: ["5432:5432"]`, named volume for data,
  healthcheck (same as current).
- `backend`: `build: { context: ./backend, dockerfile: Dockerfile.prod }`,
  `env_file: ./backend/.env.prod`, `depends_on: db (healthy)`, **no**
  `ports:` entry.
- `nginx`: `build: ./nginx`, build arg `VITE_API_URL=/api`,
  `depends_on: backend`, `ports: ["3050:80"]`.

### 5. `backend/.env.prod` (new, `backend/` repo, gitignored)

- `DJANGO_DEBUG=False`
- `ALLOWED_HOSTS=103.235.196.92,backend,localhost`
- `ALLOWED_ORIGINS=http://103.235.196.92:3050`
- `COOKIE_SECURE=False`
- `DB_HOST=db`, `DB_PORT=5432`, `DB_NAME/DB_USER/DB_PASSWORD` matching the
  `db` service (generate a strong password — this DB is publicly reachable)
- Freshly generated `DJANGO_SECRET_KEY` / `JWT_SECRET` (not the dev values
  currently committed in `backend/.env`)
- `FRONTEND_URL=http://103.235.196.92:3050`
- Carry over the remaining existing vars (`RESEND_API_KEY`,
  `RATE_LIMIT_*`, TTLs, etc.) from `backend/.env.example` as-is unless the
  user says otherwise.

Add `.env.prod` to `backend/.gitignore` explicitly — the existing
`.gitignore` entry `.env` does not glob-match `.env.prod`.

## Explicitly out of scope (by user decision)

- **TLS/HTTPS** — no domain yet; raw-IP HTTP deployment. Design keeps
  `COOKIE_SECURE` as a single flag to flip later.
- **Restricting Postgres's public exposure** — user confirmed `5432:5432`
  open to the internet is intentional.
- **Removing seeded test accounts** (`student@plms.edu` /
  `password123`, etc.) from production — user chose to keep seeding for now.

## Verification plan

1. `docker compose -f docker-compose.prod.yml up --build` on the target
   server.
2. Confirm only ports `3050` and `5432` are listening on the host
   (`docker compose ps`, `ss -tlnp`).
3. Load `http://103.235.196.92:3050` in a browser — frontend loads, no CORS
   errors in console.
4. Log in with a seeded test account; confirm the refresh cookie is set
   (check dev tools → Application → Cookies) and session survives a page
   reload (refresh-token flow working over HTTP).
5. Confirm direct backend/frontend ports (8000/5173) are **not** reachable
   from outside the docker network.
6. Confirm `psql -h 103.235.196.92 -p 5432 -U plms` connects from outside.
