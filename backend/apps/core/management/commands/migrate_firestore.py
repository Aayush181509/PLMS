#!/usr/bin/env python
"""
Phase 3: Migrate Firestore data → PostgreSQL.

Two modes:
  1. Direct Firestore: set GOOGLE_APPLICATION_CREDENTIALS env var pointing
     to a Firebase service-account JSON key file.
  2. JSON import: place exported collection JSON files in a directory and
     pass --json-dir <path>.  Each file should be named <collection>.json
     and contain either an array of documents or a dict of {docId: docData}.

Usage:
    # Dry run (no writes)
    python manage.py migrate_firestore --dry-run

    # Dry run from JSON files
    python manage.py migrate_firestore --dry-run --json-dir ./firestore_export

    # Real run
    python manage.py migrate_firestore

FK-dependency order:
    Phase 0: Discover & Pre-create Organizations from orgId scans
    Phase 0.5: Build Identity maps & auto-create placeholders
    Phase 1: Classrooms (skip empty-orgId records)
    Phase 2: Projects (skip empty-orgId records)
    Phase 3: Milestones
    Phase 4: Tasks (two-pass: create all, then resolve dependencies)
    Phase 5: Comments, Feedback, Logs, Meetings, Notifications, Evaluations, Templates
"""

import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.auth.models import Identity
from apps.core import models


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Firestore reader                                                       ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

def _read_firestore_collections(collections: list[str]) -> dict[str, list[dict]]:
    """Read documents from Firestore directly via Admin SDK."""
    import firebase_admin
    from firebase_admin import credentials, firestore

    cred_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if not cred_path:
        raise RuntimeError(
            "GOOGLE_APPLICATION_CREDENTIALS not set. "
            "Use --json-dir for JSON import mode instead."
        )

    if not firebase_admin._apps:
        cred = credentials.Certificate(cred_path)
        firebase_admin.initialize_app(cred)

    db = firestore.client()
    result = {}
    for name in collections:
        docs = list(db.collection(name).stream())
        result[name] = [{"_id": d.id, **d.to_dict()} for d in docs]
    return result


def _read_json_dir(json_dir: str, collections: list[str]) -> dict[str, list[dict]]:
    """Read documents from exported JSON files."""
    base = Path(json_dir)
    result = {}
    for name in collections:
        fpath = base / f"{name}.json"
        if not fpath.exists():
            result[name] = []
            continue
        with open(fpath, "r", encoding="utf-8") as f:
            raw = json.load(f)
        # Support both {docId: data} and [{id: ...}, ...] formats
        if isinstance(raw, list):
            result[name] = raw
        elif isinstance(raw, dict):
            result[name] = [{"_id": k, **v} for k, v in raw.items()]
        else:
            result[name] = []
    return result


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Helpers                                                                ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

class IssueTracker:
    """Collects migration issues for the final report."""

    def __init__(self):
        self.issues: list[str] = []
        self.stats: dict[str, dict] = defaultdict(lambda: {"read": 0, "migrated": 0, "nulled": 0, "skipped": 0, "errors": 0})

    def log(self, collection: str, doc_id: str, issue: str):
        self.issues.append(f"[{collection}] doc={doc_id}: {issue}")
        self.stats[collection]["errors"] += 1

    def null_fk(self, collection: str, doc_id: str, field: str, reason: str):
        self.issues.append(f"[{collection}] doc={doc_id}: FK null on '{field}' — {reason}")
        self.stats[collection]["nulled"] += 1

    def skip(self, collection: str, doc_id: str, reason: str):
        self.issues.append(f"[{collection}] doc={doc_id}: SKIPPED — {reason}")
        self.stats[collection]["skipped"] += 1

    def migrated(self, collection: str):
        self.stats[collection]["migrated"] += 1

    def read(self, collection: str, count: int):
        self.stats[collection]["read"] = count

    def report(self, output_path: str = "migration_issues.log"):
        if not self.issues:
            return ""
        text = "\n".join(self.issues)
        Path(output_path).write_text(text, encoding="utf-8")
        return text


class DryRunStub:
    """Lightweight stand-in for a Django model instance during dry runs.

    Holds just enough fields (id, firestore_id, owner_id, org_id, etc.)
    so that downstream phases can look up FK references via firestore_id maps.
    """
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)
        self._attrs = kwargs

    def __repr__(self):
        return f"DryRunStub({self._attrs})"


def _parse_date(val) -> date | None:
    if not val:
        return None
    if isinstance(val, date):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str):
        try:
            return date.fromisoformat(val[:10])
        except (ValueError, IndexError):
            return None
    return None


def _parse_datetime(val) -> datetime | None:
    if not val:
        return None
    if isinstance(val, datetime):
        return val
    if isinstance(val, str):
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except (ValueError, IndexError):
            return None
    return None


def _get_email(identity_map: dict, ref) -> Identity | None:
    """Look up Identity by email string."""
    if not ref:
        return None
    return identity_map.get(ref.lower().strip())


def _get_identity_by_id(identity_by_uid: dict, uid: str) -> Identity | None:
    if not uid:
        return None
    return identity_by_uid.get(uid)


def _resolve_assignee(assignee_name: str, identity_by_email: dict, identity_by_name: dict) -> Identity | None:
    """Resolve an assignee reference by email, then exact name match, then fuzzy name match."""
    if not assignee_name:
        return None
    # 1. Try email lookup
    ident = _get_email(identity_by_email, assignee_name)
    if ident:
        return ident
    # 2. Try exact name match (case-insensitive)
    ident = identity_by_name.get(assignee_name.lower().strip())
    if ident:
        return ident
    # 3. Try fuzzy: first name or last name match
    parts = assignee_name.lower().strip().split()
    for key, ident in identity_by_name.items():
        key_parts = key.split()
        if parts and parts[0] in key_parts:
            return ident
        if len(parts) > 1 and len(key_parts) > 1 and parts[-1] == key_parts[-1]:
            return ident
    return None


def _collect_org_slugs(data: dict[str, list[dict]]) -> set[str]:
    """Scan all collections for distinct non-empty orgId / org slug values."""
    slugs = set()
    for col in COLLECTIONS:
        for doc in data.get(col, []):
            slug = doc.get("orgId", "")
            if slug:
                slugs.add(slug)
            slug2 = doc.get("org", "")
            if slug2 and isinstance(slug2, str):
                slugs.add(slug2)
    return slugs


def _collect_referenced_emails(data: dict[str, list[dict]]) -> dict[str, str]:
    """Scan all collections for referenced email addresses and infer their role.

    Returns {email: inferred_role}.
    """
    email_roles: dict[str, str] = {}

    def _add(email: str, role: str):
        email = email.lower().strip()
        if not email or "@" not in email:
            return
        # Prefer explicit role over generic
        if role == "student":
            email_roles.setdefault(email, role)
        elif role == "mentor":
            email_roles[email] = role
        elif role == "faculty":
            email_roles[email] = role
        else:
            email_roles.setdefault(email, role)

    for doc in data.get("projects", []):
        owner = doc.get("owner_manager", "")
        if owner:
            _add(owner, "student")
        for tm in doc.get("team_members", []):
            _add(tm.get("email", ""), "student")
        for mr in doc.get("mentors", []):
            _add(mr.get("email", ""), "mentor")

    for doc in data.get("tasks", []):
        assignee = doc.get("assignee", "")
        if assignee and "@" in assignee:
            _add(assignee, "student")

    for doc in data.get("feedback", []):
        _add(doc.get("mentor_id", ""), "mentor")

    for doc in data.get("comments", []):
        _add(doc.get("author", ""), "student")

    for doc in data.get("logs", []):
        _add(doc.get("author", ""), "student")

    for doc in data.get("meetings", []):
        for att in doc.get("attendees", []):
            if isinstance(att, str):
                _add(att, "student")

    for doc in data.get("classrooms", []):
        _add(doc.get("facultyId", ""), "faculty")
        for s in doc.get("students", []):
            _add(s.get("email", ""), "student")

    return email_roles


def _collect_name_assignees(data: dict[str, list[dict]]) -> set[str]:
    """Collect all assignee values from tasks that look like names (no @ sign)."""
    names = set()
    for doc in data.get("tasks", []):
        assignee = doc.get("assignee", "")
        if assignee and "@" not in assignee:
            names.add(assignee)
    return names


# ╔═══════════════════════════════════════════════════════════════════════════╗
# ║  Migration phases                                                       ║
# ╚═══════════════════════════════════════════════════════════════════════════╝

# Collections in FK-dependency order
COLLECTIONS = [
    "users",
    "organizations",
    "classrooms",
    "projects",
    "milestones",
    "tasks",
    "feedback",
    "comments",
    "logs",
    "meetings",
    "notifications",
    "evaluations",
    "templates",
]


class Command(BaseCommand):
    help = "Migrate Firestore data to PostgreSQL."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Log what would be done without writing to Postgres.",
        )
        parser.add_argument(
            "--json-dir",
            type=str,
            default=None,
            help="Path to directory with exported Firestore JSON files.",
        )
        parser.add_argument(
            "--output",
            type=str,
            default="migration_issues.log",
            help="Path for the issues report file.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        json_dir = options["json_dir"]
        output_path = options["output"]

        if dry_run:
            self.stdout.write(self.style.WARNING("=== DRY RUN - no data will be written ===\n"))

        # ── Read Firestore ──────────────────────────────────────
        self.stdout.write("Reading Firestore data...")
        if json_dir:
            data = _read_json_dir(json_dir, COLLECTIONS)
        else:
            data = _read_firestore_collections(COLLECTIONS)

        issues = IssueTracker()

        for name, docs in data.items():
            issues.read(name, len(docs))
            self.stdout.write(f"  {name}: {len(docs)} documents")

        # ── Phase 0: Discover & Pre-create Organizations ────────
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 0: Discover & Pre-create Organizations --"))

        scanned_slugs = _collect_org_slugs(data)
        org_slug_map: dict[str, models.Organization] = {}
        org_firestore_map: dict[str, models.Organization] = {}

        # First, import any explicit organization docs
        for doc in data.get("organizations", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            slug = doc.get("orgId") or doc.get("slug") or doc_id
            name = doc.get("name", slug)
            is_verified = doc.get("isVerified", False)

            org = models.Organization.objects.filter(slug=slug).first()
            if org is None:
                if not dry_run:
                    org = models.Organization.objects.create(
                        name=name, slug=slug,
                        is_verified=is_verified,
                        firestore_id=doc_id,
                    )
                else:
                    self.stdout.write(f"  [DRY] Would create Organization: {slug} ({name})")
            else:
                if not dry_run:
                    org.name = name
                    org.is_verified = is_verified
                    if not org.firestore_id:
                        org.firestore_id = doc_id
                    org.save()

            org_slug_map[slug] = org or models.Organization.objects.filter(slug=slug).first() or DryRunStub(id=slug, firestore_id=doc_id, slug=slug)
            org_firestore_map[doc_id] = org_slug_map[slug]
            issues.migrated("organizations")

        # Also check for orgs that exist as users but not as Organization records
        for doc in data.get("users", []):
            if doc.get("role") == "organization":
                slug = doc.get("orgId", "")
                if slug and slug not in org_slug_map:
                    name = doc.get("name", slug)
                    if not dry_run:
                        org = models.Organization.objects.create(
                            name=name, slug=slug,
                            is_verified=doc.get("isVerified", False),
                            firestore_id=doc.get("_id", doc.get("email", slug)),
                        )
                        org_slug_map[slug] = org
                        self.stdout.write(f"  Created missing Organization from user: {slug} ({name})")
                    else:
                        self.stdout.write(f"  [DRY] Would create missing Organization from user: {slug} ({name})")
                        org_slug_map[slug] = DryRunStub(id=slug, firestore_id=doc.get("_id", slug), slug=slug)

        # Pre-create any orgs found via orgId scan that aren't yet in the map
        for slug in sorted(scanned_slugs):
            if slug and slug not in org_slug_map:
                display_name = slug.replace("-", " ").replace("_", " ").title()
                if not dry_run:
                    org = models.Organization.objects.create(
                        name=display_name,
                        slug=slug,
                        is_verified=False,
                        firestore_id=slug,
                    )
                    org_slug_map[slug] = org
                    self.stdout.write(f"  Created Organization from scan: {slug} ({display_name})")
                else:
                    self.stdout.write(f"  [DRY] Would create Organization from scan: {slug} ({display_name})")
                    org_slug_map[slug] = DryRunStub(id=slug, firestore_id=slug, slug=slug)

        self.stdout.write(f"  Organizations: {len(org_slug_map)} total")

        # ── Phase 0.5: Build Identity maps & auto-create placeholders ──
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 0.5: Identity Resolution --"))

        identity_by_email: dict[str, Identity] = {}
        identity_by_uid: dict[str, Identity] = {}
        identity_by_name: dict[str, Identity] = {}

        for ident in Identity.objects.all():
            identity_by_email[ident.email.lower().strip()] = ident
            identity_by_uid[str(ident.id)] = ident
            if ident.name:
                identity_by_name[ident.name.lower().strip()] = ident

        self.stdout.write(f"  Identity records in Postgres: {Identity.objects.count()}")

        # Collect all referenced emails across all collections
        referenced_emails = _collect_referenced_emails(data)
        name_assignees = _collect_name_assignees(data)

        # Identify missing emails (exclude ones that look like names)
        missing_emails = {e: r for e, r in referenced_emails.items() if e not in identity_by_email}

        created_placeholders = 0
        if missing_emails:
            self.stdout.write(f"  Missing identities to auto-create: {len(missing_emails)}")
            for email in sorted(missing_emails):
                role = missing_emails[email]
                name_part = email.split("@")[0].replace(".", " ").replace("_", " ").title()
                self.stdout.write(f"    + {email} -> role={role}, name={name_part}")
                if not dry_run:
                    ident = Identity.objects.create(
                        email=email,
                        name=name_part,
                        role=role,
                        email_verified=False,
                        is_active=True,
                        account_status="ACTIVE",
                    )
                else:
                    ident = DryRunStub(
                        id=f"auto_{email.split('@')[0]}",
                        email=email,
                        name=name_part,
                        role=role,
                    )
                identity_by_email[email] = ident
                identity_by_name[name_part.lower()] = ident
                created_placeholders += 1

        # Report unresolved name-based assignees
        unresolved_names = set()
        for name_str in name_assignees:
            resolved = _resolve_assignee(name_str, identity_by_email, identity_by_name)
            if resolved is None:
                unresolved_names.add(name_str)
                self.stdout.write(f"    ! Cannot resolve name-based assignee: '{name_str}' -> will null and log")

        self.stdout.write(f"  Placeholders created: {created_placeholders}")
        self.stdout.write(f"  Unresolved name-based assignees: {len(unresolved_names)} ({', '.join(sorted(unresolved_names)) if unresolved_names else 'none'})")

        # ── Phase 1: Classrooms ─────────────────────────────────
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 1: Classrooms --"))
        classroom_firestore_map: dict[str, models.Classroom] = {}
        empty_org_classrooms = 0

        for doc in data.get("classrooms", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            org_slug = doc.get("orgId", "")
            faculty_email = doc.get("facultyId", "")

            # Skip empty orgId — log separately
            if not org_slug:
                issues.log("classrooms", doc_id, "SKIPPED — no org assigned (empty orgId)")
                empty_org_classrooms += 1
                continue

            org = org_slug_map.get(org_slug)
            if org is None:
                issues.null_fk("classrooms", doc_id, "org", f"org '{org_slug}' not found")

            faculty = _get_email(identity_by_email, faculty_email)

            name = doc.get("name", "Unnamed Classroom")
            description = doc.get("description", "")
            status = doc.get("status", "Active")

            classroom = models.Classroom.objects.filter(firestore_id=doc_id).first()
            if classroom is None:
                if not dry_run and org:
                    classroom = models.Classroom.objects.create(
                        org=org, faculty=faculty,
                        name=name, description=description,
                        status=status, firestore_id=doc_id,
                    )
                elif not dry_run:
                    issues.skip("classrooms", doc_id, "no valid org FK — cannot create")
                    continue
                else:
                    self.stdout.write(f"  [DRY] Would create Classroom: {name} (org={org_slug})")
                    classroom = DryRunStub(id=doc_id, firestore_id=doc_id, org=org, faculty=faculty, name=name)
            else:
                if not dry_run:
                    classroom.org = org or classroom.org
                    classroom.faculty = faculty
                    classroom.name = name
                    classroom.description = description
                    classroom.status = status
                    classroom.save()

            classroom_firestore_map[doc_id] = classroom or models.Classroom.objects.filter(firestore_id=doc_id).first()

            # Enroll students
            students = doc.get("students", [])
            if not dry_run and classroom:
                for s in students:
                    student_email = s.get("email", "")
                    student = _get_email(identity_by_email, student_email)
                    if student:
                        models.ClassroomStudent.objects.get_or_create(
                            classroom=classroom, student=student
                        )
                    else:
                        issues.null_fk("classrooms", doc_id, f"student:{student_email}", "identity not found")

            issues.migrated("classrooms")

        self.stdout.write(f"  Classrooms: {len(classroom_firestore_map)} migrated, {empty_org_classrooms} skipped (no org)")

        # ── Phase 2: Projects ───────────────────────────────────
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 2: Projects --"))
        project_firestore_map: dict[str, models.Project] = {}
        empty_org_projects = 0

        for doc in data.get("projects", []):
            doc_id = doc.get("_id", doc.get("id", doc.get("project_id", "unknown")))
            org_slug = doc.get("orgId", "")
            classroom_id_str = doc.get("classroomId")
            owner_email = doc.get("owner_manager", "")

            # Skip empty orgId — log separately
            if not org_slug:
                issues.log("projects", doc_id, "SKIPPED — no org assigned (empty orgId)")
                empty_org_projects += 1
                continue

            org = org_slug_map.get(org_slug)
            if org is None:
                issues.null_fk("projects", doc_id, "org", f"org '{org_slug}' not found")

            classroom = None
            if classroom_id_str:
                classroom = classroom_firestore_map.get(classroom_id_str)
                if classroom is None:
                    classroom = models.Classroom.objects.filter(firestore_id=classroom_id_str).first()
                if classroom is None:
                    issues.null_fk("projects", doc_id, "classroomId", f"classroom '{classroom_id_str}' not found")

            owner = _get_email(identity_by_email, owner_email)
            if owner is None:
                # Fall back to first team member or mentor if owner is missing
                for tm in doc.get("team_members", []):
                    fallback = _get_email(identity_by_email, tm.get("email", ""))
                    if fallback:
                        owner = fallback
                        break
                if owner is None:
                    for mr in doc.get("mentors", []):
                        fallback = _get_email(identity_by_email, mr.get("email", ""))
                        if fallback:
                            owner = fallback
                            break
                if owner is None and owner_email:
                    issues.null_fk("projects", doc_id, "owner", f"owner email '{owner_email}' not found in Identity")
                elif owner is None:
                    issues.null_fk("projects", doc_id, "owner", "owner email is empty (no fallback found)")

            title = doc.get("title") or doc.get("project_name", "Untitled")
            description = doc.get("description", "")
            start_date = _parse_date(doc.get("start_date"))
            end_date = _parse_date(doc.get("end_date") or doc.get("dueDate"))
            status = doc.get("status", "Draft")
            progress = doc.get("progress", 0)
            attachments = doc.get("attachments", [])

            if start_date is None:
                start_date = date.today()
            if end_date is None:
                end_date = start_date

            project = models.Project.objects.filter(firestore_id=doc_id).first()
            if project is None:
                if not dry_run and org and owner:
                    project = models.Project.objects.create(
                        org=org, classroom=classroom, owner=owner,
                        title=title, description=description,
                        start_date=start_date, end_date=end_date,
                        status=status, progress=progress,
                        attachments=attachments, firestore_id=doc_id,
                    )
                elif not dry_run:
                    issues.skip("projects", doc_id, "missing required org or owner FK")
                    continue
                else:
                    self.stdout.write(f"  [DRY] Would create Project: {title}")
                    project = DryRunStub(id=doc_id, firestore_id=doc_id, org_id=org.id if org else None, owner_id=owner.id if owner else None, title=title)
            else:
                if not dry_run:
                    project.org = org or project.org
                    project.owner = owner or project.owner
                    project.classroom = classroom
                    project.title = title
                    project.description = description
                    project.start_date = start_date
                    project.end_date = end_date
                    project.status = status
                    project.progress = progress
                    project.attachments = attachments
                    project.save()

            project_firestore_map[doc_id] = project or models.Project.objects.filter(firestore_id=doc_id).first()

            # Migrate team_members → ProjectMember
            for tm in doc.get("team_members", []):
                member_email = tm.get("email", "")
                member = _get_email(identity_by_email, member_email)
                if member and project:
                    if not dry_run:
                        models.ProjectMember.objects.get_or_create(
                            project=project, member=member,
                            defaults={
                                "role": tm.get("role", "Contributor"),
                                "department": tm.get("department", ""),
                                "joined_at": _parse_date(tm.get("joined_date")) or date.today(),
                            },
                        )
                elif member_email:
                    issues.null_fk("projects", doc_id, f"team_member:{member_email}", "identity not found")

            # Migrate mentors → ProjectMentor
            for mr in doc.get("mentors", []):
                mentor_email = mr.get("email", "")
                mentor = _get_email(identity_by_email, mentor_email)
                if mentor and project:
                    if not dry_run:
                        models.ProjectMentor.objects.get_or_create(
                            project=project, mentor=mentor,
                            defaults={
                                "designation": mr.get("designation", ""),
                                "department": mr.get("department", ""),
                                "expertise": mr.get("expertise", ""),
                            },
                        )
                elif mentor_email:
                    issues.null_fk("projects", doc_id, f"mentor:{mentor_email}", "identity not found")

            issues.migrated("projects")

        self.stdout.write(f"  Projects: {len(project_firestore_map)} migrated, {empty_org_projects} skipped (no org)")

        # ── Phase 3: Milestones ─────────────────────────────────
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 3: Milestones --"))
        milestone_firestore_map: dict[str, models.Milestone] = {}

        for doc in data.get("milestones", []):
            doc_id = doc.get("_id", doc.get("id", doc.get("milestone_id", "unknown")))
            project_id_str = doc.get("project_id", "")
            created_by_email = doc.get("created_by", "")

            project = project_firestore_map.get(project_id_str)
            if project is None:
                project = models.Project.objects.filter(firestore_id=project_id_str).first()
            if project is None:
                issues.skip("milestones", doc_id, f"project '{project_id_str}' not found")
                continue

            created_by = _get_email(identity_by_email, created_by_email)
            if created_by is None:
                # Fall back to project owner
                if hasattr(project, 'owner'):
                    created_by = project.owner
                elif hasattr(project, 'owner_id'):
                    created_by = _get_identity_by_id(identity_by_uid, project.owner_id)

            milestone = models.Milestone.objects.filter(firestore_id=doc_id).first()
            if milestone is None:
                if not dry_run:
                    creator = created_by
                    if creator and not isinstance(creator, DryRunStub):
                        milestone = models.Milestone.objects.create(
                            project=project, created_by=creator,
                            title=doc.get("title", "Untitled"),
                            description=doc.get("description", ""),
                            deadline=_parse_date(doc.get("deadline")) or date.today(),
                            status=doc.get("status", "Pending"),
                            completion_percentage=doc.get("completion_percentage", 0),
                            firestore_id=doc_id,
                        )
                else:
                    self.stdout.write(f"  [DRY] Would create Milestone: {doc.get('title')}")
                    milestone = DryRunStub(id=doc_id, firestore_id=doc_id, project_id=project.id if hasattr(project, 'id') else None)
            else:
                if not dry_run:
                    milestone.title = doc.get("title", milestone.title)
                    milestone.description = doc.get("description", milestone.description)
                    milestone.status = doc.get("status", milestone.status)
                    milestone.completion_percentage = doc.get("completion_percentage", milestone.completion_percentage)
                    milestone.save()

            milestone_firestore_map[doc_id] = milestone or models.Milestone.objects.filter(firestore_id=doc_id).first()
            issues.migrated("milestones")

        self.stdout.write(f"  Milestones: {len(milestone_firestore_map)} migrated")

        # ── Phase 4: Tasks (two-pass) ──────────────────────────
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 4: Tasks --"))
        task_firestore_map: dict[str, models.Task] = {}
        task_docs_by_id: dict[str, dict] = {}
        skipped_tasks = 0

        # Pass 1: Create all task records and build lookup map
        for doc in data.get("tasks", []):
            doc_id = doc.get("_id", doc.get("id", doc.get("task_id", "unknown")))
            project_id_str = doc.get("projectId", "")
            milestone_id_str = doc.get("milestone_id", "")
            assignee_name = doc.get("assignee", "")

            project = project_firestore_map.get(project_id_str)
            if project is None:
                project = models.Project.objects.filter(firestore_id=project_id_str).first()
            if project is None:
                issues.skip("tasks", doc_id, f"project '{project_id_str}' not found")
                skipped_tasks += 1
                continue

            milestone = None
            if milestone_id_str:
                milestone = milestone_firestore_map.get(milestone_id_str)
                if milestone is None:
                    milestone = models.Milestone.objects.filter(firestore_id=milestone_id_str).first()
                if milestone is None:
                    issues.null_fk("tasks", doc_id, "milestone_id", f"milestone '{milestone_id_str}' not found")

            # Resolve assignee: email -> exact name -> fuzzy name -> null
            assignee = _resolve_assignee(assignee_name, identity_by_email, identity_by_name)
            if assignee is None and assignee_name:
                issues.null_fk("tasks", doc_id, "assignee", f"assignee '{assignee_name}' not found")

            task = models.Task.objects.filter(firestore_id=doc_id).first()
            if task is None:
                if not dry_run:
                    task = models.Task.objects.create(
                        project=project, milestone=milestone, assignee=assignee,
                        title=doc.get("title") or doc.get("task_name", "Untitled"),
                        description=doc.get("description", ""),
                        priority=doc.get("priority", "Medium"),
                        deadline=_parse_date(doc.get("deadline") or doc.get("dueDate")) or date.today(),
                        status=doc.get("status", "To Do"),
                        attachments=doc.get("attachments", []),
                        firestore_id=doc_id,
                    )
                else:
                    self.stdout.write(f"  [DRY] Would create Task: {doc.get('title')}")
                    task = DryRunStub(id=doc_id, firestore_id=doc_id, project_id=project.id if hasattr(project, 'id') else None, milestone_id=milestone.id if milestone and hasattr(milestone, 'id') else None)
            else:
                if not dry_run:
                    task.title = doc.get("title") or doc.get("task_name", task.title)
                    task.description = doc.get("description", task.description)
                    task.priority = doc.get("priority", task.priority)
                    task.status = doc.get("status", task.status)
                    task.save()

            task_firestore_map[doc_id] = task or models.Task.objects.filter(firestore_id=doc_id).first()
            task_docs_by_id[doc_id] = doc
            issues.migrated("tasks")

        # Pass 2: Resolve dependencies (all tasks now in task_firestore_map)
        dependency_issues = 0
        for doc_id, doc in task_docs_by_id.items():
            task = task_firestore_map.get(doc_id)
            for dep_id_str in doc.get("dependencies", []):
                dep_task = task_firestore_map.get(dep_id_str)
                if dep_task is None:
                    dep_task = models.Task.objects.filter(firestore_id=dep_id_str).first()
                if dep_task and task and not dry_run:
                    models.TaskDependency.objects.get_or_create(
                        from_task=dep_task, to_task=task
                    )
                elif dep_id_str:
                    issues.null_fk("tasks", doc_id, f"dependency:{dep_id_str}", "dependency task not found")
                    dependency_issues += 1

        self.stdout.write(f"  Tasks: {len(task_firestore_map)} migrated, {skipped_tasks} skipped, {dependency_issues} broken deps")

        # ── Phase 5: Everything else ────────────────────────────
        self.stdout.write(self.style.HTTP_INFO("\n-- Phase 5: Comments, Feedback, Logs, Meetings, Notifications, Evaluations, Templates --"))

        # Comments
        for doc in data.get("comments", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            project_id_str = doc.get("project_id", "")
            author_ref = doc.get("author", "")

            project = project_firestore_map.get(project_id_str) or models.Project.objects.filter(firestore_id=project_id_str).first()
            author = _resolve_assignee(author_ref, identity_by_email, identity_by_name)

            if project and author:
                if not models.Comment.objects.filter(firestore_id=doc_id).exists():
                    if not dry_run:
                        models.Comment.objects.create(
                            project=project, author=author,
                            task_id=None, milestone_id=None,
                            message=doc.get("message", ""),
                            attachment=doc.get("attachment", ""),
                            firestore_id=doc_id,
                        )
                    else:
                        self.stdout.write(f"  [DRY] Would create Comment on project {project.title}")
                issues.migrated("comments")
            else:
                missing = []
                if not project:
                    missing.append(f"project '{project_id_str}'")
                if not author:
                    missing.append(f"author '{author_ref}'")
                issues.skip("comments", doc_id, f"{' and '.join(missing)} not found")

        # MentorFeedback
        for doc in data.get("feedback", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            project_id_str = doc.get("project_id", "")
            mentor_ref = doc.get("mentor_id", "")

            project = project_firestore_map.get(project_id_str) or models.Project.objects.filter(firestore_id=project_id_str).first()
            mentor = _resolve_assignee(mentor_ref, identity_by_email, identity_by_name)

            if project and mentor:
                if not models.MentorFeedback.objects.filter(firestore_id=doc_id).exists():
                    if not dry_run:
                        models.MentorFeedback.objects.create(
                            mentor=mentor, project=project,
                            feedback_text=doc.get("feedback_text", ""),
                            rating=doc.get("rating", 0),
                            risk_flag=doc.get("risk_flag", "Low Risk"),
                            firestore_id=doc_id,
                        )
                    else:
                        self.stdout.write(f"  [DRY] Would create Feedback on project {project.title}")
                issues.migrated("feedback")
            else:
                issues.skip("feedback", doc_id, "project or mentor not found")

        # WeeklyLogs
        for doc in data.get("logs", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            project_id_str = doc.get("projectId", "")
            author_ref = doc.get("author", "")

            project = project_firestore_map.get(project_id_str) or models.Project.objects.filter(firestore_id=project_id_str).first()
            author = _resolve_assignee(author_ref, identity_by_email, identity_by_name)

            if project and author:
                if not models.WeeklyLog.objects.filter(firestore_id=doc_id).exists():
                    if not dry_run:
                        models.WeeklyLog.objects.create(
                            project=project, author=author,
                            week_number=doc.get("weekNumber", 0),
                            date=_parse_date(doc.get("date")) or date.today(),
                            content=doc.get("content", ""),
                            status=doc.get("status", "pending"),
                            feedback=doc.get("feedback", ""),
                            firestore_id=doc_id,
                        )
                    else:
                        self.stdout.write(f"  [DRY] Would create WeeklyLog on project {project.title}")
                issues.migrated("logs")
            else:
                issues.skip("logs", doc_id, "project or author not found")

        # Meetings
        for doc in data.get("meetings", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            project_id_str = doc.get("projectId", "")

            project = project_firestore_map.get(project_id_str) or models.Project.objects.filter(firestore_id=project_id_str).first()

            if project:
                if not models.Meeting.objects.filter(firestore_id=doc_id).exists():
                    if not dry_run:
                        meeting = models.Meeting.objects.create(
                            project=project,
                            title=doc.get("title", ""),
                            date=_parse_datetime(doc.get("date")) or timezone.now(),
                            link=doc.get("link", ""),
                            status=doc.get("status", "Scheduled"),
                            minutes=doc.get("minutes", ""),
                            next_steps=doc.get("nextSteps", ""),
                            firestore_id=doc_id,
                        )
                        for attendee_str in doc.get("attendees", []):
                            attendee = _resolve_assignee(attendee_str, identity_by_email, identity_by_name)
                            if attendee:
                                models.MeetingAttendee.objects.create(
                                    meeting=meeting, identity=attendee
                                )
                            elif attendee_str:
                                issues.null_fk("meetings", doc_id, f"attendee:{attendee_str}", "identity not found")
                    else:
                        self.stdout.write(f"  [DRY] Would create Meeting: {doc.get('title')}")
                        for attendee_str in doc.get("attendees", []):
                            attendee = _resolve_assignee(attendee_str, identity_by_email, identity_by_name)
                            if not attendee and attendee_str:
                                issues.null_fk("meetings", doc_id, f"attendee:{attendee_str}", "identity not found")
                issues.migrated("meetings")
            else:
                issues.skip("meetings", doc_id, "project not found")

        # Notifications
        for doc in data.get("notifications", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            user_id_str = doc.get("userId", "")

            user = _get_email(identity_by_email, user_id_str) or _get_identity_by_id(identity_by_uid, user_id_str)

            if user:
                if not models.Notification.objects.filter(firestore_id=doc_id).exists():
                    if not dry_run:
                        models.Notification.objects.create(
                            user=user,
                            title=doc.get("title", ""),
                            message=doc.get("message", ""),
                            type=doc.get("type", "info"),
                            read=doc.get("read", False),
                            link=doc.get("link", ""),
                            firestore_id=doc_id,
                        )
                    else:
                        self.stdout.write(f"  [DRY] Would create Notification: {doc.get('title')}")
                issues.migrated("notifications")
            else:
                issues.skip("notifications", doc_id, f"user '{user_id_str}' not found")

        # Evaluations
        for doc in data.get("evaluations", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            project_id_str = doc.get("projectId", "")
            student_id_str = doc.get("studentId", "")
            mentor_id_str = doc.get("mentorId", "")

            project = project_firestore_map.get(project_id_str) or models.Project.objects.filter(firestore_id=project_id_str).first()
            student = _get_email(identity_by_email, student_id_str) or _get_identity_by_id(identity_by_uid, student_id_str)
            mentor = _get_email(identity_by_email, mentor_id_str) or _get_identity_by_id(identity_by_uid, mentor_id_str)

            if project and student and mentor:
                if not models.Evaluation.objects.filter(firestore_id=doc_id).exists():
                    if not dry_run:
                        models.Evaluation.objects.create(
                            project=project, student=student, mentor=mentor,
                            communication_score=doc.get("communicationScore", 0),
                            execution_score=doc.get("executionScore", 0),
                            quality_score=doc.get("qualityScore", 0),
                            final_grade=doc.get("finalGrade", ""),
                            comments=doc.get("comments", ""),
                            firestore_id=doc_id,
                        )
                    else:
                        self.stdout.write(f"  [DRY] Would create Evaluation for student {student_id_str}")
                issues.migrated("evaluations")
            else:
                issues.skip("evaluations", doc_id, "project, student, or mentor not found")

        # Templates
        for doc in data.get("templates", []):
            doc_id = doc.get("_id", doc.get("id", "unknown"))
            org_slug = doc.get("orgId")

            org = None
            if org_slug:
                org = org_slug_map.get(org_slug)

            if not models.Template.objects.filter(firestore_id=doc_id).exists():
                if not dry_run:
                    models.Template.objects.create(
                        org=org,
                        title=doc.get("title", ""),
                        description=doc.get("description", ""),
                        phases=doc.get("phases", []),
                        milestones=doc.get("milestones", []),
                        firestore_id=doc_id,
                    )
                else:
                    self.stdout.write(f"  [DRY] Would create Template: {doc.get('title')}")
            issues.migrated("templates")

        # ── Summary ─────────────────────────────────────────────
        self.stdout.write(self.style.HTTP_INFO("\n" + "=" * 60))
        self.stdout.write(self.style.HTTP_INFO("  MIGRATION SUMMARY"))
        self.stdout.write(self.style.HTTP_INFO("=" * 60))
        total_read = 0
        total_migrated = 0
        total_nulled = 0
        total_skipped = 0
        total_errors = 0

        for coll in COLLECTIONS:
            s = issues.stats.get(coll, {})
            r = s.get("read", 0)
            m = s.get("migrated", 0)
            n = s.get("nulled", 0)
            k = s.get("skipped", 0)
            e = s.get("errors", 0)
            total_read += r
            total_migrated += m
            total_nulled += n
            total_skipped += k
            total_errors += e
            if r > 0:
                self.stdout.write(f"  {coll:<16} read={r:<6} migrated={m:<6} nulled_fk={n:<5} skipped={k} errors={e}")

        self.stdout.write(self.style.HTTP_INFO("-" * 60))
        self.stdout.write(f"  {'TOTAL':<16} read={total_read:<6} migrated={total_migrated:<6} nulled_fk={total_nulled:<5} skipped={total_skipped} errors={total_errors}")

        if dry_run:
            self.stdout.write(self.style.WARNING("\n  [!] DRY RUN - no data was written to Postgres"))
        else:
            self.stdout.write(self.style.SUCCESS("\n  [OK] Migration complete - data written to Postgres"))

        # Write issues report
        report = issues.report(output_path)
        if report:
            self.stdout.write(self.style.WARNING(f"\n  Issues report written to: {output_path}"))
            self.stdout.write(self.style.WARNING(f"  Total issues: {len(issues.issues)}"))
        else:
            self.stdout.write(self.style.SUCCESS("\n  No issues found — all references resolved cleanly"))
