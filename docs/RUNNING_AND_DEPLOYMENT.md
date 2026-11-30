# PLMS — Run Locally & Deploy to a Server

A step-by-step walkthrough from `git clone` to a running deployment.

- **Part A** — run on your own machine with Docker (recommended)
- **Part B** — run on your machine without Docker (optional)
- **Part C** — deploy to the server (https://module.kingscollege.edu.np) behind its nginx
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
| Open in browser | http://localhost:5173 | https://module.kingscollege.edu.np (server nginx) |
| Containers | `plms-db`, `plms-redis`, `plms-backend`, `plms-frontend` | same names |
| Data volumes | `plms_pgdata` (database), `plms_media` (uploads) | same |

Ports are published on `127.0.0.1` only — dev: backend `8000`, frontend `5173`;
server: backend `8005`, frontend `3005` — so nothing is reachable from outside the machine except through nginx.

The browser always talks to one address: `/api/...` requests go to the backend
(through the Vite dev server in dev, through your nginx in prod), everything else
to the frontend. That keeps login cookies simple — no CORS, no special host names.

```
dev:   browser ─► localhost:5173 (Vite) ─┬─ /api ─► backend:8000 ─► db, redis
                                         └─ app

prod:  browser ─► Cloudflare ─► module.kingscollege.edu.np nginx (443) ─┬─ /api ─► 127.0.0.1:8005 (backend) ─► db, redis
                                             └─ /    ─► 127.0.0.1:3005 (frontend)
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

## Part C — Deploy to the server (https://module.kingscollege.edu.np)

The server's own nginx keeps ports 80/443 and the TLS certificate. PLMS runs in Docker and listens only on
`127.0.0.1:8005` (API) and `127.0.0.1:3005` (web app); nginx forwards to them.

```
browser ─► Cloudflare ─► https://module.kingscollege.edu.np (server nginx :443) ─┬─ /api/ ─► 127.0.0.1:8005  plms-backend ─► plms-db, plms-redis
                                                          └─ /     ─► 127.0.0.1:3005  plms-frontend
```

### C1. Requirements

- Ubuntu/Debian server at `103.235.196.92` with nginx installed, `sudo` access
- DNS: `module.kingscollege.edu.np` → `103.235.196.92` via Cloudflare (see C7)
- Ports 80 and 443 reachable from the internet (Cloudflare connects to them)
- Ports 8005 and 3005 free on the server — check with
  `sudo ss -ltnp | grep -E ':(8005|3005)\b'` (if taken, change `BACKEND_PORT` /
  `FRONTEND_PORT` in `.env` and the two `proxy_pass` lines in the nginx file)

### C2. Install Docker (skip if present)

```bash
ssh <user>@103.235.196.92
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit                                   # log out and back in
ssh <user>@103.235.196.92
docker --version && docker compose version
```

### C3. Clone

The repository is private: add the server's SSH key as a **deploy key**
(GitHub → repo → Settings → Deploy keys → Add, read-only), then clone.

```bash
ssh-keygen -t ed25519 -C "plms-server"   # Enter for defaults
cat ~/.ssh/id_ed25519.pub                 # paste into GitHub → Deploy keys

git clone git@github.com:Aayush181509/PLMS.git ~/PLMS
cd ~/PLMS
```

### C4. Put the production `.env` on the server

A ready-made production config for this server lives on the developer machine at
`deploy/server.env` (git-ignored, contains generated secrets). Copy it **from your
own machine**:

```bash
scp deploy/server.env <user>@103.235.196.92:~/PLMS/.env
ssh <user>@103.235.196.92 'chmod 600 ~/PLMS/.env'
```

It already contains:

```env
COMPOSE_PROFILES=prod
DJANGO_DEBUG=False
BACKEND_PORT=8005
FRONTEND_PORT=3005
FRONTEND_URL=https://module.kingscollege.edu.np
ALLOWED_HOSTS=module.kingscollege.edu.np,localhost,127.0.0.1,backend
CSRF_TRUSTED_ORIGINS=https://module.kingscollege.edu.np
ALLOWED_ORIGINS=https://module.kingscollege.edu.np
COOKIE_SECURE=True
TRUSTED_PROXIES=172.30.250.1
# + generated DJANGO_SECRET_KEY, JWT_SECRET, DB_PASSWORD, SEED_ACCOUNTS_PASSWORD
# + RESEND_API_KEY / DEFAULT_FROM_EMAIL
```

No `deploy/server.env`? Create `.env` from the template on the server and fill in
the values above plus your own secrets:

```bash
cp .env.example .env && chmod 600 .env && nano .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # for each secret
```

> Keep `DB_PASSWORD` unchanged after the first start — the database is initialised
> with it. Avoid `$` in any value.

### C5. Moving from the old deployment (only if it is running)

An earlier version ran as the `plms-prod` stack (nginx container on port 3050,
database volume `plms-prod_plms_pg_data_prod`). Check:

```bash
docker ps --format '{{.Names}}' | grep -- -prod
```

If you see `plms-db-prod` etc. and want to keep its data:

```bash
# 1. dump the old database (it is still running)
mkdir -p ~/backups
docker exec plms-db-prod pg_dump -U <old DB_USER> <old DB_NAME> > ~/backups/plms-old.sql

# 2. stop the old stack (data volumes stay on disk)
docker stop plms-nginx-prod plms-backend-prod plms-db-prod
docker rm   plms-nginx-prod plms-backend-prod plms-db-prod
```

Restore the dump after step C6 (see "Restore" in Part D, using `plms-old.sql`).
Remove the old volumes only once the new site is confirmed working:
`docker volume rm plms-prod_plms_pg_data_prod plms-prod_plms_media_prod`.

### C6. Start

```bash
cd ~/PLMS
docker compose up -d --build
docker compose ps                         # plms-db, plms-redis, plms-backend, plms-frontend all Up
curl http://127.0.0.1:8005/api/health     # {"status": "ok"}
curl -I http://127.0.0.1:3005             # HTTP/1.1 200 OK
```

### C7. Cloudflare, certificate and nginx

`module.kingscollege.edu.np` is served through **Cloudflare** (proxied). Visitors connect to
Cloudflare over HTTPS, and Cloudflare connects to this server. Do these once in the
Cloudflare dashboard for `kingscollege.edu.np` (or ask whoever manages it):

1. **DNS** → `A` record `module` → `103.235.196.92`, proxy status **Proxied** (orange cloud).
2. **SSL/TLS → Overview** → encryption mode **Full (strict)**.
   (Not "Flexible" — that causes an endless redirect loop.)
3. **SSL/TLS → Origin Server → Create Certificate** → RSA, hostname
   `module.kingscollege.edu.np`, 15 years. Copy both blocks it shows.

On the server, save the certificate and key, then install the nginx site:

```bash
sudo mkdir -p /etc/ssl/cloudflare
sudo nano /etc/ssl/cloudflare/module.kingscollege.edu.np.pem      # paste "Origin Certificate"
sudo nano /etc/ssl/cloudflare/module.kingscollege.edu.np.key      # paste "Private Key"
sudo chmod 600 /etc/ssl/cloudflare/module.kingscollege.edu.np.key

sudo cp deploy/nginx-plms.conf.example /etc/nginx/sites-available/plms
sudo ln -s /etc/nginx/sites-available/plms /etc/nginx/sites-enabled/plms
sudo nginx -t && sudo systemctl reload nginx
curl https://module.kingscollege.edu.np/api/health          # {"status": "ok"}
```

The site file redirects HTTP to HTTPS, terminates TLS with the origin certificate,
and restores each visitor's real IP from Cloudflare's `CF-Connecting-IP` header
(login rate limits are per IP).

> **Not using Cloudflare's proxy** (grey cloud / DNS only)? Remove the
> `ssl_certificate` lines and the `set_real_ip_from` / `real_ip_header` block from
> the site file, and get a Let's Encrypt certificate instead:
> `sudo apt install -y certbot python3-certbot-nginx && sudo certbot --nginx -d module.kingscollege.edu.np --redirect`

If your nginx uses `/etc/nginx/conf.d/` instead, copy the file there as `plms.conf`.
If another `server` block already uses `server_name module.kingscollege.edu.np`, merge the
`location` blocks into it instead.

Firewall (if `ufw` is enabled): `sudo ufw allow 'Nginx Full'` (80 + 443). Ports
8005/3005 need **no** firewall rule — they only listen on 127.0.0.1.

**HTTPS must work before logging in** — `.env` sets `COOKIE_SECURE=True`, so the
login cookie is only sent over `https://`.

### C8. First login

Open **https://module.kingscollege.edu.np**, log in as `admin@plms.edu` with the
`SEED_ACCOUNTS_PASSWORD` from `.env` (`grep SEED_ACCOUNTS_PASSWORD ~/PLMS/.env`),
then **change the password** (Settings → Change password).

Optional — load the Kings College mentorship data:

```bash
# from your machine
scp "seed/Cohort 6 Coaching Session (Cohort 5).xlsx" <user>@103.235.196.92:/tmp/cohort.xlsx
# on the server
docker cp /tmp/cohort.xlsx plms-backend:/tmp/cohort.xlsx
docker compose exec backend python manage.py seed_mentorship /tmp/cohort.xlsx --password '<strong-password>'
docker compose exec backend rm /tmp/cohort.xlsx && rm /tmp/cohort.xlsx
```

### C9. Changing the domain later

1. Point the new name's DNS `A` record at `103.235.196.92`.
2. Create a Cloudflare origin certificate for the new name (C7), update
   `server_name` and the `ssl_certificate` paths in `/etc/nginx/sites-available/plms`,
   and reload nginx.
3. In `.env` update `FRONTEND_URL`, `CSRF_TRUSTED_ORIGINS`, `ALLOWED_ORIGINS`
   (`https://<new-domain>`) and `ALLOWED_HOSTS`, then `docker compose up -d`.

---

## Part D — Operations

Run from `~/PLMS` on the server.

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
| Login fails with "CSRF verification failed" (403) | `CSRF_TRUSTED_ORIGINS` must exactly match the browser address (`https://module.kingscollege.edu.np`, no trailing slash). Then `docker compose up -d`. |
| Login works but you're logged out on refresh / login silently fails | Site opened over `http://` while `COOKIE_SECURE=True`. Finish the HTTPS setup (C7) and use `https://`. |
| Backend exits: `REDIS_URL must be set` | Run through docker compose (it starts Redis and sets `REDIS_URL`). |
| Backend exits: `JWT_SECRET must be set ... at least 32 bytes` | Use a longer `JWT_SECRET`. |
| `DisallowedHost` / 400 Bad Request | The address in the browser must be listed in `ALLOWED_HOSTS` (`module.kingscollege.edu.np`). |
| Browser shows the nginx welcome page or another site | The PLMS site isn't enabled or another `server` block wins — check `sudo nginx -T \| grep server_name` (C7). |
| Cloudflare error 521 / 522 | Cloudflare can't reach the server: nginx not running, site not enabled, or ports 80/443 blocked by the firewall. |
| Cloudflare error 525 / 526 | TLS problem between Cloudflare and nginx: origin certificate missing/wrong, or SSL mode isn't "Full (strict)". |
| "Too many redirects" | Cloudflare SSL mode is "Flexible" — set it to "Full (strict)". |
| Cloudflare 502 | nginx is up but PLMS containers aren't — `docker compose ps`, `docker compose logs backend`. |
| nginx 502 Bad Gateway | Containers not running (`docker compose ps`) or `BACKEND_PORT` / `FRONTEND_PORT` differ from the nginx config. |
| Everyone hits "Rate limit exceeded" | Set `TRUSTED_PROXIES` to the address in `docker compose logs backend` access lines (normally `172.30.250.1`). |
| `Pool overlaps with other one on this host` | Change `DOCKER_SUBNET` in `.env` (and `TRUSTED_PROXIES` to its `.1` address). |
| `Bind for 127.0.0.1:8005 failed: port is already allocated` | Another service uses the port; set `BACKEND_PORT` / `FRONTEND_PORT` and update nginx. |
| Invite email not received | No `RESEND_API_KEY` → link is in the backend log. With a key, the sender domain must be verified in Resend. |
| Switched dev ↔ prod and get "container name already in use" | `docker compose --profile dev --profile prod down`, then `docker compose up -d`. |
