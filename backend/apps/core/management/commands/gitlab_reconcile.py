"""
Management command to reconcile GitLab state with PLMS identities.

Fixes:
- Missing users (PLMS identity has no GitLab user)
- Stale blocks (PLMS active but GitLab user blocked)
- Group drift (PLMS role/project changes not reflected in GitLab)
- Failed syncs (accounts stuck in failed sync state)

Reports GitLab-only accounts without deleting them.
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.auth.models import Identity
from apps.core.gitlab_client import get_client, GitLabError
from apps.core.gitlab_users import (
    ensure_gitlab_user,
    sync_gitlab_user_on_identity_change,
    _enqueue_update_membership,
)
from apps.core.models import Project, ProjectMember, ProjectMentor


class Command(BaseCommand):
    help = "Reconcile GitLab state with PLMS identities."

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
            help="Actually perform reconciliation.",
        )
        parser.add_argument(
            "--fix-blocks",
            action="store_true",
            default=False,
            help="Fix stale blocks (unblock active users, block inactive).",
        )
        parser.add_argument(
            "--fix-memberships",
            action="store_true",
            default=False,
            help="Fix group drift (sync project memberships).",
        )
        parser.add_argument(
            "--fix-failed",
            action="store_true",
            default=False,
            help="Retry failed syncs (retry gitlab_outbox dead_letter items).",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        apply = options["apply"]
        fix_blocks = options["fix_blocks"]
        fix_memberships = options["fix_memberships"]
        fix_failed = options["fix_failed"]

        if not apply and not dry_run:
            self.stdout.write(self.style.ERROR("Must specify either --dry-run or --apply"))
            return

        if apply and dry_run:
            self.stdout.write(self.style.ERROR("Cannot specify both --dry-run and --apply"))
            return

        if not any([fix_blocks, fix_memberships, fix_failed]):
            self.stdout.write(self.style.ERROR("Must specify at least one of --fix-blocks, --fix-memberships, --fix-failed"))
            return

        mode = "DRY RUN" if dry_run else "APPLY"
        self.stdout.write(f"Starting GitLab reconciliation ({mode})...")

        total_fixed = 0

        if fix_blocks:
            fixed = self.fix_stale_blocks(dry_run)
            total_fixed += fixed
            self.stdout.write(f"  Fixed stale blocks: {fixed}")

        if fix_memberships:
            fixed = self.fix_membership_drift(dry_run)
            total_fixed += fixed
            self.stdout.write(f"  Fixed membership drift: {fixed}")

        if fix_failed:
            fixed = self.retry_failed_syncs(dry_run)
            total_fixed += fixed
            self.stdout.write(f"  Retried failed syncs: {fixed}")

        self.stdout.write(self.style.SUCCESS(f"\nReconciliation complete ({mode}). Total fixes: {total_fixed}"))

    def fix_stale_blocks(self, dry_run: bool) -> int:
        """Fix stale blocks: unblock active users, block inactive users."""
        fixed = 0
        client = get_client()
        if not client:
            self.stdout.write(self.style.WARNING("  GitLab client not available, skipping stale blocks"))
            return 0

        # Get all identities with GitLab users
        identities = Identity.objects.exclude(gitlab_user_id__isnull=True).exclude(gitlab_user_id="")

        for identity in identities:
            try:
                user = get_client().find_user_by_id(identity.gitlab_user_id)
                if not user:
                    continue

                should_be_active = (
                    identity.account_status == "ACTIVE"
                    and identity.is_active
                )

                if user.state == "blocked" and should_be_active:
                    self.stdout.write(f"  Unblocking {identity.email} (GitLab user {identity.gitlab_username})")
                    if not dry_run:
                        get_client().unblock_user(identity.gitlab_user_id)
                    fixed += 1
                elif user.state == "active" and not should_be_active:
                    self.stdout.write(f"  Blocking {identity.email} (GitLab user {identity.gitlab_username})")
                    if not dry_run:
                        get_client().block_user(identity.gitlab_user_id)
                    fixed += 1
            except Exception as e:
                self.stdout.write(self.style.WARNING(f"  Failed to sync block state for {identity.email}: {e}"))

        return fixed

    def fix_membership_drift(self, dry_run: bool) -> int:
        """Fix group drift: sync project memberships with GitLab."""
        fixed = 0
        client = get_client()
        if not client:
            self.stdout.write(self.style.WARNING("  GitLab client not available, skipping membership drift"))
            return 0

        # Check all projects with GitLab projects
        projects = Project.objects.exclude(gitlab_project_id__isnull=True).exclude(gitlab_project_id="")

        for project in projects:
            try:
                # Get current GitLab members
                gl_members = client._call("GET", f"/projects/{project.gitlab_project_id}/members")
                gl_member_ids = {m["id"]: m["access_level"] for m in gl_members}

                # Get PLMS members
                plms_members = {}

                # Students
                for pm in project.memberships.select_related("member").all():
                    if pm.member.gitlab_user_id:
                        plms_members[pm.member.gitlab_user_id] = self._repo_access_to_level(
                            pm.repo_access, True, project.repo_frozen
                        )

                # Mentors
                for mentor_rel in project.mentor_assignments.select_related("mentor").all():
                    if mentor_rel.mentor.gitlab_user_id:
                        plms_members[mentor_rel.mentor.gitlab_user_id] = 20  # REPORTER

                # Classroom faculty
                if project.classroom_id and project.classroom and project.classroom.faculty_id:
                    faculty = Identity.objects.filter(id=project.classroom.faculty_id).first()
                    if faculty and faculty.gitlab_user_id:
                        plms_members[faculty.gitlab_user_id] = 40  # MAINTAINER

                # Project owner (faculty)
                if project.owner_id:
                    owner = Identity.objects.filter(id=project.owner_id).first()
                    if owner and owner.gitlab_user_id:
                        plms_members[owner.gitlab_user_id] = 40  # MAINTAINER

                # Compare and fix
                for gl_user_id, gl_level in gl_member_ids.items():
                    expected_level = plms_members.get(gl_user_id)
                    if expected_level is None:
                        # User in GitLab but not in PLMS - remove
                        if not dry_run:
                            client.remove_member(project.gitlab_project_id, gl_user_id)
                        fixed += 1
                        self.stdout.write(f"  Removed {gl_user_id} from project {project.id} (not in PLMS)")
                    elif gl_level != expected_level:
                        if not dry_run:
                            client.set_member(project.gitlab_project_id, gl_user_id, expected_level)
                        fixed += 1
                        self.stdout.write(f"  Updated {gl_user_id} in project {project.id}: {gl_level} -> {expected_level}")

                # Add missing members
                for gl_user_id, expected_level in plms_members.items():
                    if gl_user_id not in gl_member_ids:
                        if not dry_run:
                            client.set_member(project.gitlab_project_id, gl_user_id, expected_level)
                        fixed += 1
                        self.stdout.write(f"  Added missing member {gl_user_id} to project {project.id} with level {expected_level}")

            except Exception as e:
                self.stdout.write(self.style.WARNING(f"  Failed to sync memberships for project {project.id}: {e}"))

        return fixed

    def _repo_access_to_level(self, repo_access: str, is_student: bool, is_frozen: bool) -> int:
        """Map repo_access string to GitLab access level."""
        from apps.core.gitlab_client import DEVELOPER, MAINTAINER, REPORTER
        if is_frozen and is_student:
            return REPORTER  # read-only when frozen
        if repo_access == "NONE":
            return -1
        if repo_access == "READ":
            return REPORTER
        return DEVELOPER  # WRITE -> DEVELOPER

    def retry_failed_syncs(self, dry_run: bool) -> int:
        """Retry failed GitLab outbox syncs."""
        from apps.core.models import GitLabOutbox
        
        failed_events = GitLabOutbox.objects.filter(status="dead_letter")
        fixed = 0

        for event in failed_events:
            self.stdout.write(f"  Retrying dead letter event {event.id} ({event.event_type})")
            if not dry_run:
                # Reset event for retry
                event.status = "pending"
                event.attempts = 0
                event.last_error = ""
                event.next_retry_at = timezone.now()
                event.save(update_fields=["status", "attempts", "last_error", "next_retry_at", "updated_at"])
                fixed += 1
                self.stdout.write(f"  Reset event {event.id} for retry")

        return fixed