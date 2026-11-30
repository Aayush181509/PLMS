"""
Seed the Kings College "Project Mentorship" class from the cohort coaching sheet.

Usage (dev stack, the repo's seed/ folder is mounted at /seed):

    docker compose exec backend python manage.py seed_mentorship \
        "/seed/Cohort 6 Coaching Session (Cohort 5).xlsx" --password 'ChangeMe#123'

What it creates (idempotent — re-running updates instead of duplicating):
  * Organization "Kings College" (slug kings-college) + an organization login
  * A Tech-department faculty login and the "Project Mentorship" classroom
  * Mentor accounts (from the "Assigned Mentor" column)
  * One project per team, with members, mentor and the team's problem/idea/stack
  * One completed meeting per team per coaching session, carrying the
    "done / way forward" notes as minutes and the mentor feedback as next steps

Privacy: student/mentor names come from the sheet, but emails are generated
(firstname.lastname@kings.edu.np) and phone numbers are never read. The sheet
itself lives in the git-ignored seed/ folder.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.auth.models import Credential, Identity
from apps.core import models

EMAIL_DOMAIN = "kings.edu.np"
ORG_SLUG = "kings-college"
ORG_NAME = "Kings College"
DEPARTMENT = "Tech"
SEED_PREFIX = "seed-mentorship"

# Canonical team key -> every spelling used across the sheets.
TEAM_ALIASES = {
    "ace": ["ace", "team ace"],
    "utopia": ["utopia"],
    "clove": ["clove", "clove (food waste managemnt)"],
    "matchflow": ["matchflow"],
    "marvels": ["marvels", "the marvels", "the marvels ( aged care )"],
    "nex": ["team nex", "teamnex"],
    "niwas": ["niwas", "housing system", "housing management"],
    "dominators": ["the dominators", "the dominator", "the dominator ª"],
    "investment": ["investment management system", "mentors"],
}
ALIAS_TO_KEY = {alias: key for key, aliases in TEAM_ALIASES.items() for alias in aliases}

# Product names / titles for each team (the sheet's ideas name the product).
PROJECT_TITLES = {
    "ace": "Śobhana — Beauty Services Marketplace (Team Ace)",
    "utopia": "Utopia — Roadside Assistance Platform",
    "clove": "CareConnect — Donation Platform (Team Clove)",
    "matchflow": "MatchFlow — Esports Tournament Management",
    "marvels": "CareSathi — Elder Care Platform (Team Marvels)",
    "nex": "University Mental Health Support System (Team Nex)",
    "niwas": "Niwas — Residential Community Management",
    "dominators": "Client-Centric Stock Investment Advisor (The Dominators)",
    "investment": "Investment Management System",
}

# Teams that appear only in the coaching sheets (not in "Team Formation").
EXTRA_TEAMS = {
    "dominators": {
        "name": "The Dominators",
        "members": ["Himanshu Osti", "Ayush Karki", "Apurva Timilsina"],
        "problem": "Investors lack client-centric, trustworthy stock investment advice.",
        "idea": "A client-centric stock investment advisory service, validated by talking to brokers.",
        "stack": "",
        "mentor": "",
    },
    "investment": {
        "name": "Investment Management System",
        "members": ["Laxman Mahato", "Dibya Singh Thapa", "Abiral Ayer"],
        "problem": "",
        "idea": "Investment management system (draft created; team later dropped out).",
        "stack": "",
        "mentor": "",
    },
}

# Coaching sheets: sheet title -> (session number, column indexes).
# Columns are 0-based: time, team, minutes ("done / way forward"), next steps (feedback).
SESSION_SHEETS = {
    "First Coaching Session": (1, {"time": 1, "team": 2, "minutes": None, "next": None}),
    "Second Coaching Session": (2, {"time": 1, "team": 2, "minutes": None, "next": 6}),
    "third Coaching": (3, {"time": 0, "team": 1, "minutes": 5, "next": 6}),
    "final Coaching": (4, {"time": 0, "team": 1, "minutes": 5, "next": 6}),
}

NAME_FIXES = {"aaysuh regmi": "Aayush Regmi"}


@dataclass
class Team:
    key: str
    name: str
    members: list[str]
    problem: str = ""
    idea: str = ""
    stack: str = ""
    mentor: str = ""
    dropped: bool = False
    sessions: dict[int, dict] = field(default_factory=dict)


def _clean(value) -> str:
    if value is None:
        return ""
    return re.sub(r"[ \t]+", " ", str(value)).strip()


def _team_key(raw: str) -> str | None:
    return ALIAS_TO_KEY.get(_clean(raw).lower())


def _person(raw: str) -> str:
    name = _clean(raw)
    return NAME_FIXES.get(name.lower(), name)


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _email_for(full_name: str) -> str:
    parts = [p for p in re.split(r"[^a-z]+", _ascii(full_name).lower()) if p]
    local = f"{parts[0]}.{parts[-1]}" if len(parts) > 1 else parts[0]
    return f"{local}@{EMAIL_DOMAIN}"


def _slot_start(raw: str) -> time:
    match = re.match(r"\s*(\d{1,2}):(\d{2})", _clean(raw))
    if not match:
        return time(9, 0)
    return time(int(match.group(1)), int(match.group(2)))


def load_teams(xlsx_path: Path) -> dict[str, Team]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover
        raise CommandError("openpyxl is required: pip install openpyxl") from exc

    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    sheets = {ws.title.strip(): ws for ws in wb.worksheets}
    if "Team Formation" not in sheets:
        raise CommandError("Sheet 'Team Formation' not found in workbook.")

    teams: dict[str, Team] = {}
    for row in sheets["Team Formation"].iter_rows(min_row=2, values_only=True):
        if not row or not _clean(row[1]):
            continue
        key = _team_key(row[1])
        if key is None:
            raise CommandError(f"Unknown team name in Team Formation: {row[1]!r} — add it to TEAM_ALIASES.")
        members = [_person(row[i]) for i in (2, 5, 8) if _clean(row[i])]
        teams[key] = Team(
            key=key,
            name=_clean(row[1]),
            members=members,
            problem=_clean(row[11]),
            idea=_clean(row[12]),
            stack=_clean(row[13]),
            mentor=_person(row[15]),
        )

    for key, extra in EXTRA_TEAMS.items():
        teams.setdefault(key, Team(key=key, **extra))

    # Some session rows leave the team name blank but name the leader.
    leader_to_key = {t.members[0].lower(): t.key for t in teams.values() if t.members}

    for title, (number, cols) in SESSION_SHEETS.items():
        ws = sheets.get(title)
        if ws is None:
            continue
        for row in ws.iter_rows(values_only=True):
            row = list(row) + [None] * 10
            key = _team_key(row[cols["team"]])
            if key is None and not _clean(row[cols["team"]]):
                key = leader_to_key.get(_person(row[cols["team"] + 1]).lower())
            if key is None:
                continue
            if any(_clean(c).lower().startswith("dropp") for c in row):
                # The row only records that the team dropped out — no session held.
                teams[key].dropped = True
                continue
            teams[key].sessions[number] = {
                "start": _slot_start(row[cols["time"]]),
                "minutes": _clean(row[cols["minutes"]]) if cols["minutes"] is not None else "",
                "next": _clean(row[cols["next"]]) if cols["next"] is not None else "",
            }
    return teams


class Command(BaseCommand):
    help = "Seed Kings College Project Mentorship data from the cohort coaching workbook (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("xlsx", help="Path to the cohort coaching .xlsx workbook")
        parser.add_argument("--password", required=True, help="Password for every seeded account")
        parser.add_argument(
            "--first-session",
            default=None,
            help="Date of the first coaching session (YYYY-MM-DD). Sessions are a week apart. "
                 "Default: 4 weeks before today.",
        )
        parser.add_argument("--dry-run", action="store_true", help="Parse and print the plan only")

    # -- helpers -----------------------------------------------------------

    def _identity(self, email: str, name: str, role: str, password_hash: str) -> Identity:
        ident, created = Identity.objects.get_or_create(
            email=email,
            defaults={
                "name": name, "role": role, "org_id": ORG_SLUG,
                "is_active": True, "email_verified": True, "account_status": "ACTIVE",
            },
        )
        if not created:
            changed = []
            for attr, value in (("name", name), ("role", role), ("org_id", ORG_SLUG)):
                if getattr(ident, attr) != value:
                    setattr(ident, attr, value)
                    changed.append(attr)
            if changed:
                ident.save(update_fields=changed + ["updated_at"])
        Credential.objects.get_or_create(
            identity=ident, credential_type="PASSWORD", defaults={"secret_hash": password_hash}
        )
        self.counts["accounts"] += int(created)
        return ident

    def _upsert(self, model, key: str, **fields):
        obj, created = model.objects.update_or_create(firestore_id=f"{SEED_PREFIX}:{key}", defaults=fields)
        self.counts[model.__name__] = self.counts.get(model.__name__, 0) + int(created)
        return obj

    # -- main --------------------------------------------------------------

    def handle(self, *args, **opts):
        xlsx = Path(opts["xlsx"])
        if not xlsx.is_file():
            raise CommandError(f"Workbook not found: {xlsx}")
        teams = load_teams(xlsx)

        first = (
            date.fromisoformat(opts["first_session"])
            if opts["first_session"]
            else timezone.localdate() - timedelta(weeks=4)
        )

        self.stdout.write(f"Parsed {len(teams)} teams from {xlsx.name}:")
        for t in teams.values():
            flag = " [dropped]" if t.dropped else ""
            self.stdout.write(
                f"  - {t.name}{flag}: {len(t.members)} members, mentor={t.mentor or '—'}, "
                f"sessions={sorted(t.sessions)}"
            )
        if opts["dry_run"]:
            self.stdout.write(self.style.WARNING("Dry run — nothing written."))
            return

        if len(opts["password"] or "") < 12:
            raise CommandError("--password must be at least 12 characters (matches the login password policy).")
        self.counts = {"accounts": 0}
        password_hash = make_password(opts["password"])
        with transaction.atomic():
            self._seed(teams, first, password_hash)

        summary = ", ".join(f"{k}: {v}" for k, v in self.counts.items())
        self.stdout.write(self.style.SUCCESS(f"Done. Newly created — {summary}"))
        self.stdout.write(
            f"Logins use the --password you passed. Org login: kings@{EMAIL_DOMAIN}, "
            f"faculty: faculty.tech@{EMAIL_DOMAIN}, students/mentors: firstname.lastname@{EMAIL_DOMAIN}"
        )

    def _seed(self, teams: dict[str, Team], first: date, password_hash: str) -> None:
        org = models.Organization.objects.filter(slug=ORG_SLUG).first()
        if org is None:
            org = models.Organization.objects.create(
                name=ORG_NAME, slug=ORG_SLUG, is_verified=True, firestore_id=f"{SEED_PREFIX}:org"
            )
        elif not org.is_verified or org.is_revoked:
            org.is_verified, org.is_revoked = True, False
            org.save(update_fields=["is_verified", "is_revoked", "updated_at"])

        self._identity(f"kings@{EMAIL_DOMAIN}", ORG_NAME, "organization", password_hash)
        faculty = self._identity(f"faculty.tech@{EMAIL_DOMAIN}", "Tech Department Faculty", "faculty", password_hash)

        classroom = self._upsert(
            models.Classroom, "classroom",
            org=org, faculty=faculty, name="Project Mentorship",
            description=f"{DEPARTMENT} Department — BSIT & BSCS programs. Cohort 5 project mentorship.",
            status=models.ClassroomStatus.ACTIVE,
        )

        semester_start = first - timedelta(weeks=1)
        semester_end = first + timedelta(weeks=16)

        for team in teams.values():
            students = [
                self._identity(_email_for(n), n, "student", password_hash) for n in team.members
            ]
            mentor = (
                self._identity(_email_for(team.mentor), team.mentor, "mentor", password_hash)
                if team.mentor else None
            )
            for s in students:
                models.ClassroomStudent.objects.get_or_create(classroom=classroom, student=s)

            description_parts = []
            if team.problem:
                description_parts.append(f"Problem: {team.problem}")
            if team.idea:
                description_parts.append(f"Idea: {team.idea}")
            if team.stack:
                description_parts.append(f"Tech stack: {team.stack}")
            description_parts.append(f"Team: {team.name}")

            project = self._upsert(
                models.Project, f"project:{team.key}",
                org=org, classroom=classroom, owner=faculty,
                title=PROJECT_TITLES.get(team.key, team.name),
                description="\n\n".join(description_parts),
                start_date=semester_start, end_date=semester_end,
                status=models.ProjectStatus.CANCELLED if team.dropped else models.ProjectStatus.IN_PROGRESS,
            )

            for i, s in enumerate(students):
                models.ProjectMember.objects.update_or_create(
                    project=project, member=s,
                    defaults={
                        "role": models.ProjectMemberRole.LEAD if i == 0 else models.ProjectMemberRole.CONTRIBUTOR,
                        "department": DEPARTMENT,
                        "joined_at": semester_start,
                    },
                )
            if mentor:
                models.ProjectMentor.objects.update_or_create(
                    project=project, mentor=mentor,
                    defaults={"designation": "Mentor", "department": DEPARTMENT},
                )

            for number, session in sorted(team.sessions.items()):
                day = first + timedelta(weeks=number - 1)
                when = timezone.make_aware(datetime.combine(day, session["start"]))
                meeting = self._upsert(
                    models.Meeting, f"meeting:{team.key}:{number}",
                    project=project,
                    title=f"Coaching Session {number}",
                    date=when,
                    status=models.MeetingStatus.COMPLETED,
                    minutes=session["minutes"],
                    next_steps=session["next"],
                )
                for person in students + ([mentor] if mentor else []):
                    models.MeetingAttendee.objects.get_or_create(meeting=meeting, identity=person)
