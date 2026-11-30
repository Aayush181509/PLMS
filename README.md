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

```bash
cd database
# Start GitLab alongside the existing stack (uses override file)
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml up -d gitlab
```

**First boot takes 3–5 minutes.** Wait for the health check to pass:

```bash
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml ps gitlab
# STATUS should show "(healthy)"
```

Or tail logs:

```bash
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml logs -f gitlab
```

### Bootstrap GitLab (creates admin bot, token, group, disables public sign-up)

Set a root password for GitLab's initial root user (used only once during bootstrap):

```bash
export GITLAB_ROOT_PASSWORD="your-secure-root-password"
# Windows PowerShell: $env:GITLAB_ROOT_PASSWORD="your-secure-root-password"
```

Run the bootstrap script (idempotent, safe to re-run):

```bash
# Linux/macOS/Git Bash:
cd ..
./scripts/gitlab_bootstrap.sh

# Windows (Command Prompt):
cd ..
scripts\gitlab_bootstrap.bat

# Windows (PowerShell):
cd ..
.\scripts\gitlab_bootstrap.bat
```

The script prints two values **once** to the terminal — copy them immediately:

```
=== BOOTSTRAP OUTPUT ===
GITLAB_TOKEN=glpat-xxxxxxxxxxxxxxxxxxxx
========================
=== BOOTSTRAP OUTPUT ===
GITLAB_GROUP_ID=123
========================
```

### Configure Backend

Edit `backend/.env` and add the values printed by the bootstrap:

```env
GITLAB_URL=http://gitlab:8929
GITLAB_PUBLIC_URL=http://localhost:8929
GITLAB_SYNC_TOKEN=glpat-xxxxxxxxxxxxxxxxxxxx
GITLAB_GROUP_ID=123
```

- `GITLAB_URL` — internal Docker network URL (used by backend to call GitLab API)
- `GITLAB_PUBLIC_URL` — user-facing URL (used for clone URLs, web links shown in UI)
- `GITLAB_SYNC_TOKEN` — plms-service personal access token (api scope only, 90-day max expiry)
- `GITLAB_GROUP_ID` — numeric ID of the top-level `plms` group

Restart the backend to pick up the new env vars:

```bash
cd database
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml restart backend
```

### What the Bootstrap Does

1. Creates a dedicated service account `plms-service` (admin, skip confirmation, random password, never a human login).
2. Creates a personal access token for `plms-service` with `api` scope only (no `sudo`), 90-day max expiry.
3. Creates the top-level group `plms` (private visibility).
4. Disables public sign-up on GitLab.
5. Requires admin approval for any other sign-up (defense in depth; PLMS provisions accounts via API).

### Management Commands

After configuring the backend, provision GitLab accounts for all active PLMS users:

```bash
# Dry run (shows what would be created)
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml exec backend python manage.py sync_gitlab_users --dry-run

# Actually create accounts
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml exec backend python manage.py sync_gitlab_users
```

Then provision repositories for existing projects:

```bash
docker compose -f docker-compose.yml -f docker-compose.gitlab.yml exec backend python manage.py provision_repos
```

Both commands are idempotent and safe to re-run.

### Break-Glass Admin Recovery

If OIDC SSO is broken and you cannot log in to GitLab:

```bash
# Access GitLab Rails console
docker compose -f docker-compose.yml -f database/docker-compose.gitlab.yml exec -T gitlab gitlab-rails console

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
