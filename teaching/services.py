"""
Teaching rules: who may see and run a course page, how the course percent and
letter grade are worked out, attendance flags, final grades and Incompletes.

Views call these functions; they never change grades or attendance directly,
so every rule and every audit record happens in one place.
"""

import re
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from academics import grades
from billing import services as billing
from registration.models import Registration

from .models import (
    Attendance, AttendanceFlag, ClassSession, FinalGradeSubmission, GradeChange, Incomplete, Submission,
    TeachingSettings,
)

HUNDRED = Decimal("100")
INCOMPLETE_MAX_EXTENSION_DAYS = 365   # the Dean may extend an Incomplete up to 1 year after the term ends

# Grades an instructor may give at the end of the term.
FINAL_GRADE_CHOICES = [grades.A, grades.B, grades.C, grades.D, grades.F, grades.S, grades.U, grades.I]


class TeachingError(Exception):
    """A rule stops this action. The message is shown to the person."""


# ---------------------------------------------------------------- access

def can_teach(user, section):
    """The section's instructor, or the Dean / Administrator."""
    if not user.is_authenticated:
        return False
    return section.instructor_id == user.id or user.has_perm("teaching.manage_any_section")


def can_override_locks(user):
    """The Dean and Administrator may change parts of a section that its master course locked."""
    return user.is_authenticated and user.has_perm("masters.override_master_locks")


def locked_parts(user, page):
    """The course page parts this user may not change in this section (none for the Dean/Administrator)."""
    if page is None or can_override_locks(user):
        return []
    return list(page.locked_fields or [])


def student_registration(user, section):
    """The user's registration in this section, if they are a registered student in it."""
    student = getattr(user, "student", None)
    if student is None:
        return None
    return section.registrations.filter(student=student, status=Registration.Status.REGISTERED).first()


def roster(section):
    """Students currently registered (not dropped or withdrawn), by last name."""
    return list(
        section.registrations.filter(status=Registration.Status.REGISTERED)
        .select_related("student__user")
        .order_by("student__user__last_name", "student__user__first_name")
    )


# ---------------------------------------------------------------- grades

def round_percent(value):
    """Round to the nearest whole percent, halves up (89.5 -> 90), as the catalog requires."""
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def letter_for(percent, settings=None):
    settings = settings or TeachingSettings.load()
    if percent is None:
        return ""
    if percent >= settings.a_min:
        return grades.A
    if percent >= settings.b_min:
        return grades.B
    if percent >= settings.c_min:
        return grades.C
    if percent >= settings.d_min:
        return grades.D
    return grades.F


@dataclass
class CourseGrade:
    percent: int | None = None          # rounded; None until something is graded
    exact: Decimal | None = None
    letter: str = ""
    graded: int = 0
    ungraded: int = 0                   # published assignments with no score yet
    category_percents: dict = field(default_factory=dict)


def course_grade(registration, assignments=None, submissions=None, settings=None):
    """
    The student's running course percent.

    With grade categories: each category's percent (points earned / points possible in it)
    times its weight, re-scaled over the categories that have something graded.
    Without categories: total points earned / total points possible.
    Only graded, published, non-excused work counts; ungraded work is left out (enter a 0 for missing work).
    """
    settings = settings or TeachingSettings.load()
    section = registration.section
    if assignments is None:
        assignments = list(section.assignments.filter(is_published=True).select_related("category"))
    if submissions is None:
        submissions = {s.assignment_id: s for s in registration.submissions.all()}

    earned = {}
    possible = {}
    result = CourseGrade()
    for assignment in assignments:
        if not assignment.is_published:
            continue
        sub = submissions.get(assignment.id)
        if sub is None or not sub.is_graded:
            result.ungraded += 1
            continue
        if sub.is_excused:
            continue
        result.graded += 1
        key = assignment.category_id
        earned[key] = earned.get(key, Decimal(0)) + sub.score
        possible[key] = possible.get(key, Decimal(0)) + assignment.points

    if not possible:
        return result

    categories = {c.id: c for c in section.grade_categories.all()}
    if categories:
        weighted = Decimal(0)
        weight_used = Decimal(0)
        for key, points in possible.items():
            category = categories.get(key)
            if category is None or category.weight == 0:
                continue    # uncategorized work does not count once categories are set up
            pct = earned[key] / points * HUNDRED
            result.category_percents[key] = pct
            weighted += pct * category.weight
            weight_used += category.weight
        if weight_used == 0:
            return result
        exact = weighted / weight_used
    else:
        exact = sum(earned.values()) / sum(possible.values()) * HUNDRED

    result.exact = exact
    result.percent = round_percent(exact)
    result.letter = letter_for(result.percent, settings)
    return result


def gradebook(section):
    """Rows for the gradebook grid: each student, their scores and their running grade."""
    settings = TeachingSettings.load()
    assignments = list(section.assignments.select_related("category"))
    published = [a for a in assignments if a.is_published]
    students = roster(section)
    subs = {}
    for sub in Submission.objects.filter(assignment__section=section, registration__in=students):
        subs.setdefault(sub.registration_id, {})[sub.assignment_id] = sub
    rows = []
    for registration in students:
        mine = subs.get(registration.id, {})
        rows.append({
            "registration": registration,
            "cells": [mine.get(a.id) for a in assignments],
            "grade": course_grade(registration, published, mine, settings),
        })
    return assignments, rows


def suggested_final_grade(registration, grade=None):
    if registration.is_audit:
        return grades.AU
    grade = grade or course_grade(registration)
    return grade.letter


def grades_are_submitted(section):
    return FinalGradeSubmission.objects.filter(section=section).exists()


def final_grade_visible_to_student(registration):
    """A financial hold holds grades (catalog). The student sees it again once the balance is paid."""
    return bool(registration.grade) and not billing.has_financial_hold(registration.student)


def _log_grade(registration, old, new, user, reason="", percent=None):
    GradeChange.objects.create(
        registration=registration, old_grade=old, new_grade=new, changed_by=user, reason=reason, percent=percent,
    )


def _start_incomplete(registration, earned_grade):
    if earned_grade not in (grades.A, grades.B, grades.C, grades.D, grades.F):
        raise TeachingError(f"{registration.student}: for an Incomplete, choose the grade earned so far (A-F).")
    Incomplete.objects.update_or_create(
        registration=registration,
        defaults={"earned_grade": earned_grade, "deadline": registration.term.incomplete_deadline,
                  "extended_until": None, "resolved_on": None, "resolution": ""},
    )


def _close_incomplete(registration, resolution, on_date=None):
    Incomplete.objects.filter(registration=registration, resolved_on__isnull=True).update(
        resolved_on=on_date or timezone.localdate(), resolution=resolution[:100],
    )


@transaction.atomic
def submit_final_grades(section, entries, user):
    """
    The instructor submits final grades for every registered student at once.
    `entries` maps registration id -> (grade, earned_grade_for_incomplete).
    Audit students always get AU. Withdrawn students already have WP/WF/F and are skipped.
    """
    if not can_teach(user, section):
        raise TeachingError("Only this section's instructor can submit its final grades.")
    if grades_are_submitted(section):
        raise TeachingError("Final grades for this section were already submitted. Ask the Dean to change a grade.")
    students = roster(section)
    if not students:
        raise TeachingError("No students are registered in this section.")
    problems = []
    decided = []
    for registration in students:
        if registration.is_audit:
            decided.append((registration, grades.AU, None))
            continue
        grade, earned = entries.get(registration.id, ("", ""))
        if grade not in FINAL_GRADE_CHOICES:
            problems.append(f"Choose a final grade for {registration.student.user.get_full_name() or registration.student}.")
            continue
        decided.append((registration, grade, earned))
    if problems:
        raise TeachingError(" ".join(problems))

    for registration, grade, earned in decided:
        percent = course_grade(registration).percent if grade != grades.AU else None
        old = registration.grade
        if grade == grades.I:
            _start_incomplete(registration, earned)
        registration.grade = grade
        registration.save(update_fields=["grade", "updated_at"])
        _log_grade(registration, old, grade, user, "Final grade submitted", percent)
    FinalGradeSubmission.objects.create(section=section, submitted_by=user)
    return len(decided)


def can_change_final_grade(user, section):
    if user.has_perm("teaching.change_final_grade"):
        return True
    return TeachingSettings.load().instructors_can_change_submitted_grades and can_teach(user, section)


@transaction.atomic
def change_final_grade(registration, new_grade, user, reason, earned_grade=None):
    """Change a grade after final grades are in. Needs a reason; every change is logged."""
    if not can_change_final_grade(user, registration.section):
        raise TeachingError("Only the Academic Dean or the Administrator can change a submitted grade.")
    reason = (reason or "").strip()
    if not reason:
        raise TeachingError("Give a reason for the grade change.")
    registration = Registration.objects.select_for_update().select_related("section__term").get(pk=registration.pk)
    if registration.is_audit and new_grade != grades.AU:
        raise TeachingError("An audited course can only have AU.")
    allowed = FINAL_GRADE_CHOICES + [grades.WP, grades.WF, grades.AU]
    if new_grade not in allowed:
        raise TeachingError("Choose a valid grade.")
    old = registration.grade
    if old == new_grade:
        return registration
    if new_grade == grades.I:
        _start_incomplete(registration, earned_grade)
    elif old == grades.I:
        _close_incomplete(registration, f"Changed to {new_grade}")
    registration.grade = new_grade
    registration.save(update_fields=["grade", "updated_at"])
    _log_grade(registration, old, new_grade, user, reason[:255])
    return registration


@transaction.atomic
def extend_incomplete(incomplete, until, reason, user):
    """The Dean extends an Incomplete in writing, up to 1 year after the term ends."""
    if not user.has_perm("teaching.change_final_grade"):
        raise TeachingError("Only the Academic Dean can extend an Incomplete.")
    if incomplete.resolved_on:
        raise TeachingError("This Incomplete is already closed.")
    term_end = incomplete.registration.term.end_date
    latest = term_end + timedelta(days=INCOMPLETE_MAX_EXTENSION_DAYS)
    if until > latest:
        raise TeachingError(f"An Incomplete can be extended to {latest:%b %-d, %Y} at the latest (1 year after the term).")
    if until <= incomplete.deadline:
        raise TeachingError("The extension must be later than the normal deadline.")
    if not (reason or "").strip():
        raise TeachingError("Record the reason for the extension.")
    incomplete.extended_until = until
    incomplete.extension_reason = reason.strip()[:255]
    incomplete.extended_by = user
    incomplete.save()
    return incomplete


@transaction.atomic
def process_incompletes(today=None):
    """
    Run daily (python manage.py process_incompletes):
    - no extension and past the deadline -> the earned grade becomes the final grade;
    - extension ran out -> the grade stays I and the student must retake the course.
    Returns (converted, expired) counts.
    """
    today = today or timezone.localdate()
    converted = expired = 0
    for inc in Incomplete.objects.filter(resolved_on__isnull=True).select_related("registration"):
        registration = inc.registration
        if registration.grade != grades.I:
            _close_incomplete(registration, f"Grade is now {registration.grade or 'blank'}", today)
            continue
        if inc.extended_until is None and today > inc.deadline:
            registration.grade = inc.earned_grade
            registration.save(update_fields=["grade", "updated_at"])
            _log_grade(registration, grades.I, inc.earned_grade, None, "Incomplete not finished: earned grade applied")
            inc.resolved_on, inc.resolution = today, "Earned grade applied"
            inc.save()
            converted += 1
        elif inc.extended_until is not None and today > inc.extended_until:
            inc.resolved_on, inc.resolution = today, "Extension ran out: stays I, course must be retaken"
            inc.save()
            expired += 1
    return converted, expired


# ---------------------------------------------------------------- assignments

@transaction.atomic
def submit_work(registration, assignment, user, text="", upload=None, now=None):
    """A student hands in (or replaces) their work for an assignment."""
    now = now or timezone.now()
    if registration.student.user_id != user.id:
        raise TeachingError("You can only hand in your own work.")
    if assignment.section_id != registration.section_id or not assignment.is_published:
        raise TeachingError("This assignment is not available.")
    if not assignment.accepts_submissions:
        raise TeachingError("This assignment is not handed in online.")
    if assignment.is_final_exam and billing.has_financial_hold(registration.student):
        raise TeachingError("Your account has a financial hold, which holds final exams. Please contact the Business Office.")
    if grades_are_submitted(assignment.section):
        raise TeachingError("Final grades for this course are in; work can no longer be handed in.")
    late = assignment.due_at is not None and now > assignment.due_at
    if late and (assignment.closes_at_due_date or not TeachingSettings.load().accept_late_submissions):
        raise TeachingError("The due date has passed and this assignment no longer accepts work.")
    text = (text or "").strip()
    if not text and not upload:
        raise TeachingError("Type your answer or choose a file to upload.")
    sub, _ = Submission.objects.select_for_update().get_or_create(assignment=assignment, registration=registration)
    if sub.is_graded and not sub.is_excused:
        raise TeachingError("This work has already been graded. Ask your instructor if you need to resubmit.")
    sub.text = text
    if upload is not None:
        if sub.file:
            sub.file.delete(save=False)
        sub.file = upload
        sub.file_name = upload.name[:255]
    sub.submitted_at = now
    sub.is_late = late
    sub.full_clean(exclude=["assignment", "registration"])
    sub.save()
    return sub


@transaction.atomic
def record_score(assignment, registration, user, score=None, feedback="", excused=False):
    """The instructor scores one student's work (or excuses it). A blank score clears it."""
    if not can_teach(user, assignment.section):
        raise TeachingError("Only this section's instructor can grade it.")
    if registration.section_id != assignment.section_id:
        raise TeachingError("That student is not in this section.")
    if score is not None and score < 0:
        raise TeachingError("A score can't be negative.")
    sub, _ = Submission.objects.select_for_update().get_or_create(assignment=assignment, registration=registration)
    changed = (sub.score != score) or (sub.is_excused != excused) or (sub.feedback != feedback)
    if not changed:
        return sub
    sub.score = None if excused else score
    sub.is_excused = excused
    sub.feedback = feedback
    if sub.score is None and not excused:
        sub.graded_by, sub.graded_at = None, None
    else:
        sub.graded_by, sub.graded_at = user, timezone.now()
    sub.save()
    return sub


# ---------------------------------------------------------------- attendance

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def meeting_weekday(section):
    """The weekday number (Mon=0) named first in the section's meeting days, e.g. 'Tuesday' -> 1."""
    text = (section.meeting_days or "").lower()
    for match in re.finditer(r"[a-z]+", text):
        word = match.group()
        for number, day in enumerate(WEEKDAYS):
            if len(word) >= 3 and day.startswith(word):
                return number
    return None


@transaction.atomic
def create_weekly_sessions(section):
    """Add one class session a week for the 12-week term, on the section's meeting day."""
    term = section.term
    if not term.first_class_date:
        raise TeachingError("The term has no first class date yet.")
    start = term.first_class_date
    weekday = meeting_weekday(section)
    if weekday is not None:
        start += timedelta(days=(weekday - start.weekday()) % 7)
    created = 0
    from academics import policy
    for week in range(policy.TERM_LENGTH_WEEKS):
        day = start + timedelta(weeks=week)
        if day > term.end_date:
            break
        _, made = ClassSession.objects.get_or_create(section=section, date=day)
        created += made
    return created


def counts_as_absence(status, settings):
    if status == Attendance.Status.ABSENT:
        return True
    if status == Attendance.Status.EXCUSED:
        return settings.excused_absences_count
    if status == Attendance.Status.LATE:
        return not settings.late_counts_as_present
    return False   # present, or present on Zoom (Zoom counts as present)


def absence_count(registration, settings=None):
    settings = settings or TeachingSettings.load()
    return sum(1 for status in registration.attendance.values_list("status", flat=True) if counts_as_absence(status, settings))


def update_attendance_flag(registration, settings=None):
    """Raise (or update) the flag once a student reaches the absence limit."""
    settings = settings or TeachingSettings.load()
    count = absence_count(registration, settings)
    flag = AttendanceFlag.objects.filter(registration=registration).first()
    if flag:
        if flag.absences != count:
            flag.absences = count
            flag.save(update_fields=["absences"])
    elif count >= settings.absence_flag_at:
        flag = AttendanceFlag.objects.create(registration=registration, absences=count)
    return flag


@transaction.atomic
def record_attendance(session, marks, user, notes=None):
    """
    Save attendance for one class. `marks` maps registration id -> status.
    Returns the list of flags raised by this save.
    """
    if not can_teach(user, session.section):
        raise TeachingError("Only this section's instructor can take attendance.")
    if session.date > timezone.localdate():
        raise TeachingError("Attendance can't be taken for a class that hasn't happened yet.")
    settings = TeachingSettings.load()
    valid = set(Attendance.Status.values)
    students = {r.id: r for r in roster(session.section)}
    notes = notes or {}
    new_flags = []
    for reg_id, status in marks.items():
        registration = students.get(reg_id)
        if registration is None or status not in valid:
            continue
        Attendance.objects.update_or_create(
            session=session, registration=registration,
            defaults={"status": status, "recorded_by": user, "note": (notes.get(reg_id) or "")[:200]},
        )
        had_flag = AttendanceFlag.objects.filter(registration=registration).exists()
        flag = update_attendance_flag(registration, settings)
        if flag and not had_flag:
            new_flags.append(flag)
    return new_flags


def review_flag(flag, user, outcome, note=""):
    if not (can_teach(user, flag.registration.section) or user.has_perm("teaching.view_attendance_flags")):
        raise TeachingError("You can't review this flag.")
    if outcome not in AttendanceFlag.Outcome.values:
        raise TeachingError("Choose an outcome.")
    flag.outcome = outcome
    flag.note = (note or "")[:255]
    flag.reviewed_by = user
    flag.reviewed_at = timezone.now()
    flag.save()
    return flag
