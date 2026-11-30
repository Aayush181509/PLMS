"""
Management command to backfill GitLab users for all active PLMS identities.

Usage:
    python manage.py gitlab_backfill --dry-run    # Show what would be done
    python manage.py gitlab_backfill --apply      # Actually create/match users
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from apps.auth.models import Identity
from apps.core.gitlab_users import ensure_gitlab_user

class Command(BaseCommand):
    help = "Backfill GitLab users for all active PLMS identities (dry-run by default)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=True,
            help="Show what would be done without making changes (default).",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="Actually create/match GitLab users.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        apply = options["apply"]

        if not apply and not dry_run:
            self.stdout.write(self.style.ERROR("Must specify either --dry-run or --apply"))
            return

        if apply and dry_run:
            self.stdout.write(self.style.ERROR("Cannot specify both --dry-run and --apply"))
            return

        mode = "DRY RUN" if dry_run else "APPLY"
        self.stdout.write(f"Starting GitLab backfill ({mode})...")

        # Get all active identities with email that don't have a GitLab user linked
        identities = Identity.objects.filter(
            is_active=True,
            email__isnull=False,
        ).exclude(email="").order_by("id")

        total = identities.count()
        self.stdout.write(f"Found {total} active identities to check.")

        created = 0
        linked = 0
        failed = 0
        skipped = 0

        for identity in identities:
            # Skip if already linked
            if identity.gitlab_user_id:
                skipped += 1
                continue

            self.stdout.write(f"  Processing {identity.email}...")

            if dry_run:
                self.stdout.write(f"    [DRY RUN] Would create/link GitLab user for {identity.email}")
                continue

            try:
                with transaction.atomic():
                    user = ensure_gitlab_user(identity)
                    if user:
                        if identity.gitlab_user_id:
                            self.stdout.write(f"    Created: {identity.email} -> GitLab user {user.username} (id={user.id})")
                            created += 1
                        else:
                            self.stdout.write(f"    Linked: {identity.email} -> existing GitLab user {identity.gitlab_username}")
                            linked += 1
                    else:
                        self.stdout.write(self.style.WARNING(f"    Failed: {identity.email}"))
                        failed += 1
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"    Error: {e}"))
                failed += 1

        self.stdout.write(self.style.SUCCESS(
            f"\nBackfill complete ({mode}):\n"
            f"  Total checked: {total}\n"
            f"  Created: {created}\n"
            f"    Linked: {linked}\n"
            f"  Skipped (already linked): {skipped}\n"
            f"  Failed: {failed}"
        ))