# PLMS — Run Locally & Deploy to a Server

A step-by-step walkthrough from `git clone` to a running deployment.

- **Part A** — run on your own machine with Docker (recommended)
- **Part B** — run on your machine without Docker (optional)
- **Part C** — deploy to the server (https://module.kingscollege.edu.np) behind its nginx
- **Part D** — day-to-day operations (updates, backups, logs)
- **Part E** — troubleshooting
- **Part F** — GitLab: "Sign in with PLMS" and a repository for every project (local + server)

> GitLab is optional. Without it (no `gitlab` in `COMPOSE_PROFILES`, empty
> `GITLAB_SYNC_TOKEN`) PLMS runs normally and projects simply have no repository.
> With it, users sign in to GitLab through PLMS and every project gets its own
> private repository whose members follow PLMS roles — set it up with Part F.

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

Tests never contact a real GitLab (the test runner blocks network calls), so they
are safe to run with GitLab configured.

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
COMPOSE_PROFILES=prod,gitlab      # drop ",gitlab" to run PLMS without GitLab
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
# + the GitLab block (Part F2): OIDC_*, GITLAB_EXTERNAL_URL, GITLAB_SSH_*, GITLAB_ROOT_PASSWORD,
#   GITLAB_URL=http://gitlab, and GITLAB_SYNC_TOKEN / GITLAB_GROUP_ID left empty until
#   the bootstrap script prints them (Part F4)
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

sudo mkdir -p /etc/nginx/snippets
sudo cp deploy/nginx-cloudflare-real-ip.conf.example /etc/nginx/snippets/cloudflare-real-ip.conf
sudo cp deploy/nginx-plms.conf.example /etc/nginx/sites-available/plms
sudo ln -s /etc/nginx/sites-available/plms /etc/nginx/sites-enabled/plms
sudo nginx -t && sudo systemctl reload nginx
curl https://module.kingscollege.edu.np/api/health          # {"status": "ok"}
```

The site file redirects HTTP to HTTPS, terminates TLS with the origin certificate,
restores each visitor's real IP from Cloudflare's `CF-Connecting-IP` header
(login rate limits are per IP), and forwards `/api/` and `/oidc/` (sign-in for
GitLab, Part F) to the backend and everything else to the web app.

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

---

## Part F — GitLab: "Sign in with PLMS" and repositories

GitLab runs as an optional part of the same `docker-compose.yml` (profile `gitlab`,
container `plms-gitlab`). Users never get a GitLab password: GitLab sends them to
PLMS to sign in (PLMS is the OpenID Connect provider) and they land back in GitLab
signed in. In the PLMS app, the sidebar's **Open GitLab** link (every role), the
**GitLab** button on each project card, **Settings → Open GitLab** and a project's
**Repository** tab take users straight there. These links appear only when
`GITLAB_EXTERNAL_URL` is set when the frontend is built (`docker compose up -d --build`).

> The GitLab work is on `main`. On a server that already runs PLMS, update first:
> `cd ~/PLMS && git pull` (see Part D).

**Server rollout, in order** (details below):

1. Cloudflare records `git` (proxied) + `ssh.git` (DNS only) and an origin certificate (F2.1).
2. GitLab settings in `.env` (F2.2), then `docker compose up -d --build`; wait for `plms-gitlab ... (healthy)` (F2.3).
3. nginx site for GitLab + `ufw allow 2222/tcp` (F2.4–F2.5); check https://git.kingscollege.edu.np signs in through PLMS (F2.6).
4. Run the bootstrap script, put `GITLAB_URL`, `GITLAB_SYNC_TOKEN`, `GITLAB_GROUP_ID` in `.env`, `docker compose up -d backend` (F4.1–F4.3).
5. `docker compose exec backend python manage.py gitlab_sync` once, then add the cron line (F4.3–F4.4).

```
browser ─► GitLab ─► PLMS /oidc/authorize ─► (PLMS login if needed) ─► back to GitLab, signed in
GitLab ─► http://backend:8000/oidc/token|userinfo|jwks   (server-to-server, inside docker)
```

Only the `root` account has a GitLab password, for emergencies:
`<gitlab-url>/users/sign_in?auto_sign_in=false`.

### F1. Locally

1. In `.env`:
   ```env
   COMPOSE_PROFILES=dev,gitlab
   OIDC_ISSUER_URL=http://localhost:5173
   GITLAB_EXTERNAL_URL=http://localhost:8929
   OIDC_CLIENT_SECRET=<random>          # python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   GITLAB_ROOT_PASSWORD=<random, 16+ characters>
   ```
2. Start: `docker compose up -d --build`. GitLab's first start takes 3–5 minutes;
   wait until `docker compose ps` shows `plms-gitlab ... (healthy)`. The backend log
   shows `Created OIDC client: GitLab (gitlab)`.
3. Turn off GitLab self-registration (once; the F4 bootstrap script also does this):
   ```bash
   docker compose exec gitlab gitlab-rails runner "ApplicationSetting.current.update!(signup_enabled: false)"
   ```
4. Open http://localhost:8929 → you are sent to the PLMS login → after logging in you
   are back in GitLab, signed in. If you are already logged in to PLMS, it happens
   without the login form.

GitLab needs about 4 GB of memory — give Docker Desktop at least 8 GB.

### F2. On the server (https://git.kingscollege.edu.np)

1. **Cloudflare** (kingscollege.edu.np):
   - DNS `A` record `git` → `103.235.196.92`, **Proxied**.
   - DNS `A` record `ssh.git` → `103.235.196.92`, **DNS only** (grey cloud) — Git over
     SSH can't pass through Cloudflare's proxy.
   - SSL/TLS → Origin Server → create a certificate for `git.kingscollege.edu.np`
     (or one certificate for both hostnames) and save it as
     `/etc/ssl/cloudflare/git.kingscollege.edu.np.pem` / `.key` (key `chmod 600`).
2. **`.env`** — the prepared `deploy/server.env` already contains these
   (`scp deploy/server.env <user>@103.235.196.92:~/PLMS/.env`):
   ```env
   COMPOSE_PROFILES=prod,gitlab
   OIDC_ISSUER_URL=https://module.kingscollege.edu.np
   OIDC_CLIENT_ID=gitlab
   OIDC_CLIENT_SECRET=<random>
   GITLAB_EXTERNAL_URL=https://git.kingscollege.edu.np
   GITLAB_HTTP_PORT=8929
   GITLAB_SSH_HOST=ssh.git.kingscollege.edu.np
   GITLAB_SSH_PORT=2222
   GITLAB_ROOT_PASSWORD=<random, 16+ characters>
   ```
3. **Start**: `docker compose up -d --build`, wait for `plms-gitlab ... (healthy)`,
   then disable self-registration (F1 step 3).
4. **nginx**: make sure the PLMS site has the `/oidc/` location (current
   `deploy/nginx-plms.conf.example`), then add the GitLab site:
   ```bash
   sudo cp deploy/nginx-gitlab.conf.example /etc/nginx/sites-available/gitlab
   sudo ln -s /etc/nginx/sites-available/gitlab /etc/nginx/sites-enabled/gitlab
   sudo nginx -t && sudo systemctl reload nginx
   ```
5. **Firewall**: `sudo ufw allow 2222/tcp` (Git over SSH). Port 8929 stays on 127.0.0.1.
6. Open https://git.kingscollege.edu.np → PLMS login → back in GitLab.

Clone URLs: HTTPS `https://git.kingscollege.edu.np/<group>/<repo>.git` (use a personal
access token created in GitLab under *Preferences → Access tokens* as the password;
Cloudflare limits a single HTTPS push to
100 MB on its free plan) or SSH `ssh://git@ssh.git.kingscollege.edu.np:2222/<group>/<repo>.git`.

### F3. Operating GitLab

```bash
docker compose logs -f gitlab                                   # logs
docker compose exec gitlab gitlab-backup create                 # backup (data in plms_gitlab_data)
docker compose exec gitlab cat /etc/gitlab/gitlab-secrets.json  # back this up too — needed to restore
```

Upgrade: change `GITLAB_IMAGE` in `.env` (default `gitlab/gitlab-ce:19.5.9-ce.0`) one
step at a time along GitLab's [upgrade path](https://gitlab-com.gitlab.io/support/toolbox/upgrade-path/),
then `docker compose up -d`. Take a backup first.

| Symptom | Fix |
|---|---|
| GitLab shows "Could not authenticate you from OpenIDConnect" | `OIDC_CLIENT_SECRET` differs between the running backend and GitLab — restart both after changing `.env` (`docker compose up -d`). |
| Sent to PLMS login, but after logging in you stay in PLMS | The PLMS nginx site is missing the `/oidc/` location, or `OIDC_ISSUER_URL` isn't the PLMS address users open. |
| `access_denied: email_verified` | The PLMS account's email isn't verified. Accounts created through invites (or by an admin) are verified; self-registered ones must verify first. |
| `/-/readiness` returns 404 | Expected — GitLab only answers health checks from its monitoring allow-list. Use `docker compose ps` (healthy) instead. |

### F4. Repositories for projects

Every PLMS project gets a private GitLab repository, created automatically with the
project. Members follow PLMS roles — nobody manages GitLab permissions by hand.

Layout: `plms/<organization>/<classroom>-<6 hex>/<project>-<6 hex>`
(projects without a classroom go in `plms/<organization>/no-classroom/`).

| Who in PLMS | GitLab access on the project's repo |
|---|---|
| Classroom faculty, faculty project owner | Maintainer |
| Student | Developer (push) |
| Student with `read` access, or any student when the repo is frozen | Reporter (read only) |
| Student with `none` access | not a member |
| Mentor | Reporter |
| Organization admin (same organization) | Reporter, on every repo of the organization |
| PLMS super admin | Reporter, on every repo |

A person with several roles gets the highest level. Deactivated PLMS accounts lose
all memberships and their GitLab account is blocked; deleting a project removes
everyone from its (archived) repository. No person is a GitLab instance admin; only
`root` (break-glass) and the `plms-bot` service account are, and PLMS never links a
PLMS login to either.

**Setup (once per GitLab):**

1. Create the service account, its token and the `plms` group. The script prints the
   token once:
   ```bash
   docker compose cp deploy/gitlab-bootstrap.rb gitlab:/tmp/plms-bootstrap.rb
   docker compose exec gitlab gitlab-rails runner /tmp/plms-bootstrap.rb
   ```
2. Put the printed values in `.env` (locally and on the server):
   ```env
   GITLAB_URL=http://gitlab
   GITLAB_SYNC_TOKEN=<token printed by the script>
   GITLAB_GROUP_ID=<group id printed by the script>
   ```
   (`GITLAB_GROUP_ID` is informational: repositories are placed by looking up the
   `plms` group by path.)
3. Restart the backend (migrations run automatically on start; `migrate` below is a
   harmless check), then create repositories for existing projects (and accounts for
   existing people) with the first reconcile:
   ```bash
   docker compose up -d backend          # backend-dev locally
   docker compose exec backend python manage.py migrate
   docker compose exec backend python manage.py gitlab_sync
   ```
   It prints `gitlab_sync: repos created=N failed=0 synced=M, users blocked=K`.
   Running it again is safe (`created=0`).
4. On the server, keep it reconciled — it retries failed repositories and blocks
   leavers (`crontab -e`):
   ```cron
   */15 * * * * cd $HOME/PLMS && /usr/bin/env PATH=/usr/local/bin:/usr/bin:/bin docker compose exec -T backend python manage.py gitlab_sync >> $HOME/plms-gitlab-sync.log 2>&1
   ```
   (adjust the path to your checkout; cron's PATH usually does not include docker —
   if `docker` lives elsewhere, run `which docker` and use that directory or the full
   path). Output goes to `~/plms-gitlab-sync.log`.

Changes in PLMS (adding or removing a member, `read`/`none`, freezing, a mentor, a
role, organization or active-state change, deleting a project) reach GitLab within
seconds; the 15-minute `gitlab_sync` is the safety net. If GitLab is down or the token
is empty, PLMS keeps working and the cron run repairs it later. The one exception:
deleting a PLMS user who has a GitLab account answers "GitLab unavailable, try again"
while GitLab is down, because their GitLab account must be blocked first.

**GitLab accounts.** A person gets a GitLab account (signing in through PLMS) once their
PLMS email is verified — invited and admin-created accounts are, self-registered ones
after the verification link. If GitLab already has an account with the same email,
PLMS links it only when it is an ordinary user not linked to another PLMS person;
it never links an admin, a bot or a service account such as `root` or `plms-bot`.
Such a person shows GitLab status `conflict` (`gitlab_last_error` says why); rename or
remove the clashing GitLab account by hand, then run `gitlab_sync`. Email domains
`.invalid`, `.local`, `.localhost` and `.test` cannot be used for PLMS accounts.

**Older installs:** if this GitLab was set up with the old `scripts/gitlab_bootstrap.sh`,
it has a `plms-service` admin account that is no longer used. Block it (or delete it)
as root: Admin → Users → `plms-service` → Block.

**Token renewal (every year, before it expires):** rerun the bootstrap script (step 1),
put the new `GITLAB_SYNC_TOKEN` in `.env`, then `docker compose up -d backend`.

If a project is moved to another classroom, its repository stays in the group it was
created in (access still follows the project's current people).
