# PLMS App

Project Lifecycle Management System — a Django REST + React (Vite) full-stack application.

## Structure

```
frontend/   React + TypeScript + Vite frontend
backend/    Django REST backend (apps/, config/, manage.py)
deploy/     Example nginx site config for the server
docs/       Guides (start with docs/RUNNING_AND_DEPLOYMENT.md)
seed/       Git-ignored cohort data for `manage.py seed_mentorship`
scripts/    Operational scripts (GitLab bootstrap, etc.)
```

## Running locally

```bash
cp .env.example .env
docker compose up -d --build
```

Open http://localhost:5173. One `docker-compose.yml` serves both development and
production (`COMPOSE_PROFILES=dev|prod` in `.env`). Full walkthrough, including
server deployment behind nginx: **[docs/RUNNING_AND_DEPLOYMENT.md](docs/RUNNING_AND_DEPLOYMENT.md)**.

## Local GitLab CE (Self-Managed)

PLMS uses a locally hosted GitLab CE instance for repository management. PLMS creates and manages GitLab accounts automatically — PLMS is the single source of identity.

### Requirements

- **RAM**: Minimum 4 GB dedicated to Docker Desktop (8 GB+ recommended). GitLab CE requires ~2.5–3 GB on its own.
- **Docker Desktop**: Set **Resources → Advanced → Memory** to at least **4 GB** (preferably 6–8 GB).
- **Ports**: 8929 (HTTP) and 2224 (SSH) must be free on the host.

### Start GitLab

GitLab is part of the main `docker-compose.yml` (profile `gitlab`; set `COMPOSE_PROFILES=dev,gitlab` in `.env`):

```bash
docker compose up -d gitlab
```

**First boot takes 3–5 minutes.** Wait for the health check to pass:

```bash
docker compose ps gitlab     # STATUS should show "(healthy)"
docker compose logs -f gitlab
```

### Bootstrap GitLab (creates the service account, token and `plms` group)

Run the bootstrap script (idempotent, safe to re-run):

```bash
docker compose cp deploy/gitlab-bootstrap.rb gitlab:/tmp/plms-bootstrap.rb
docker compose exec gitlab gitlab-rails runner /tmp/plms-bootstrap.rb
```

It prints `GITLAB_SYNC_TOKEN=...` and `GITLAB_GROUP_ID=...` **once** — copy them immediately.

### Configure Backend

Add the printed values to the root `.env`:

```env
GITLAB_URL=http://gitlab
GITLAB_SYNC_TOKEN=glpat-xxxxxxxxxxxxxxxxxxxx
GITLAB_GROUP_ID=123
```

- `GITLAB_URL` — internal Docker network URL (used by the backend to call the GitLab API)
- `GITLAB_SYNC_TOKEN` — personal access token of the `plms-bot` service account (api scope only, 364-day expiry; rerun the bootstrap yearly)
- `GITLAB_GROUP_ID` — numeric ID of the top-level `plms` group (informational; repositories are placed by the group path)

Restart the backend to pick up the new env vars, then apply migrations:

```bash
docker compose up -d backend-dev      # backend on the server
docker compose exec backend-dev python manage.py migrate
```

### What the Bootstrap Does

1. Creates the service account `plms-bot` (instance admin, never a human login; re-activated if blocked).
2. Creates a personal access token for it with `api` scope only (no `sudo`), 364-day expiry.
3. Creates the top-level private group `plms`.
4. Disables public sign-up on GitLab.

PLMS creates GitLab accounts only for verified emails and never links a PLMS login to
an admin, bot or service account. On GitLab instances set up with the old
`scripts/gitlab_bootstrap.sh`, block or delete the unused `plms-service` user.

### Management Commands

After configuring the backend, create GitLab accounts and one repository per project
(members follow PLMS roles). The command is idempotent and safe to re-run:

```bash
docker compose exec backend-dev python manage.py gitlab_sync
```

See `docs/RUNNING_AND_DEPLOYMENT.md` Part F for setup, cron and the access table.

### Break-Glass Admin Recovery

If OIDC SSO is broken and you cannot log in to GitLab:

```bash
# Access GitLab Rails console
docker compose exec -T gitlab gitlab-rails console

# Create a local admin user (bypasses OIDC)
user = User.new(username: 'breakglass', email: 'breakglass@local', name: 'Break-glass Admin', admin: true, skip_confirmation: true, password: 'SecurePass123!', password_confirmation: 'SecurePass123!')
user.save!

# Grant admin access
user.update!(admin: true)

# Login at http://gitlab.localtest.me:8929/users/sign_in?auto_sign_in=false
```

Reference: [GitLab 17.4 Rails Console](https://docs.gitlab.com/ee/administration/rails_console.html)

## Backend

```bash
cd backend
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

## Frontend

```bash
cd frontend
npm install
npm run dev
```

## Local Development / Test Accounts

After running `python manage.py seed_accounts`, the following test accounts are
available (default password: `password123` — **do not use in production**):

| Email                 | Role         | Notes            |
| --------------------- | ------------ | ---------------- |
| `admin@plms.edu`      | Super Admin  | Full access      |
| `acme@plms.edu`       | Organization | Verified org     |
| `faculty@plms.edu`    | Faculty      | Org-acme member  |
| `mentor@plms.edu`     | Mentor       | Org-acme member  |
| `student@plms.edu`    | Student      | Org-acme member  |

To seed with a different password:

```bash
cd backend
python manage.py seed_accounts --password YOUR_PASSWORD
```
