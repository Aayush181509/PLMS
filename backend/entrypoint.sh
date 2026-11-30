#!/usr/bin/env bash
set -e

echo "==> Running Django migrations..."
python manage.py migrate --noinput

# Seed admin@plms.edu / faculty@plms.edu only when a password is provided.
if [ -n "${SEED_ACCOUNTS_PASSWORD:-}" ]; then
    echo "==> Seeding accounts (idempotent)..."
    python manage.py seed_accounts --password "${SEED_ACCOUNTS_PASSWORD}"
else
    echo "==> SEED_ACCOUNTS_PASSWORD not set — skipping account seeding."
fi

if [ "${APP_ENV:-dev}" = "prod" ]; then
    echo "==> Starting gunicorn (${GUNICORN_WORKERS:-3} workers)..."
    # Rate-limit counters live in Redis, so multiple workers share them.
    exec gunicorn config.wsgi:application \
        --bind 0.0.0.0:8000 \
        --workers "${GUNICORN_WORKERS:-3}" \
        --access-logfile -
else
    echo "==> Starting Django dev server..."
    exec python manage.py runserver 0.0.0.0:8000
fi
