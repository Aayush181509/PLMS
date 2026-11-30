# PLMS — Run Locally & Deploy to a Server

A step-by-step walkthrough from `git clone` to a running deployment.

- **Part A** — run on your own machine with Docker (recommended)
- **Part B** — run on your machine without Docker (optional)
- **Part C** — deploy to a server behind the server's existing nginx
- **Part D** — day-to-day operations (updates, backups, logs)
- **Part E** — troubleshooting

> GitLab integration is currently **disabled** (keep `GITLAB_SYNC_TOKEN` empty).
> Projects are created without repositories. GitLab will get its own guide.

---

## How it fits together

There is **one** `docker-compose.yml` and **one** settings file, `.env`, at the repo root.
`COMPOSE_PROFILES` in `.env` selects the mode:

| | `COMPOSE_PROFILES=dev` | `COMPOSE_PROFILES=prod` |
|---|---|---|
| Backend | Django dev server, live code reload | gunicorn |
| Frontend | Vite dev server, live reload | built static files (`serve`) |
| Open in browser | http://localhost:5173 | your domain, via the server's nginx |
| Containers | `plms-db`, `plms-redis`, `plms-backend`, `plms-frontend` | same names |
| Data volumes | `plms_pgdata` (database), `plms_media` (uploads) | same |

Ports are published on `127.0.0.1` only (backend `8000`, frontend `5173` in dev /
`3000` in prod), so nothing is reachable from outside the machine except through nginx.

The browser always talks to one address: `/api/...` requests go to the backend
(through the Vite dev server in dev, through your nginx in prod), everything else
to the frontend. That keeps login cookies simple — no CORS, no special host names.

```
dev:   browser ─► localhost:5173 (Vite) ─┬─ /api ─► backend:8000 ─► db, redis
                                         └─ app

prod:  browser ─► server nginx (80/443) ─┬─ /api ─► 127.0.0.1:8000 (backend) ─► db, redis
                                         └─ /    ─► 127.0.0.1:3000 (frontend)
```

---

## Part A — Run locally with Docker

### A1. Install prerequisites

- [Git](https://git-scm.com/)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Mac/Windows) or Docker Engine + Compose plugin (Linux)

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

> If the fixes are still on a branch (not merged into `main` yet):
> `git switch fix/non-gitlab-issues`

### A3. Create `.env`

```bash
cp .env.example .env
```

The defaults are ready for local development. Only change these if you like:

- `DJANGO_SECRET_KEY`, `JWT_SECRET` — any random strings locally
- `RESEND_API_KEY` — leave empty; emails (invite / reset links) are then printed
  to the backend log
- `SEED_ACCOUNTS_PASSWORD` — password of the two built-in test accounts
  (default `ChangeMe#123`)

### A4. Start

```bash
docker compose up -d --build
```

The first build takes a few minutes. On startup the backend runs database
migrations and creates the test accounts. Follow it with:

```bash
docker compose logs -f backend-dev
```

When you see `Starting Django dev server...`, press `Ctrl+C`.

### A5. Open the app

Open **http://localhost:5173** and log in:

| Email | Role | Password |
|---|---|---|
| `admin@plms.edu` | Super admin | `SEED_ACCOUNTS_PASSWORD` |
| `faculty@plms.edu` | Faculty | `SEED_ACCOUNTS_PASSWORD` |

Quick health check from a terminal: `curl http://localhost:5173/api/health` → `{"status": "ok"}`.

Invite links (when no `RESEND_API_KEY` is set) appear in the log:

```bash
docker compose logs backend-dev | grep set-password
```

### A6. Load the Kings College Project Mentorship data (optional)

Put the cohort workbook in the repository's `seed/` folder (git-ignored — never
commit it). In dev that folder is available inside the backend at `/seed`.

```bash
docker compose exec backend-dev python manage.py seed_mentorship \
  "/seed/Cohort 6 Coaching Session (Cohort 5).xlsx" --password 'ChangeMe#123'
```

Add `--dry-run` to preview, and `--first-session YYYY-MM-DD` to set the date of the
first coaching session (default: 4 weeks ago, then weekly). The password must be
at least 12 characters.

This creates the **Kings College** organization, the **Project Mentorship** classroom
(Tech department, BSIT & BSCS), mentors, one project per team with its members, and
each coaching session as a completed meeting with notes and feedback. Re-running
updates instead of duplicating.

| Account | Email |
|---|---|
| Organization | `kings@kings.edu.np` |
| Faculty (classroom owner) | `faculty.tech@kings.edu.np` |
| Students and mentors | `firstname.lastname@kings.edu.np` (e.g. `anubhav.acharya@kings.edu.np`) |

Emails are generated and phone numbers are not imported.

### A7. Stop / restart / reset

```bash
docker compose stop          # stop, keep data
docker compose start         # start again
docker compose down          # remove containers, keep data volumes
docker compose down -v       # ⚠️ also deletes the database and uploads
```

### A8. Run the backend tests (optional)

```bash
docker compose exec backend-dev python manage.py test apps.auth apps.core apps.oidc apps.admin_panel
```

> Known issue: `test_backfill_handles_gitlab_error_gracefully` (GitLab area) never
> finishes. If the run hangs there, press `Ctrl+C` and leave that module out.

---

## Part B — Run locally without Docker (optional)

Only if you cannot use Docker.

1. Install Python 3.11, Node.js 20+, PostgreSQL 16 and Redis (Redis is optional in
   dev — without `REDIS_URL` an in-memory cache is used).
2. Create the database:
   ```sql
   CREATE USER plms WITH PASSWORD 'plms';
   CREATE DATABASE plms OWNER plms;
   ```
3. `cp .env.example .env` and add one line: `DB_HOST=localhost`
   (the backend reads the root `.env` too).
4. Backend:
   ```bash
   cd backend
   python3.11 -m venv venv && source venv/bin/activate
   pip install -r requirements.txt
   python manage.py migrate
   python manage.py seed_accounts --password 'ChangeMe#123'
   python manage.py runserver 0.0.0.0:8000
   ```
5. Frontend (new terminal):
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
6. Open http://localhost:5173 (Vite forwards `/api` to `localhost:8000`).

---

## Part C — Deploy to a server (behind the server's nginx)

The server's own nginx stays in charge of ports 80/443 and TLS. PLMS runs in
Docker and listens on `127.0.0.1:8000` (API) and `127.0.0.1:3000` (web app);
nginx forwards to those two ports.

### C1. Requirements

- Linux server with nginx already installed, `sudo` access
- A domain or sub-domain pointing at the server (e.g. `plms.your-domain.com`)
- Ports 8000 and 3000 free on the server (or pick others in `.env`)

### C2. Install Docker (skip if present)

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
# log out and back in, then:
docker --version && docker compose version
```

### C3. Clone

The repository is private: add the server's SSH key as a **deploy key**
(GitHub → repo → Settings → Deploy keys), then clone.

```bash
ssh-keygen -t ed25519 -C "plms-server"   # Enter for defaults
cat ~/.ssh/id_ed25519.pub                 # paste into GitHub → Deploy keys

git clone git@github.com:Aayush181509/PLMS.git
cd PLMS
# git switch fix/non-gitlab-issues        # only if not merged yet
```

### C4. Configure `.env`

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

Set these (example domain `plms.your-domain.com` with HTTPS):

```env
COMPOSE_PROFILES=prod
DJANGO_DEBUG=False
BACKEND_PORT=8000
FRONTEND_PORT=3000

DJANGO_SECRET_KEY=<random>
JWT_SECRET=<random, at least 32 characters>

FRONTEND_URL=https://plms.your-domain.com
ALLOWED_HOSTS=plms.your-domain.com,localhost,127.0.0.1,backend
CSRF_TRUSTED_ORIGINS=https://plms.your-domain.com
ALLOWED_ORIGINS=https://plms.your-domain.com
COOKIE_SECURE=True
TRUSTED_PROXIES=172.30.250.1

DB_PASSWORD=<strong password>
SEED_ACCOUNTS_PASSWORD=<initial admin password>

RESEND_API_KEY=<key, or empty>
DEFAULT_FROM_EMAIL=PLMS <noreply@your-verified-domain>
```

Generate random values with `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.

- Without HTTPS yet, use `http://...` in the three URL settings and `COOKIE_SECURE=False`.
- `FRONTEND_URL` is used in invite / password-reset email links.
- `TRUSTED_PROXIES=172.30.250.1` is the address nginx appears from (the fixed
  docker network gateway), so login rate limits apply per real visitor instead of
  to everyone at once.
- Avoid `$` in values — docker compose would treat it as a variable.

### C5. Start

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8000/api/health    # {"status": "ok"}
curl -I http://127.0.0.1:3000            # HTTP/1.1 200 OK
```

### C6. Point nginx at it

```bash
sudo cp deploy/nginx-plms.conf.example /etc/nginx/sites-available/plms
sudo nano /etc/nginx/sites-available/plms      # set server_name
sudo ln -s /etc/nginx/sites-available/plms /etc/nginx/sites-enabled/plms
sudo nginx -t && sudo systemctl reload nginx
```

HTTPS (Let's Encrypt): `sudo certbot --nginx -d plms.your-domain.com`

The config sends `/api/` to `127.0.0.1:8000` and everything else to
`127.0.0.1:3000`. If your nginx uses `conf.d/` instead of `sites-available/`, put
the `server { ... }` block there.

### C7. First login

Open `https://plms.your-domain.com`, log in as `admin@plms.edu` with
`SEED_ACCOUNTS_PASSWORD`, and **change the password immediately**
(Settings → Change password).

Optional — load the mentorship data on the server:

```bash
docker cp "seed/Cohort 6 Coaching Session (Cohort 5).xlsx" plms-backend:/tmp/cohort.xlsx
docker compose exec backend python manage.py seed_mentorship /tmp/cohort.xlsx --password '<strong-password>'
docker compose exec backend rm /tmp/cohort.xlsx
```

---

## Part D — Operations

Run from the `PLMS` folder on the server.

### Deploy an update

```bash
git pull
docker compose up -d --build
```

Database migrations run automatically on backend start.

### Logs

```bash
docker compose logs -f backend
docker compose logs -f frontend
```

### Restart / stop

```bash
docker compose restart backend
docker compose down          # data volumes are kept
```

### Back up the database

```bash
mkdir -p ~/backups
docker exec plms-db pg_dump -U plms plms | gzip > ~/backups/plms-$(date +%F).sql.gz
```

Daily at 02:00 (`crontab -e`):

```cron
0 2 * * * docker exec plms-db pg_dump -U plms plms | gzip > $HOME/backups/plms-$(date +\%F).sql.gz
```

### Restore

⚠️ Overwrites current data.

```bash
gunzip -c ~/backups/plms-YYYY-MM-DD.sql.gz | docker exec -i plms-db psql -U plms plms
```

### Back up uploaded files

```bash
docker run --rm -v plms_media:/data -v ~/backups:/backup alpine \
  tar czf /backup/media-$(date +%F).tgz -C /data .
```

---

## Part E — Troubleshooting

| Symptom | Fix |
|---|---|
| Login fails with "CSRF verification failed" (403) | `CSRF_TRUSTED_ORIGINS` must exactly match the browser address (`https://` + domain). Restart: `docker compose up -d`. |
| Logged out after every refresh | `COOKIE_SECURE=True` on a plain-HTTP site. Use `False` until HTTPS is set up. |
| Backend exits: `REDIS_URL must be set` | Run through docker compose (it starts Redis and sets `REDIS_URL`). |
| Backend exits: `JWT_SECRET must be set ... at least 32 bytes` | Use a longer `JWT_SECRET`. |
| `DisallowedHost` / 400 Bad Request | Add the domain to `ALLOWED_HOSTS`. |
| nginx 502 Bad Gateway | Containers not running (`docker compose ps`) or `BACKEND_PORT` / `FRONTEND_PORT` differ from the nginx config. |
| Everyone hits "Rate limit exceeded" | Set `TRUSTED_PROXIES` to the address in `docker compose logs backend` access lines (normally `172.30.250.1`). |
| `Pool overlaps with other one on this host` | Change `DOCKER_SUBNET` in `.env` (and `TRUSTED_PROXIES` to its `.1` address). |
| `Bind for 127.0.0.1:8000 failed: port is already allocated` | Another service uses the port; set `BACKEND_PORT` / `FRONTEND_PORT` and update nginx. |
| Invite email not received | No `RESEND_API_KEY` → link is in the backend log. With a key, the sender domain must be verified in Resend. |
| Switched dev ↔ prod and get "container name already in use" | `docker compose --profile dev --profile prod down`, then `docker compose up -d`. |
