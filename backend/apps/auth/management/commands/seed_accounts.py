"""
Seed test accounts for all PLMS roles.

Usage (from backend/):
    python manage.py seed_accounts

Idempotent — safe to run multiple times. Existing accounts are skipped.
"""

from django.core.management.base import BaseCommand
from django.contrib.auth.hashers import make_password

from apps.auth.models import Identity, Credential
from apps.core.gitlab_users import ensure_gitlab_user


SEED_ACCOUNTS = [
    {
        "email": "admin@plms.edu",
        "name": "Superadmin",
        "role": "admin",
        "org_id": None,
        "email_verified": True,
    },
    {
        "email": "faculty@plms.edu",
        "name": "Faculty User",
        "role": "faculty",
        "org_id": None,
        "email_verified": True,
    },
]


class Command(BaseCommand):
    help = "Seed test accounts for all PLMS roles (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            required=True,
            help="Password for all seeded accounts (required)",
        )

    def handle(self, *args, **options):
        password = options["password"]
        hashed = make_password(password)

        created = 0
        skipped = 0

        for acct in SEED_ACCOUNTS:
            email = acct["email"].lower()

            if Identity.objects.filter(email=email).exists():
                self.stdout.write(self.style.WARNING(f"  SKIP  {email} (already exists)"))
                skipped += 1
                continue

            identity = Identity.objects.create(
                email=email,
                name=acct["name"],
                role=acct["role"],
                org_id=acct["org_id"],
                email_verified=acct["email_verified"],
                is_active=True,
                account_status="ACTIVE",
            )

            Credential.objects.create(
                identity=identity,
                credential_type="PASSWORD",
                secret_hash=hashed,
            )

            # Sync GitLab user (non-blocking)
            ensure_gitlab_user(identity)

            self.stdout.write(self.style.SUCCESS(f"  OK    {email}  role={acct['role']}  org={acct['org_id'] or '(none)'}"))
            created += 1

        self.stdout.write("")
        self.stdout.write(
            self.style.SUCCESS(f"Done. Created: {created}, Skipped: {skipped}")
        )
