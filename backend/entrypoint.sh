#!/usr/bin/env bash
set -e

echo "==> Running Django migrations..."
python manage.py migrate --noinput

echo "==> Seeding test accounts (idempotent)..."
python manage.py seed_accounts --password "${SEED_ACCOUNTS_PASSWORD:-ChangeMe#123}"

echo "==> Starting Django dev server..."
exec python manage.py runserver 0.0.0.0:8000
