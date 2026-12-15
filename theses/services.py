"""Rules for thesis and dissertation tracking. Views and commands call these; nothing else changes the records."""

from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from students.models import ProgramEnrollment

from .models import FinalProject, Stage, Submission, ThesisSettings


class ThesisError(Exception):
    pass


def _add_months(day, months):
    month = day.month - 1 + months
    return date(day.year + month // 12, month % 12 + 1, 1)


def default_due_date(kind, start=None, settings=None):
    """The first due date (Feb 1 by default) at least N months after the student started."""
    settings = settings or ThesisSettings.load()
    start = start or timezone.localdate()
    months = settings.dissertation_months if kind == "dissertation" else settings.thesis_months
    earliest = _add_months(start, months) if months else start
    due = date(earliest.year, settings.due_month, settings.due_day)
    if due < earliest:
        due = date(earliest.year + 1, settings.due_month, settings.due_day)
    return due


def project_for(enrollment, create=True):
    """The enrollment's thesis or dissertation record, made the first time it's needed."""
    kind = enrollment.program.final_project
    if not kind:
        return None
    try:
        return enrollment.thesis
    except FinalProject.DoesNotExist:
        if not create:
            return None
    project = FinalProject.objects.create(
        enrollment=enrollment, kind=kind,
        due_date=default_due_date(kind, enrollment.started_on or (enrollment.start_term.first_class_date if enrollment.start_term else None)),
    )
    if enrollment.final_project_approved_on:
        # Approved before tracking began (e.g. imported from the old record system).
        project.status = FinalProject.Status.APPROVED
        project.approved_on = enrollment.final_project_approved_on
        project.save(update_fields=["status", "approved_on"])
    return project


def ensure_projects():
    """Makes the record for every active master's and doctoral enrollment that lacks one."""
    made = 0
    missing = ProgramEnrollment.objects.filter(
        status=ProgramEnrollment.Status.ACTIVE, thesis__isnull=True,
    ).exclude(program__final_project="").select_related("program", "start_term")
    for enrollment in missing:
        project_for(enrollment)
        made += 1
    return made


@dataclass
class StageRow:
    stage: Stage
    due: date
    latest: Submission | None
    state: str          # "approved", "pending", "returned", "not_started"
    is_current: bool
    overdue: bool

    @property
    def state_display(self):
        return {"approved": "Approved", "pending": "Waiting for review", "returned": "Returned for changes",
                "not_started": "Not started"}[self.state]


def stage_due(project, stage):
    return project.due_date - timedelta(days=stage.days_before_due)


def progress(project, today=None):
    """One row per stage, in order, with the latest work handed in and whether it's the current stage."""
    today = today or timezone.localdate()
    subs = {}
    for s in project.submissions.select_related("stage", "decided_by", "submitted_by").order_by("submitted_at", "id"):
        subs.setdefault(s.stage_id, []).append(s)
    rows, current_found = [], project.status != FinalProject.Status.IN_PROGRESS
    for stage in project.stages():
        mine = subs.get(stage.pk, [])
        approved = any(s.status == Submission.Status.APPROVED for s in mine)
        latest = mine[-1] if mine else None
        state = "approved" if approved else (latest.status if latest else "not_started")
        is_current = not approved and not current_found
        if is_current:
            current_found = True
        due = stage_due(project, stage)
        rows.append(StageRow(stage, due, latest, state, is_current, overdue=is_current and state != "pending" and due < today))
    return rows


def current_stage(project):
    for row in progress(project):
        if row.is_current:
            return row
    return None


def is_overdue(project, today=None):
    return any(r.overdue for r in progress(project, today))


def max_upload_bytes():
    return ThesisSettings.load().max_upload_mb * 1024 * 1024


@transaction.atomic
def submit(project, user, file=None, proposed_title="", note=""):
    """Hand in work for the current stage. Staff may hand in for a student (e.g. a paper copy)."""
    project = FinalProject.objects.select_for_update().get(pk=project.pk)
    if project.status != FinalProject.Status.IN_PROGRESS:
        raise ThesisError(f"This {project.kind} is {project.get_status_display().lower()}; nothing more can be handed in.")
    row = current_stage(project)
    if row is None:
        raise ThesisError("Every stage is already approved.")
    if row.state == "pending":
        raise ThesisError(f"Your {row.stage.name.lower()} is already waiting for review.")
    stage = row.stage
    if stage.needs_file and not file:
        raise ThesisError(f"Upload your file for: {stage.name}.")
    if stage.asks_for_title and not proposed_title.strip():
        raise ThesisError("Type the title you propose.")
    if file and file.size > max_upload_bytes():
        raise ThesisError(f"Files can be at most {ThesisSettings.load().max_upload_mb} MB.")
    submission = Submission(project=project, stage=stage, proposed_title=proposed_title.strip(), note=note.strip(),
                            submitted_by=user)
    if file:
        submission.file_name = file.name[:255]
        submission.file = file
    submission.full_clean(exclude=["project", "stage"])
    submission.save()
    return submission


@transaction.atomic
def decide(submission, user, approve, feedback="", on_date=None):
    """Approve or return work. Approving the last stage approves the whole thesis or dissertation."""
    submission = Submission.objects.select_for_update().select_related("project__enrollment", "stage").get(pk=submission.pk)
    if submission.status != Submission.Status.PENDING:
        raise ThesisError("This work has already been reviewed.")
    if not approve and not feedback.strip():
        raise ThesisError("Say what needs to change before returning it.")
    project = submission.project
    submission.status = Submission.Status.APPROVED if approve else Submission.Status.RETURNED
    submission.feedback = feedback.strip()
    submission.decided_by = user
    submission.decided_at = timezone.now()
    submission.save()
    if approve:
        if submission.stage.asks_for_title and submission.proposed_title:
            project.title = submission.proposed_title
        if current_stage(project) is None:
            day = on_date or timezone.localdate()
            project.status = FinalProject.Status.APPROVED
            project.approved_on = day
            enrollment = project.enrollment
            enrollment.final_project_approved_on = day
            enrollment.save(update_fields=["final_project_approved_on"])
        project.save()
    return submission


def can_view(user, project):
    if user.has_perm("theses.view_any_final_project") or user.has_perm("theses.approve_final_project"):
        return True
    student = project.enrollment.student
    if student.user_id == user.pk:
        return True
    return student.advisor_id == user.pk and user.has_perm("records.view_advisee_record")


def can_approve(user):
    return user.has_perm("theses.approve_final_project")
