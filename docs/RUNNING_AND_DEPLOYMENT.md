# PLMS — Run Locally & Deploy to a Server

A step-by-step walkthrough from `git clone` to a running deployment.

- **Part A** — run on your own machine with Docker (recommended)
- **Part B** — run on your machine without Docker (optional)
- **Part C** — deploy to a Linux server with Docker
- **Part D** — day-to-day operations (updates, backups, logs)
- **Part E** — troubleshooting

> GitLab integration is currently **disabled** (leave `GITLAB_SYNC_TOKEN` empty).
> Projects are created without repositories. GitLab setup will get its own guide.

---

## What you get

| Part | Local (Part A) | Server (Part C) |
|---|---|---|
| Compose file | `docker-compose.yml` | `docker-compose.prod.yml` |
| Frontend | Vite dev server, hot reload, port 5173 | Built static files served by nginx |
| Backend | Django dev server, port 8000 | gunicorn, not exposed directly |
| Entry URL | http://pmls.localtest.me:5173 | `http://<server>:3050` |
| Env file | `backend/.env` | `backend/.env.prod` |

---

## Part A — Run locally with Docker

### A1. Install prerequisites

- [Git](https://git-scm.com/)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Mac/Windows) or Docker Engine + Compose plugin (Linux)

Check:

```bash
git --version
docker --version
docker compose version
```

### A2. Clone the repository

```bash
git clone git@github.com:Aayush181509/PLMS.git
cd PLMS
```

> If the fixes are still on a branch (not yet merged into `main`), switch to it:
> `git switch fix/non-gitlab-issues`

### A3. Create the backend environment file

```bash
cp backend/.env.example backend/.env
```

Open `backend/.env` and set at least these values:

```env
DJANGO_DEBUG=True
DJANGO_SECRET_KEY=any-long-random-string
JWT_SECRET=any-long-random-string-at-least-32-characters

DB_NAME=plms
DB_USER=plms
DB_PASSWORD=plms
DB_HOST=db            # "db" is the database container's name — not "localhost"

FRONTEND_URL=http://pmls.localtest.me:5173

# Optional. Without it, emails (invite / password-reset links) are printed
# to the backend log instead of being sent.
RESEND_API_KEY=

# Keep GitLab off for now.
GITLAB_SYNC_TOKEN=

# Password for the seeded test accounts (default: ChangeMe#123)
SEED_ACCOUNTS_PASSWORD=ChangeMe#123
```

> `docker-compose.yml` already sets `DB_PASSWORD` for the database container to
> `plms`. Keep `DB_PASSWORD=plms` locally, or change both places together.

Generate random secrets with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

### A4. Start the stack

From the repository root:

```bash
docker compose up -d --build
```

The first build takes a few minutes. On startup the backend automatically:

1. runs database migrations, and
2. creates two test accounts (skipped if they already exist).

Watch progress:

```bash
docker compose logs -f backend
```

Wait for `Starting Django dev server...`, then press `Ctrl+C` to stop following logs.

### A5. Check it is running

```bash
curl http://localhost:8000/api/health
# {"status": "ok"}
```

### A6. Open the app

Open **http://pmls.localtest.me:5173** in your browser.

> **Use `pmls.localtest.me`, not `localhost`.** The frontend calls the API at
> `pmls.localtest.me:8000`. Login cookies only work when the page and the API use
> the same host name. `localtest.me` is a public DNS name that always points to
> `127.0.0.1`. If you are offline, add this line to `/etc/hosts`:
> `127.0.0.1 pmls.localtest.me`

### A7. Log in

| Email | Role | Password |
|---|---|---|
| `admin@plms.edu` | Super admin | value of `SEED_ACCOUNTS_PASSWORD` |
| `faculty@plms.edu` | Faculty | value of `SEED_ACCOUNTS_PASSWORD` |

Typical first steps as admin: **Organizations → create an organization**, then
**All Users → add faculty / mentors / students** to that organization.

When you invite someone without setting a password and no `RESEND_API_KEY` is set,
the invite link appears in the backend log:

```bash
docker compose logs backend | grep set-password
```

### A7b. Load the Kings College Project Mentorship data (optional)

Put the cohort workbook in the repository's `seed/` folder (git-ignored; never
commit it). The dev stack mounts that folder at `/seed` in the backend container.

```bash
docker compose exec backend python manage.py seed_mentorship \
  "/seed/Cohort 6 Coaching Session (Cohort 5).xlsx" --password 'ChangeMe#123'
```

Add `--dry-run` to preview, and `--first-session YYYY-MM-DD` to set the date of the
first coaching session (default: 4 weeks ago, then weekly).

This creates the **Kings College** organization and the **Project Mentorship** classroom
(Tech department, BSIT & BSCS). It also creates the mentors, one project per team with its
members, and each coaching session as a completed meeting with notes and feedback.
Re-running it updates the records instead of duplicating them.

Logins (all use the `--password` value):

| Account | Email |
|---|---|
| Organization | `kings@kings.edu.np` |
| Faculty (classroom owner) | `faculty.tech@kings.edu.np` |
| Students and mentors | `firstname.lastname@kings.edu.np` (e.g. `anubhav.acharya@kings.edu.np`) |

Emails are generated and phone numbers are not imported.

On the server, copy the workbook into the backend container first:

```bash
docker cp "seed/Cohort 6 Coaching Session (Cohort 5).xlsx" plms-backend-prod:/tmp/cohort.xlsx
docker exec plms-backend-prod python manage.py seed_mentorship /tmp/cohort.xlsx --password '<strong-password>'
docker exec plms-backend-prod rm /tmp/cohort.xlsx
```

### A8. Stop / restart / reset

```bash
docker compose stop            # stop containers, keep data
docker compose start           # start again
docker compose down            # remove containers, keep database volume
docker compose down -v         # ⚠️ also deletes the local database (all data)
```

### A9. Run the backend tests (optional)

```bash
docker compose exec backend python manage.py test apps.auth apps.core apps.oidc apps.admin_panel
```

> Known issue: `test_backfill_handles_gitlab_error_gracefully` (GitLab area) never
> finishes. If the run hangs there, press `Ctrl+C` and exclude that module.

---

## Part B — Run locally without Docker (optional)

Use this only if you cannot use Docker.

### B1. Prerequisites

- Python 3.11
- Node.js 20+
- PostgreSQL 16 running locally, with a database and user:

```sql
CREATE USER plms WITH PASSWORD 'plms';
CREATE DATABASE plms OWNER plms;
```

### B2. Backend

```bash
cd backend
python3.11 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

In `backend/.env` set `DB_HOST=localhost`, `DJANGO_DEBUG=True`,
`COOKIE_SECURE=False`, `FRONTEND_URL=http://localhost:5173` and the secrets from A3.

```bash
python manage.py migrate
python manage.py seed_accounts --password 'ChangeMe#123'
python manage.py runserver 0.0.0.0:8000
```

### B3. Frontend (new terminal)

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** (here both frontend and API run on `localhost`).

---

## Part C — Deploy to a server

Architecture:

```
Browser ──► http://<server>:3050 ──► nginx container
                                      ├── /        → built React app (static files)
                                      └── /api/    → backend container (gunicorn :8000)
                                                       ├── db container (PostgreSQL)
                                                       └── redis container (rate-limit cache)
```

The frontend and API share one origin, so there are no CORS or cookie problems.

### C1. Server requirements

- Linux server (Ubuntu 22.04/24.04 recommended), 2 GB RAM or more
- SSH access with `sudo`
- Port **3050** reachable from the browser (open it in the cloud firewall / security group)

### C2. Install Docker on the server

```bash
ssh <user>@<server-ip>

curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit                       # log out and back in so the group change applies
ssh <user>@<server-ip>

docker --version && docker compose version
```

### C3. Clone the repository on the server

The repository is private, so the server needs read access. Either add the
server's SSH key as a **deploy key** in GitHub (repo → Settings → Deploy keys), or
clone over HTTPS with a personal access token.

```bash
ssh-keygen -t ed25519 -C "plms-server"      # press Enter for defaults
cat ~/.ssh/id_ed25519.pub                    # paste this into GitHub → Deploy keys

git clone git@github.com:Aayush181509/PLMS.git
cd PLMS
# git switch fix/non-gitlab-issues           # only if the fixes are not merged yet
```

### C4. Create the production environment file

```bash
cp backend/.env.prod.example backend/.env.prod
nano backend/.env.prod
```

Replace every `<...>` value. For a server reached at `http://203.0.113.10:3050`:

```env
DJANGO_SECRET_KEY=<random>
DJANGO_DEBUG=False
ALLOWED_HOSTS=203.0.113.10,backend
ALLOWED_ORIGINS=http://203.0.113.10:3050
CSRF_TRUSTED_ORIGINS=http://203.0.113.10:3050
FRONTEND_URL=http://203.0.113.10:3050
COOKIE_SECURE=False

DB_NAME=plms
DB_USER=plms
DB_PASSWORD=<strong-password>
DB_HOST=db

JWT_SECRET=<random, at least 32 characters>
REDIS_URL=redis://redis:6379/0
SEED_ACCOUNTS_PASSWORD=<initial-admin-password>

RESEND_API_KEY=<your Resend key, or empty>
DEFAULT_FROM_EMAIL=PLMS <noreply@your-verified-domain>

GITLAB_SYNC_TOKEN=
```

Generate secrets on the server:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Protect the file:

```bash
chmod 600 backend/.env.prod
```

Notes:

- `DJANGO_DEBUG=False` requires `JWT_SECRET` (≥ 32 characters) and `REDIS_URL`;
  the backend refuses to start otherwise.
- `ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` and `FRONTEND_URL` must exactly match
  the address in the browser bar (scheme, host and port), or login fails with 403.
- `FRONTEND_URL` is used to build invite and password-reset links in emails.
- Resend only sends from a domain you have verified in your Resend account.

### C5. Build and start

```bash
docker compose -f docker-compose.prod.yml --env-file backend/.env.prod up -d --build
```

`--env-file` matters: the database container reads `DB_NAME`, `DB_USER` and
`DB_PASSWORD` from it.

The backend runs migrations and (if `SEED_ACCOUNTS_PASSWORD` is set) creates the
seed accounts on every start; existing accounts are skipped.

### C6. Verify

```bash
docker compose -f docker-compose.prod.yml ps                 # all services "Up"/"healthy"
docker compose -f docker-compose.prod.yml logs --tail 50 backend
curl http://localhost:3050/api/health                         # {"status": "ok"}
```

Then open `http://<server-ip>:3050` and log in as `admin@plms.edu`.

**Immediately change the admin password** (Settings → Change password).

### C7. Lock down the database port

`docker-compose.prod.yml` publishes PostgreSQL on port `5432` to the internet.
Unless you need remote database access, block it in the firewall:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 3050/tcp
sudo ufw enable
```

> Docker-published ports can bypass `ufw`. The reliable fix is to remove the
> `ports: - "5432:5432"` lines from the `db` service in `docker-compose.prod.yml`.

### C8. (Recommended) HTTPS with a domain

Running over plain HTTP sends passwords unencrypted. When you have a domain:

1. Point the domain's DNS `A` record at the server IP.
2. Put a TLS reverse proxy in front of port 3050 (for example Caddy:
   `your.domain { reverse_proxy localhost:3050 }` gives automatic Let's Encrypt
   certificates).
3. Update `backend/.env.prod`:
   ```env
   ALLOWED_HOSTS=your.domain,backend
   ALLOWED_ORIGINS=https://your.domain
   CSRF_TRUSTED_ORIGINS=https://your.domain
   FRONTEND_URL=https://your.domain
   COOKIE_SECURE=True
   ```
4. Apply: `docker compose -f docker-compose.prod.yml --env-file backend/.env.prod up -d`

---

## Part D — Operations

All server commands are run from the `PLMS` directory. Shortcut:

```bash
alias plms='docker compose -f docker-compose.prod.yml --env-file backend/.env.prod'
```

### Deploy an update

```bash
git pull
plms up -d --build
```

Migrations run automatically when the backend starts.

### Logs

```bash
plms logs -f backend
plms logs -f nginx
```

### Restart / stop

```bash
plms restart backend
plms down            # stop everything; data volumes are kept
```

### Back up the database

```bash
mkdir -p ~/backups
docker exec plms-db-prod pg_dump -U plms plms | gzip > ~/backups/plms-$(date +%F).sql.gz
```

Daily backup at 02:00 (`crontab -e`):

```cron
0 2 * * * docker exec plms-db-prod pg_dump -U plms plms | gzip > $HOME/backups/plms-$(date +\%F).sql.gz
```

### Restore a backup

⚠️ This overwrites the current data.

```bash
gunzip -c ~/backups/plms-YYYY-MM-DD.sql.gz | docker exec -i plms-db-prod psql -U plms plms
```

### Uploaded files

Milestone summary uploads live in the `plms_media_prod` Docker volume. Back it up with:

```bash
docker run --rm -v plms-prod_plms_media_prod:/data -v ~/backups:/backup alpine \
  tar czf /backup/media-$(date +%F).tgz -C /data .
```

---

## Part E — Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Login shows "CSRF verification failed" / 403 | Browser address doesn't match `ALLOWED_ORIGINS` / `CSRF_TRUSTED_ORIGINS`. Locally, use `http://pmls.localtest.me:5173`, not `localhost`. |
| Logged out after every page refresh | Refresh cookie rejected: over plain HTTP set `COOKIE_SECURE=False`; locally use `pmls.localtest.me`. |
| Backend container exits: `REDIS_URL must be set` | Add `REDIS_URL=redis://redis:6379/0` to `.env.prod`; make sure the `redis` service is running. |
| Backend exits: `JWT_SECRET must be set ... at least 32 bytes` | Use a longer `JWT_SECRET` in `.env.prod`. |
| `Blocked request. This host is not allowed` (Vite) | Open the app via `pmls.localtest.me:5173` or `localhost:5173` only. |
| `could not translate host name "db"` | Running without Docker: set `DB_HOST=localhost`. |
| Invite email not received | No `RESEND_API_KEY` → link is in the backend log. With a key, the sender domain must be verified in Resend. |
| Many users hit "Rate limit exceeded" at login | Behind nginx every request appears to come from the nginx container, so limits are shared. Set `TRUSTED_PROXIES` to the nginx container IP (`docker inspect plms-nginx-prod`) or raise `RATE_LIMIT_LOGIN_IP`. |
| Port already in use | Another service uses 5432 / 8000 / 5173 / 3050. Stop it or change the left side of the `ports:` mapping. |
