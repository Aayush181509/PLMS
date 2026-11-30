#!/usr/bin/env bash
set -e

echo "==> Running Django migrations..."
python manage.py migrate --noinput

echo "==> Seeding test accounts (idempotent)..."
python manage.py seed_accounts

echo "==> Starting gunicorn..."
# Single worker: the rate limiter uses Django's default per-process
# LocMemCache, and there's no shared cache backend (e.g. Redis) yet in
# this deployment. Multiple workers would each keep their own counters,
# making rate limits ~Nx looser and non-deterministic.
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 1
