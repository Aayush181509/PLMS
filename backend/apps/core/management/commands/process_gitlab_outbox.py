"""
Management command to process GitLab outbox events.

Processes pending GitLab outbox events with retry and exponential backoff.
Run periodically via cron or a scheduler (e.g., every minute).
"""

import logging
import re
import time
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.core.models import GitLabOutbox
from apps.core.gitlab_client import get_client, GitLabError
from apps.auth.models import Identity

logger = logging.getLogger(__name__)

# Exponential backoff: 1m, 2m, 4m, 8m, 16m, 32m, 60m (cap at 60m)
BACKOFF_MINUTES = [1, 2, 4, 8, 16, 32, 60]


class Command(BaseCommand):
    help = "Process pending GitLab outbox events with retry and exponential backoff."

    def add_arguments(self, parser):
        parser.add_argument(
            "--batch-size",
            type=int,
            default=50,
            help="Maximum number of events to process in one run.",
        )
        parser.add_argument(
            "--once",
            action="store_true",
            help="Run once and exit (default: run continuously with 60s interval).",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help="Interval in seconds between batches when running continuously.",
        )

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        run_once = options["once"]
        interval = options["interval"]

        self.stdout.write(f"Starting GitLab outbox processor (batch_size={batch_size}, once={run_once})")

        if run_once:
            self.process_batch(batch_size)
        else:
            self.run_continuously(batch_size, interval)

    def run_continuously(self, batch_size: int, interval: int):
        """Run the processor continuously with the given interval."""
        try:
            while True:
                start = time.time()
                processed = self.process_batch(batch_size)
                elapsed = time.time() - start

                if processed == 0:
                    # No work to do, sleep full interval
                    self.stdout.write(f"No pending events. Sleeping for {interval}s...")
                    time.sleep(interval)
                else:
                    # Work was done, sleep remaining interval
                    remaining = max(0, interval - elapsed)
                    if remaining > 0:
                        time.sleep(remaining)
        except KeyboardInterrupt:
            self.stdout.write(self.style.SUCCESS("Outbox processor stopped."))

    def process_batch(self, batch_size: int) -> int:
        """Process a batch of pending outbox events. Returns number of events processed."""
        # Fetch pending events that are due for retry
        now = timezone.now()
        events = GitLabOutbox.objects.filter(
            status__in=["pending", "processing", "failed"],
            next_retry_at__lte=timezone.now(),
        ).order_by("created_at")[:50]

        if not events:
            return 0

        processed = 0
        for event in events:
            try:
                with transaction.atomic():
                    # Lock the row
                    event = GitLabOutbox.objects.select_for_update(skip_locked=True).get(id=event.id)
                    
                    # Skip if already processed by another worker
                    if event.status == "completed":
                        continue
                    
                    # Skip if not due for retry yet
                    if event.next_retry_at and event.next_retry_at > timezone.now():
                        continue

                    # Mark as processing
                    event.status = "processing"
                    event.attempts += 1
                    event.save(update_fields=["status", "attempts", "updated_at"])

                # Process the event outside the transaction
                success, error = self.process_event(event)

                with transaction.atomic():
                    event = GitLabOutbox.objects.select_for_update().get(id=event.id)
                    
                    if success:
                        event.status = "completed"
                        event.processed_at = timezone.now()
                        event.save(update_fields=["status", "processed_at", "updated_at"])
                        self.stdout.write(f"Completed outbox event {event.id} ({event.event_type})")
                    else:
                        event.last_error = error
                        if event.attempts >= event.max_attempts:
                            event.status = "dead_letter"
                            self.stdout.write(self.style.ERROR(f"Event {event.id} moved to dead letter after {event.attempts} attempts: {error}"))
                        else:
                            event.status = "failed"
                            # Exponential backoff
                            backoff_index = min(event.attempts - 1, len(BACKOFF_MINUTES) - 1)
                            backoff_minutes = BACKOFF_MINUTES[backoff_index]
                            event.next_retry_at = timezone.now() + timezone.timedelta(minutes=backoff_minutes)
                            self.stdout.write(self.style.WARNING(
                                f"Event {event.id} failed (attempt {event.attempts}/{event.max_attempts}), "
                                f"retry in {backoff_minutes}min: {error}"
                            ))
                        event.save(update_fields=["status", "last_error", "next_retry_at", "updated_at"])

                processed += 1

            except GitLabOutbox.DoesNotExist:
                # Event was deleted or processed by another worker
                continue
            except Exception as e:
                logger.exception(f"Unexpected error processing outbox event {event.id}: {e}")
                # Try to mark as failed
                try:
                    with transaction.atomic():
                        event = GitLabOutbox.objects.select_for_update().get(id=event.id)
                        event.status = "failed"
                        event.last_error = f"Worker error: {e}"
                        event.save(update_fields=["status", "last_error", "updated_at"])
                except Exception:
                    pass

        return processed

    def process_event(self, event: "GitLabOutbox") -> tuple[bool, str]:
        """Process a single outbox event. Returns (success, error_message)."""
        payload = event.payload
        
        try:
            if event.event_type == "create_user":
                return self.handle_create_user(payload)
            elif event.event_type == "update_user":
                return self.handle_update_user(payload)
            elif event.event_type == "block_user":
                return self.handle_block_user(payload)
            elif event.event_type == "unblock_user":
                return self.handle_unblock_user(payload)
            elif event.event_type == "update_membership":
                return self.handle_update_membership(payload)
            elif event.event_type == "create_repo":
                return self.handle_create_repo(payload)
            elif event.event_type == "update_repo":
                return self.handle_update_repo(payload)
            elif event.event_type == "archive_repo":
                return self.handle_archive_repo(payload)
            else:
                return False, f"Unknown event type: {event.event_type}"
        except Exception as e:
            logger.exception(f"Error processing event {event.id}: {e}")
            return False, str(e)

    def handle_create_user(self, payload: dict) -> tuple[bool, str]:
        """Create a new GitLab user."""
        email = payload.get("email")
        username = payload.get("username")
        name = payload.get("name")
        extern_uid = payload.get("extern_uid")
        identity_id = payload.get("identity_id")

        if not email:
            return False, "Email is required"

        client = get_client()
        
        # Idempotent: check extern_uid first, then email
        if extern_uid:
            try:
                existing = self._find_user_by_extern_uid(client, extern_uid)
                if existing:
                    return True, f"User already exists with extern_uid {extern_uid}"
            except Exception as e:
                logger.warning(f"Error checking extern_uid {extern_uid}: {e}")

        # Check by email
        try:
            existing = get_client().find_user_by_email(payload["email"])
            if existing:
                return True, f"User already exists with email {email}"
        except Exception:
            pass

        # Generate username
        base_username = payload.get("username") or payload["email"].split("@")[0]
        username = self._ensure_unique_username(base_username)

        try:
            user = get_client().create_user(
                email=payload["email"],
                username=username,
                name=payload.get("name") or payload["email"].split("@")[0],
            )
            # Store extern_uid if provided
            if extern_uid:
                # Note: GitLab API doesn't expose extern_uid on user creation via API
                # It's set via the omniauth provider. We track it in our outbox payload.
                pass
            return True, f"Created user {username} (id={user.id})"
        except Exception as e:
            return False, f"Failed to create user: {e}"

    def handle_update_user(self, payload: dict) -> tuple[bool, str]:
        """Update an existing GitLab user."""
        user_id = payload.get("user_id")
        if not user_id:
            return False, "user_id is required"

        client = get_client()
        try:
            updates = {}
            if "name" in payload:
                updates["name"] = payload["name"]
            if "username" in payload:
                updates["username"] = payload["username"]
            if "email" in payload:
                updates["email"] = payload["email"]
            
            if updates:
                client.update_user(payload["user_id"], **updates)
            return True, f"Updated user {user_id}"
        except Exception as e:
            return False, f"Failed to update user: {e}"

    def handle_block_user(self, payload: dict) -> tuple[bool, str]:
        user_id = payload.get("user_id")
        if not user_id:
            return False, "user_id is required"
        
        client = get_client()
        try:
            client.block_user(user_id)
            return True, f"Blocked user {user_id}"
        except Exception as e:
            return False, f"Failed to block user: {e}"

    def handle_unblock_user(self, payload: dict) -> tuple[bool, str]:
        user_id = payload.get("user_id")
        if not user_id:
            return False, "user_id is required"
        
        client = get_client()
        try:
            client.unblock_user(user_id)
            return True, f"Unblocked user {user_id}"
        except Exception as e:
            return False, f"Failed to unblock user: {e}"

    def handle_update_membership(self, payload: dict) -> tuple[bool, str]:
        """Update GitLab project membership."""
        project_id = payload.get("project_id")
        user_id = payload.get("user_id")
        access_level = payload.get("access_level")
        
        if not all([project_id, user_id, access_level]):
            return False, "project_id, user_id, and access_level are required"
        
        client = get_client()
        try:
            client.set_member(project_id, user_id, access_level)
            return True, f"Updated membership for user {user_id} in project {project_id}"
        except Exception as e:
            return False, f"Failed to update membership: {e}"

    def handle_create_repo(self, payload: dict) -> tuple[bool, str]:
        """Create a new GitLab repository."""
        name = payload.get("name")
        path = payload.get("path")
        if not name or not path:
            return False, "name and path are required"
        
        client = get_client()
        try:
            repo = client.create_repo(
                name=name,
                path=path,
                description=payload.get("description", ""),
                visibility=payload.get("visibility", "private"),
            )
            return True, f"Created repo {repo.id} ({repo.full_path})"
        except Exception as e:
            return False, f"Failed to create repo: {e}"

    def handle_update_repo(self, payload: dict) -> tuple[bool, str]:
        project_id = payload.get("project_id")
        if not project_id:
            return False, "project_id is required"
        
        client = get_client()
        try:
            updates = {}
            if "name" in payload:
                updates["name"] = payload["name"]
            if "path" in payload:
                updates["path"] = payload["path"]
            if "description" in payload:
                updates["description"] = payload["description"]
            if "visibility" in payload:
                updates["visibility"] = payload["visibility"]
            
            if updates:
                client._call("PUT", f"/projects/{project_id}", json=updates)
            return True, f"Updated repo {project_id}"
        except Exception as e:
            return False, f"Failed to update repo: {e}"

    def handle_archive_repo(self, payload: dict) -> tuple[bool, str]:
        project_id = payload.get("project_id")
        if not project_id:
            return False, "project_id is required"
        
        client = get_client()
        try:
            client.archive(project_id)
            return True, f"Archived repo {project_id}"
        except Exception as e:
            return False, f"Failed to archive repo: {e}"

    def _sanitize_username(self, base: str) -> str:
        import re
        base = base.lower()
        base = re.sub(r"[^a-z0-9_.-]", "_", base)
        if base and not base[0].isalnum():
            base = "u" + base
        return base[:60] or "user"

    def _ensure_unique_username(self, base_username: str) -> str:
        import re
        username = base_username
        suffix = 1
        client = get_client()
        while True:
            existing = client.find_user_by_username(username)
            if existing is None:
                return username
            suffix += 1
            username = f"{base_username}{suffix}"
            if len(username) > 60:
                base_username = base_username[:60 - len(str(suffix))]
                username = f"{base_username}{suffix}"