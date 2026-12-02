"""
Django signals for automatically recalculating progress fields.

When a Task's status changes:
  1. The parent Milestone's completion_percentage is recalculated.
  2. The parent Project's progress is recalculated (weighted across all milestones).

Also handles cascade when tasks are added/removed from a milestone.

Additionally handles GitLab membership synchronization when project members/mentors
change or when repo_frozen/repo_access changes.
"""

import logging

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import Classroom, Task, Milestone, Project, MilestoneSummary, ProjectMember, ProjectMentor

logger = logging.getLogger(__name__)


def _recalculate_milestone(milestone: Milestone) -> None:
    """Recalculate completion_percentage for a single milestone from its tasks."""
    total = milestone.tasks.count()
    if total == 0:
        percentage = 0
    else:
        completed = milestone.tasks.filter(status="Completed").count()
        percentage = round((completed / total) * 100)

    if milestone.completion_percentage != percentage:
        Milestone.objects.filter(pk=milestone.pk).update(
            completion_percentage=percentage
        )
        milestone.completion_percentage = percentage


def _recalculate_project_progress(project: Project) -> None:
    """Recalculate project.progress as the average of its milestones.

    If a project has no milestones, fall back to task-level calculation.
    """
    milestones = list(project.milestones.all())

    if milestones:
        total_pct = sum(m.completion_percentage for m in milestones)
        progress = round(total_pct / len(milestones))
    else:
        total = project.tasks.count()
        if total == 0:
            progress = 0
        else:
            completed = project.tasks.filter(status="Completed").count()
            progress = round((completed / total) * 100)

    if project.progress != progress:
        Project.objects.filter(pk=project.pk).update(progress=progress)
        project.progress = progress


def _cascade_from_task(task: Task) -> None:
    """Recalculate milestone and project progress after a task change."""
    if task.milestone_id:
        _recalculate_milestone(task.milestone)
    _recalculate_project_progress(task.project)


def _run_scheduled_sync(project_id) -> None:
    project = Project.objects.select_related("org", "classroom", "owner").filter(pk=project_id).first()
    if project is None or not project.gitlab_project_id:
        return  # deleted in the same transaction, or no repository yet
    try:
        from apps.core.repo_service import sync_members
        sync_members(project)
    except Exception:
        logger.exception("Failed to sync GitLab members for project %s", project_id)


class _PendingGitLabSync:
    """on_commit callback for one project; `done` once it has run."""

    def __init__(self, project_id):
        self.project_id = project_id
        self.done = False

    def __call__(self):
        self.done = True
        _run_scheduled_sync(self.project_id)


def schedule_gitlab_sync(project_id) -> None:
    """Sync the project's repository members once the current transaction commits.

    Any number of changes to one project inside a transaction produce a single
    sync. A rolled-back transaction drops its pending syncs (Django discards
    the on_commit callbacks). Outside a transaction it runs immediately.
    """
    if project_id is None:
        return
    connection = transaction.get_connection()
    if connection.in_atomic_block:
        for _sids, func, *_rest in connection.run_on_commit:
            if isinstance(func, _PendingGitLabSync) and func.project_id == project_id and not func.done:
                return
    transaction.on_commit(_PendingGitLabSync(project_id))


def schedule_identity_resync(identity, old_role: str, old_org_id) -> None:
    """After a role, organization or active-state change, resync every repository
    whose members could depend on this person (after commit, once per project)."""
    from django.db.models import Q

    roles = {old_role, identity.role}
    projects = Project.objects.exclude(gitlab_project_id=None)
    if "admin" not in roles:  # super admins are on every repository
        related = (Q(memberships__member=identity) | Q(mentor_assignments__mentor=identity)
                   | Q(owner=identity) | Q(classroom__faculty=identity))
        if "organization" in roles:  # org admins are on every repository of their org
            related |= Q(org__slug__in=[o for o in (old_org_id, identity.org_id) if o])
        projects = projects.filter(related)
    for project_id in projects.values_list("pk", flat=True).distinct():
        schedule_gitlab_sync(project_id)


def _sync_gitlab_members(project: Project) -> None:
    if project.gitlab_project_id:
        schedule_gitlab_sync(project.pk)


# ---------------------------------------------------------------------------
# Receivers
# ---------------------------------------------------------------------------

@receiver(post_save, sender=Task)
def task_post_save(sender, instance, **kwargs):
    """When a task is saved, recalculate upstream progress."""
    _cascade_from_task(instance)


@receiver(post_save, sender=Milestone)
def milestone_post_save(sender, instance, **kwargs):
    """When a milestone is saved, recalculate project."""
    _recalculate_project_progress(instance.project)


@receiver(post_delete, sender=MilestoneSummary)
def milestone_summary_post_delete(sender, instance, **kwargs):
    """When a summary row is deleted, remove its file from storage."""
    try:
        if instance.file:
            instance.file.delete(save=False)
    except Exception:
        logger.exception("Failed to remove summary file for %s", instance.pk)


@receiver(post_save, sender=ProjectMember)
def project_member_post_save(sender, instance, **kwargs):
    """Sync GitLab membership when a project member is added/updated."""
    schedule_gitlab_sync(instance.project_id)


@receiver(post_delete, sender=ProjectMember)
def project_member_post_delete(sender, instance, **kwargs):
    """Sync GitLab membership when a project member is removed."""
    schedule_gitlab_sync(instance.project_id)


@receiver(post_save, sender=ProjectMentor)
def project_mentor_post_save(sender, instance, **kwargs):
    """Sync GitLab membership when a project mentor is added/updated."""
    schedule_gitlab_sync(instance.project_id)


@receiver(post_delete, sender=ProjectMentor)
def project_mentor_post_delete(sender, instance, **kwargs):
    """Sync GitLab membership when a project mentor is removed."""
    schedule_gitlab_sync(instance.project_id)


@receiver(pre_save, sender=Project)
def project_pre_save(sender, instance, **kwargs):
    """Track repo_frozen / classroom / owner changes to sync GitLab memberships."""
    instance._repo_frozen_changed = False
    if not instance._state.adding:
        old = Project.objects.filter(pk=instance.pk).values(
            "repo_frozen", "classroom_id", "owner_id").first()
        if old:
            instance._repo_frozen_changed = (
                old["repo_frozen"] != instance.repo_frozen
                or old["classroom_id"] != instance.classroom_id
                or old["owner_id"] != instance.owner_id
            )


@receiver(post_save, sender=Project)
def project_post_save(sender, instance, **kwargs):
    """Sync GitLab membership when repo_frozen, classroom or owner changes."""
    if getattr(instance, "_repo_frozen_changed", False):
        _sync_gitlab_members(instance)


@receiver(pre_save, sender=Classroom)
def classroom_pre_save(sender, instance, **kwargs):
    old = Classroom.objects.filter(pk=instance.pk).values_list("faculty_id", flat=True).first() if instance.pk else None
    instance._faculty_changed = not instance._state.adding and old != instance.faculty_id


@receiver(post_save, sender=Classroom)
def classroom_post_save(sender, instance, **kwargs):
    if getattr(instance, "_faculty_changed", False):
        for project_id in instance.projects.exclude(gitlab_project_id=None).values_list("pk", flat=True):
            schedule_gitlab_sync(project_id)
