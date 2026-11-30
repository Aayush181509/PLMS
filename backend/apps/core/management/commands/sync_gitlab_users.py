"""
Management command to create GitLab accounts for all active PLMS identities.

Usage:
    python manage.py sync_gitlab_users [--dry-run] [--role ROLE]
"""

from django.conf import settings
from django.core.management.base import BaseCommand
from apps.auth.models import Identity
from apps.core.gitlab_users import ensure_gitlab_user


class Command(BaseCommand):
    help = "Create GitLab accounts for all active PLMS identities (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--role",
            choices=["student", "mentor", "faculty", "organization", "admin", "all"],
            default="all",
            help="Filter by role (default: all)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List identities that would be synced without actually doing it",
        )
        parser.add_argument(
            "--include-inactive",
            action="store_true",
            help="Also process inactive/suspended/deactivated identities",
        )

    def handle(self, *args, **options):
        if not settings.GITLAB_SYNC_ENABLED:
            self.stdout.write(self.style.WARNING("GitLab sync is disabled (GITLAB_SYNC_ENABLED=False)."))
            return

        role_filter = options["role"]
        dry_run = options["dry_run"]
        include_inactive = options["include_inactive"]

        qs = Identity.objects.all().order_by("created_at")

        if role_filter != "all":
            qs = qs.filter(role=role_filter)

        if not include_inactive:
            # Only process ACTIVE identities that are also is_active=True
            qs = qs.filter(account_status="ACTIVE", is_active=True)

        identities = list(qs)

        if not identities:
            self.stdout.write(self.style.SUCCESS("No identities matching criteria."))
            return

        self.stdout.write(f"Found {len(identities)} identity(ies) to sync:")
        for ident in identities:
            linked = f" (GitLab: {ident.gitlab_username})" if ident.gitlab_user_id else " (not linked)"
            self.stdout.write(f"  - {ident.id} | {ident.email} | {ident.role} | {ident.account_status}{linked}")

        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run - no changes made."))
            return

        created = 0
        linked = 0
        failed = 0
        skipped = 0

        for ident in identities:
            self.stdout.write(f"Syncing {ident.email}...", ending=" ")
            self.stdout.flush()

            try:
                if ident.gitlab_user_id:
                    # Already linked - just verify and sync state
                    gitlab_user = ensure_gitlab_user(ident)
                    if gitlab_user:
                        linked += 1
                        self.stdout.write(self.style.SUCCESS(f"linked (id={gitlab_user.id})"))
                    else:
                        failed += 1
                        self.stdout.write(self.style.ERROR("failed"))
                else:
                    # Not linked - create or find
                    gitlab_user = ensure_gitlab_user(ident)
                    if gitlab_user:
                        created += 1
                        self.stdout.write(self.style.SUCCESS(f"created (id={gitlab_user.id})"))
                    else:
                        failed += 1
                        self.stdout.write(self.style.ERROR("failed"))
            except Exception as e:
                failed += 1
                self.stdout.write(self.style.ERROR(f"error: {e}"))

        self.stdout.write(self.style.SUCCESS(
            f"\nDone. Created: {created}, Linked: {linked}, Failed: {failed}, Skipped: {skipped}"
        ))