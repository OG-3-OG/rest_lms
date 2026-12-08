"""
Registration rules: who may register, advisor approval, drop and withdrawal.

Everything that changes a registration goes through these functions so the
rules and the billing always happen together.
"""

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from academics import grades, policy
from billing import services as billing

from .models import Override, Registration, RegistrationSettings, Section


class RegistrationError(Exception):
    """A rule stops this registration. The message is shown to the student."""


# ---------------------------------------------------------------- helpers

def _course_and_equivalents(course):
    return [course, *course.equivalent_courses.all()]


def has_override(student, kind, term=None, course=None):
    qs = Override.objects.filter(student=student, kind=kind)
    if term is not None:
        qs = qs.filter(term__isnull=True) | qs.filter(term=term)
    overrides = list(qs)
    if course is None:
        return bool(overrides)
    return any(o.course_id in (None, course.id) for o in overrides)


def prerequisite_met(student, prerequisite, term, settings):
    """Met by passing any one of the courses (or an equivalent) with C or better, or by transfer credit."""
    options = []
    for course in prerequisite.satisfied_by.all():
        options.extend(c.id for c in _course_and_equivalents(course))
    passed = student.registrations.filter(section__course_id__in=options, grade__in=grades.EARNS_CREDIT, is_audit=False)
    if passed.exists() or student.transfer_credits.filter(course_id__in=options).exists():
        return True
    if settings.allow_in_progress_prerequisites and term.first_class_date:
        return student.registrations.filter(
            section__course_id__in=options, status=Registration.Status.REGISTERED, grade="", is_audit=False,
            section__term__first_class_date__lt=term.first_class_date,
        ).exists()
    return False


def missing_prerequisites(student, course, term, settings=None):
    settings = settings or RegistrationSettings.load()
    program_ids = set(student.active_enrollments.values_list("program_id", flat=True))
    missing = []
    for prerequisite in course.prerequisites.prefetch_related("satisfied_by", "waived_for_programs"):
        waived = {p.id for p in prerequisite.waived_for_programs.all()}
        if program_ids & waived:
            continue
        if not prerequisite_met(student, prerequisite, term, settings):
            missing.append(prerequisite)
    return missing


def term_credits(student, term, exclude=None):
    qs = Registration.objects.filter(student=student, section__term=term, status__in=Registration.HOLDS_A_SEAT)
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    return qs.aggregate(total=Sum("credits"))["total"] or 0


def retake_status(student, course):
    """
    Returns (is_retake, problem). A course passed with C or better can't be taken again.
    A course with a D, F, U or WF may be retaken, within the retake limits.
    """
    same = _course_and_equivalents(course)
    history = student.registrations.filter(section__course__in=same).exclude(
        status__in=[Registration.Status.DROPPED, Registration.Status.CANCELLED, Registration.Status.DENIED]
    )
    if history.filter(grade__in=grades.EARNS_CREDIT, is_audit=False).exists() or \
            student.transfer_credits.filter(course__in=same).exists():
        return False, f"{course.code} (or an equivalent course) has already been passed."
    if history.filter(status__in=Registration.HOLDS_A_SEAT, grade="").exists():
        return False, f"Already registered for {course.code} (or an equivalent course)."
    failed_attempts = history.filter(grade__in=grades.RETAKE_ALLOWED_AFTER, is_audit=False).count()
    if failed_attempts == 0:
        return False, ""
    return True, ""


def retake_limit_problem(student, course, settings):
    same_ids = {c.id for c in _course_and_equivalents(course)}
    previous_retakes = student.registrations.filter(is_retake=True).exclude(
        status__in=[Registration.Status.DROPPED, Registration.Status.CANCELLED, Registration.Status.DENIED]
    )
    this_course = previous_retakes.filter(section__course_id__in=same_ids).count()
    if this_course >= settings.max_retakes_per_course:
        return f"{course.code} has already been retaken {this_course} time(s); the limit is {settings.max_retakes_per_course}."
    other_courses = {r.section.course_id for r in previous_retakes.select_related("section") if r.section.course_id not in same_ids}
    if len(other_courses) + 1 > settings.max_retake_courses:
        return f"The student has already retaken {len(other_courses)} courses; the limit is {settings.max_retake_courses}."
    return ""


# ---------------------------------------------------------------- checks

def check_registration(student, section, credits, is_audit=False, on_date=None):
    """
    Every rule a new registration must pass. Returns (is_retake, warnings);
    raises RegistrationError with all the problems if any rule fails.
    """
    on_date = on_date or timezone.localdate()
    settings = RegistrationSettings.load()
    term, course = section.term, section.course
    problems, warnings = [], []

    if section.is_cancelled:
        raise RegistrationError("This section has been cancelled.")
    if not term.first_class_date:
        raise RegistrationError(f"Registration for {term} hasn't opened: the first class date isn't set yet.")
    if not course.min_credits <= credits <= course.max_credits:
        problems.append(f"{course.code} is {course.credits_display} credits.")
    if is_audit and not section.allow_audit:
        problems.append(f"{course.code} may not be audited.")
    if not student.active_enrollments.exists():
        problems.append("The student is not enrolled in a program.")

    if on_date > term.late_registration_deadline and not has_override(student, Override.Kind.LATE_REGISTRATION, term):
        problems.append(f"Registration for {term} closed on {term.late_registration_deadline:%b %-d}.")

    if not has_override(student, Override.Kind.HOLD, term):
        holds = student.holds.filter(released_on__isnull=True, blocks_registration=True)
        for hold in holds:
            problems.append(f"{hold.get_kind_display()} hold: {hold.reason}. Contact the office to release it.")
        if settings.block_registration_when_past_due:
            owed = billing.past_due(student, on_date)
            if owed > 0:
                problems.append(f"There is a past-due balance of ${owed}. Please pay it before registering.")

    if section.capacity is not None and section.seats_left == 0 and not has_override(student, Override.Kind.CAPACITY, term, course):
        problems.append(f"{course.code}-{section.section_code} is full.")

    load = term_credits(student, term) + credits
    if load > settings.max_credits_per_term and not has_override(student, Override.Kind.LOAD, term):
        problems.append(f"This would be {load} credits this term; the maximum is {settings.max_credits_per_term} without the Dean's approval.")

    if not is_audit and not has_override(student, Override.Kind.PREREQUISITE, term, course):
        for prerequisite in missing_prerequisites(student, course, term, settings):
            problems.append(f"Prerequisite not met: {prerequisite}.")

    is_retake, retake_problem = retake_status(student, course)
    if retake_problem:
        problems.append(retake_problem)
    elif is_retake and not has_override(student, Override.Kind.RETAKE, term, course):
        limit = retake_limit_problem(student, course, settings)
        if limit:
            problems.append(limit)

    if problems:
        raise RegistrationError(" ".join(problems))

    if load > policy.FULL_TIME_CREDITS:
        warnings.append(f"{load} credits is more than a full-time load ({policy.FULL_TIME_CREDITS}).")
    if term.registration_night and on_date > term.registration_night:
        warnings.append("A late registration fee applies.")
    return is_retake, warnings


# ---------------------------------------------------------------- actions

@transaction.atomic
def register(student, section, credits=None, is_audit=False, user=None, on_date=None):
    """Create a registration. It waits for the advisor if the settings require it, otherwise it is final at once."""
    section = Section.objects.select_for_update().get(pk=section.pk)  # one seat at a time
    credits = credits or section.course.min_credits
    on_date = on_date or timezone.localdate()
    is_retake, warnings = check_registration(student, section, credits, is_audit, on_date)
    registration = Registration.objects.create(
        student=student, section=section, credits=credits, is_audit=is_audit, is_retake=is_retake,
        requested_on=on_date, requested_by=user,
    )
    if not RegistrationSettings.load().require_advisor_approval:
        _finalize(registration, user)
    return registration, warnings


def can_approve(user, registration):
    if user.has_perm("registration.approve_any_registration"):
        return True
    return user.has_perm("registration.approve_registration") and registration.student.advisor_id == user.id


def _finalize(registration, user):
    registration.status = Registration.Status.REGISTERED
    registration.approved_by = user
    registration.approved_at = timezone.now()
    registration.save()
    billing.charge_tuition(registration, user)
    billing.charge_late_fee_if_due(registration, user)


@transaction.atomic
def approve(registration, user, credits=None, note=""):
    """Advisor approval. The advisor may set the credits for a variable-credit course (Specialized Study 3-9)."""
    registration = Registration.objects.select_for_update().get(pk=registration.pk)
    if registration.status != Registration.Status.PENDING:
        raise RegistrationError("This registration is not waiting for approval.")
    if not can_approve(user, registration):
        raise RegistrationError("You can only approve your own advisees.")
    if credits is not None and credits != registration.credits:
        course = registration.course
        if not course.min_credits <= credits <= course.max_credits:
            raise RegistrationError(f"{course.code} is {course.credits_display} credits.")
        settings = RegistrationSettings.load()
        load = term_credits(registration.student, registration.term, exclude=registration) + credits
        if load > settings.max_credits_per_term and not has_override(registration.student, Override.Kind.LOAD, registration.term):
            raise RegistrationError(f"That makes {load} credits this term; the maximum is {settings.max_credits_per_term}.")
        registration.credits = credits
    registration.advisor_note = note
    _finalize(registration, user)
    return registration


@transaction.atomic
def deny(registration, user, note=""):
    if registration.status != Registration.Status.PENDING:
        raise RegistrationError("This registration is not waiting for approval.")
    if not can_approve(user, registration):
        raise RegistrationError("You can only decide on your own advisees.")
    registration.status = Registration.Status.DENIED
    registration.approved_by = user
    registration.approved_at = timezone.now()
    registration.advisor_note = note
    registration.save()
    return registration


def drop_outcome(registration, on_date):
    """
    What a drop on `on_date` means, by week of term:
      before classes or week 1  -> dropped, no record
      weeks 2-6                 -> withdrawn, WP or WF (the Dean decides)
      after week 6              -> withdrawn with F (unless the Dean allows WP/WF for extenuating circumstances)
    """
    term = registration.term
    if on_date < term.first_class_date:
        return "drop"
    week = term.week_of(on_date) or policy.TERM_LENGTH_WEEKS + 1  # None = after the term ended
    if week <= policy.DROP_WEEK:
        return "drop"
    if week <= policy.WITHDRAW_LAST_WEEK:
        return "withdraw"
    return "late_withdraw"


@transaction.atomic
def request_drop(registration, user, reason="", on_date=None):
    """
    The student asks to drop. A waiting (unapproved) registration is cancelled at once.
    Otherwise the Dean approves it, unless the settings let week-1 drops go through.
    The request date (not the Dean's decision date) sets the refund and the grade.
    """
    on_date = on_date or timezone.localdate()
    registration = Registration.objects.select_for_update().get(pk=registration.pk)
    if registration.status == Registration.Status.PENDING:
        registration.status = Registration.Status.CANCELLED
        registration.drop_requested_on = on_date
        registration.drop_reason = reason
        registration.save()
        return registration
    if registration.status != Registration.Status.REGISTERED:
        raise RegistrationError("This course can't be dropped.")
    if registration.drop_requested_on:
        raise RegistrationError("A drop request is already waiting for the Dean.")
    if registration.grade:
        raise RegistrationError("A final grade has been given; this course can no longer be dropped.")
    registration.drop_requested_on = on_date
    registration.drop_reason = reason
    registration.save()
    settings = RegistrationSettings.load()
    if not settings.dean_approves_drops and drop_outcome(registration, on_date) == "drop":
        decide_drop(registration, user, check_permission=False)
    return registration


@transaction.atomic
def decide_drop(registration, user, grade=None, approve=True, check_permission=True):
    """
    The Dean approves or turns down a drop request. For a withdrawal the Dean records WP or WF
    (after week 6 the default is F). Tuition is refunded by the refund tiers.
    """
    if check_permission and not user.has_perm("registration.decide_drop"):
        raise RegistrationError("Only the Academic Dean can approve drops.")
    registration = Registration.objects.select_for_update().get(pk=registration.pk)
    if not registration.drop_pending:
        raise RegistrationError("There is no drop request waiting.")
    registration.drop_decided_by = user
    registration.drop_decided_at = timezone.now()
    if not approve:
        registration.drop_requested_on = None
        registration.save()
        return registration
    on_date = registration.drop_requested_on
    outcome = drop_outcome(registration, on_date)
    if outcome == "drop":
        registration.status = Registration.Status.DROPPED
    else:
        default = grades.F if outcome == "late_withdraw" else None
        grade = grade or default
        if grade not in (grades.WP, grades.WF, grades.F):
            raise RegistrationError("Choose WP or WF for a withdrawal.")
        registration.status = Registration.Status.WITHDRAWN
        registration.grade = grade
    registration.save()
    billing.refund_tuition(registration, on_date, user)
    return registration


@transaction.atomic
def switch_audit(registration, is_audit, user=None, on_date=None):
    """Change between credit and audit. Allowed only in the drop/add period (week 1)."""
    on_date = on_date or timezone.localdate()
    if registration.status not in Registration.HOLDS_A_SEAT:
        raise RegistrationError("This registration can't be changed.")
    if on_date > registration.term.drop_deadline:
        raise RegistrationError("Changes between credit and audit can only be made in the first week.")
    if is_audit and not registration.section.allow_audit:
        raise RegistrationError("This course may not be audited.")
    if registration.is_audit == is_audit:
        return registration
    registration.is_audit = is_audit
    registration.save()
    if registration.status == Registration.Status.REGISTERED:
        billing.change_tuition_for_audit_switch(registration, user)
    return registration


@transaction.atomic
def cancel_section(section, user=None, on_date=None):
    """The school cancels a section: everyone in it is removed and refunded in full."""
    on_date = on_date or timezone.localdate()
    section.is_cancelled = True
    section.cancelled_on = on_date
    section.save()
    affected = 0
    for registration in section.registrations.filter(status__in=Registration.HOLDS_A_SEAT):
        was_registered = registration.status == Registration.Status.REGISTERED
        registration.status = Registration.Status.CANCELLED
        registration.drop_reason = "Section cancelled by the school"
        registration.save()
        if was_registered:
            billing.refund_tuition(registration, on_date, user, school_cancelled=True)
        affected += 1
    return affected

