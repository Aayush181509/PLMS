#!/usr/bin/env bash
set -e

echo "==> Running Django migrations..."
python manage.py migrate --noinput

# seed_accounts requires --password. In production there is no safe default,
# so seeding only runs when SEED_ACCOUNTS_PASSWORD is set in .env.prod.
if [ -n "${SEED_ACCOUNTS_PASSWORD:-}" ]; then
    echo "==> Seeding accounts (idempotent)..."
    python manage.py seed_accounts --password "${SEED_ACCOUNTS_PASSWORD}"
else
    echo "==> SEED_ACCOUNTS_PASSWORD not set — skipping account seeding."
fi

echo "==> Starting gunicorn..."
# Single worker: the rate limiter uses Django's default per-process
# LocMemCache, and there's no shared cache backend (e.g. Redis) yet in
# this deployment. Multiple workers would each keep their own counters,
# making rate limits ~Nx looser and non-deterministic.
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 1
