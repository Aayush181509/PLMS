"""
Management command to back-fill GitLab repositories for projects.

Usage:
    python manage.py provision_repos [--status none|failed] [--project-id UUID]
"""

from django.core.management.base import BaseCommand
from apps.core import models
from apps.core.repo_service import provision


class Command(BaseCommand):
    help = "Provision GitLab repositories for projects with repo_status 'none' or 'failed'."

    def add_arguments(self, parser):
        parser.add_argument(
            "--status",
            choices=["none", "failed", "all"],
            default="all",
            help="Filter by repo_status (default: all - both 'none' and 'failed')",
        )
        parser.add_argument(
            "--project-id",
            type=str,
            help="Provision a specific project by UUID",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="List projects that would be provisioned without actually doing it",
        )

    def handle(self, *args, **options):
        status_filter = options["status"]
        project_id = options["project_id"]
        dry_run = options["dry_run"]

        qs = models.Project.objects.all()

        if project_id:
            qs = qs.filter(id=project_id)
        else:
            if status_filter == "none":
                qs = qs.filter(repo_status=models.RepoStatus.NONE)
            elif status_filter == "failed":
                qs = qs.filter(repo_status=models.RepoStatus.FAILED)
            else:  # all
                qs = qs.filter(repo_status__in=[models.RepoStatus.NONE, models.RepoStatus.FAILED])

        projects = list(qs.order_by("created_at"))

        if not projects:
            self.stdout.write(self.style.SUCCESS("No projects matching criteria."))
            return

        self.stdout.write(f"Found {len(projects)} project(s) to provision:")
        for p in projects:
            self.stdout.write(f"  - {p.id} | {p.title} | repo_status={p.repo_status}")

        if dry_run:
            self.stdout.write(self.style.WARNING("Dry run - no changes made."))
            return

        for p in projects:
            self.stdout.write(f"Provisioning {p.id} ({p.title})...", ending=" ")
            self.stdout.flush()
            provision(p)
            p.refresh_from_db()
            if p.repo_status == models.RepoStatus.READY:
                self.stdout.write(self.style.SUCCESS(f"READY (gitlab_project_id={p.gitlab_project_id})"))
            elif p.repo_status == models.RepoStatus.FAILED:
                self.stdout.write(self.style.ERROR("FAILED"))
            else:
                self.stdout.write(self.style.WARNING(f"status={p.repo_status}"))

        self.stdout.write(self.style.SUCCESS("Done."))