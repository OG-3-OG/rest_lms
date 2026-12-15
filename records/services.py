"""
Academic records rules: course history, GPA, academic standing, the degree audit,
graduation eligibility and conferral, and transcript requests.

Catalog rules used here (2025 revised catalog):
- Quality points A 4, B 3, C 2, D 1, F 0. S/U, WP/WF, I and audit are not in the GPA.
- One lifetime RLST GPA (AA through DMin). Transfer and life-experience credit is never in it.
- Grade Forgiveness: both grades stay on the transcript, only the retake grade is in the GPA.
- Probation: cumulative GPA under 1.8 (up to 47 credits attempted) or 2.0 (48 or more).
  Under 2.0 at 72 credits attempted, or no substantial improvement while on probation:
  referred to the Academic Dean. Dismissal is never automatic.
- Graduation: 2.0 GPA; honors 3.50 / 3.65 / 3.90.
- Transcripts: $15 each, official or unofficial; not released while the account is not paid in full.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.crypto import get_random_string

from academics import grades
from academics.models import Program, ProgramRequirement
from billing import services as billing
from billing.models import AccountEntry, FeeType
from registration.models import Registration
from students.models import ProgramEnrollment, Student, TransferCredit

from .models import RecordsSettings, TermStanding, TranscriptRequest

ZERO = Decimal("0")
HUNDREDTH = Decimal("0.01")


class RecordsError(Exception):
    """A rule stops this action. The message is shown to the person."""


# ---------------------------------------------------------------- who may see a record

def can_view_record(user, student):
    if not user.is_authenticated:
        return False
    if student.user_id == user.id or user.has_perm("records.view_any_record"):
        return True
    return user.has_perm("records.view_advisee_record") and student.advisor_id == user.id


def record_hidden_by_hold(student, viewer):
    """A financial hold holds grades (catalog). Staff still see everything."""
    if viewer.id != student.user_id:
        return False
    return not RecordsSettings.load().show_record_during_hold and billing.has_financial_hold(student)


# ---------------------------------------------------------------- course history

def _term_key(term):
    return (term.first_class_date or date.max, term.year, term.pk)


@dataclass
class Attempt:
    """One course on the permanent record (registered or withdrawn)."""

    registration: Registration
    replaced: bool = False      # an earlier grade replaced by a retake: shown, but not in the GPA

    @property
    def term(self):
        return self.registration.section.term

    @property
    def course(self):
        return self.registration.section.course

    @property
    def credits(self):
        return self.registration.credits

    @property
    def is_audit(self):
        return self.registration.is_audit

    @property
    def grade(self):
        return self.registration.grade

    @property
    def is_retake(self):
        return self.registration.is_retake

    @property
    def in_progress(self):
        return not self.grade

    @property
    def counts_in_gpa(self):
        return not self.is_audit and self.grade in grades.IN_GPA and not self.replaced

    @property
    def quality_points(self):
        return Decimal(grades.GRADE_POINTS[self.grade] * self.credits) if self.counts_in_gpa else ZERO

    @property
    def attempted_credits(self):
        return self.credits if not self.is_audit and self.grade in grades.ATTEMPTED else 0

    @property
    def earned_credits(self):
        return self.credits if not self.is_audit and self.grade in grades.EARNS_CREDIT else 0

    @property
    def grade_display(self):
        if self.is_audit:
            return grades.AU
        return self.grade or "IP"


def _equivalence_keys(courses):
    """course id -> one key shared by the course and its equivalents (MTH 1001 = SSO 2100)."""
    keys = {}
    for course in courses:
        ids = {course.id, *(c.id for c in course.equivalent_courses.all())}
        keys[course.id] = min(ids)
    return keys


def load_attempts(student):
    """Every course on the student's permanent record, oldest term first."""
    regs = (
        student.registrations.filter(status__in=Registration.ON_RECORD)
        .select_related("section__course", "section__term")
        .prefetch_related("section__course__equivalent_courses")
    )
    attempts = [Attempt(r) for r in regs]
    attempts.sort(key=lambda a: (_term_key(a.term), a.course.code))
    return attempts


def apply_grade_forgiveness(attempts):
    """
    Marks earlier attempts whose grade is replaced by a later, completed attempt of the same
    course (or an equivalent). Only the attempts given are considered, so a retake in a later
    term does not change an earlier term's cumulative GPA.
    """
    keys = _equivalence_keys({a.course for a in attempts})
    result = [Attempt(a.registration) for a in attempts]
    by_course = {}
    for attempt in result:
        if not attempt.is_audit:
            by_course.setdefault(keys[attempt.course.id], []).append(attempt)
    for group in by_course.values():
        for i, earlier in enumerate(group):
            later_done = any(
                _term_key(later.term) > _term_key(earlier.term) and later.grade in grades.COMPLETES_A_RETAKE
                for later in group[i + 1:]
            )
            if later_done and earlier.grade:
                earlier.replaced = True
    return result


def history(student, through_term=None, attempts=None):
    attempts = load_attempts(student) if attempts is None else attempts
    if through_term is not None:
        attempts = [a for a in attempts if _term_key(a.term) <= _term_key(through_term)]
    return apply_grade_forgiveness(attempts)


# ---------------------------------------------------------------- GPA

def round_gpa(value):
    return value.quantize(HUNDREDTH, rounding=ROUND_HALF_UP)


@dataclass
class Summary:
    attempted: int = 0          # RLST credits attempted (A-F, S, U, WF)
    earned: int = 0             # RLST credits earned (C or better, S)
    transfer: int = 0           # accepted transfer and life-experience credits
    gpa_credits: int = 0
    quality_points: Decimal = ZERO

    @property
    def gpa(self):
        if not self.gpa_credits:
            return None
        return round_gpa(self.quality_points / self.gpa_credits)

    @property
    def total_earned(self):
        return self.earned + self.transfer


def summarize(attempts, transfer=0, ignore_replacement=False):
    summary = Summary(transfer=transfer)
    for a in attempts:
        summary.attempted += a.attempted_credits
        summary.earned += a.earned_credits
        in_gpa = a.counts_in_gpa or (ignore_replacement and a.replaced and not a.is_audit and a.grade in grades.IN_GPA)
        if in_gpa:
            summary.gpa_credits += a.credits
            summary.quality_points += Decimal(grades.GRADE_POINTS[a.grade] * a.credits)
    return summary


def transfer_credits_total(student, accepted_by=None):
    qs = student.transfer_credits.all()
    if accepted_by is not None:
        qs = qs.filter(accepted_on__lte=accepted_by)
    return qs.aggregate(total=Sum("credits"))["total"] or 0


def cumulative(student, through_term=None):
    accepted_by = through_term.end_date if through_term is not None else None
    return summarize(history(student, through_term), transfer_credits_total(student, accepted_by))


# ---------------------------------------------------------------- transcript data

@dataclass
class TermBlock:
    term: object
    attempts: list
    term_summary: Summary
    cumulative: Summary
    standing: TermStanding | None = None


@dataclass
class Transcript:
    student: Student
    enrollments: list
    transfer_credits: list
    terms: list
    totals: Summary
    prepared_on: date = field(default_factory=timezone.localdate)


def build_transcript(student):
    all_attempts = load_attempts(student)
    final = apply_grade_forgiveness(all_attempts)
    standings = {s.term_id: s for s in student.standings.all()}
    terms, blocks = [], []
    for attempt in final:
        if not terms or terms[-1].pk != attempt.term.pk:
            terms.append(attempt.term)
    for term in terms:
        in_term = [a for a in final if a.term.pk == term.pk]
        through = history(student, term, attempts=all_attempts)
        accepted_by = term.end_date
        blocks.append(TermBlock(
            term=term,
            attempts=in_term,
            term_summary=summarize(in_term, ignore_replacement=True),
            cumulative=summarize(through, transfer_credits_total(student, accepted_by)),
            standing=standings.get(term.pk),
        ))
    transfers = list(student.transfer_credits.select_related("course").order_by("accepted_on", "id"))
    return Transcript(
        student=student,
        enrollments=list(student.enrollments.select_related("program").order_by("started_on", "id")),
        transfer_credits=transfers,
        terms=blocks,
        totals=summarize(final, sum(t.credits for t in transfers)),
    )


# ---------------------------------------------------------------- academic standing

def evaluate_standing(student, term, settings=None, previous=None):
    """Returns (standing, reason, cumulative summary, term summary) at the close of `term`."""
    settings = settings or RecordsSettings.load()
    all_attempts = load_attempts(student)
    through = history(student, term, attempts=all_attempts)
    summary = summarize(through, transfer_credits_total(student, term.end_date))
    term_summary = summarize([a for a in through if a.term.pk == term.pk], ignore_replacement=True)
    gpa = summary.gpa
    if gpa is None:
        return TermStanding.Standing.GOOD, "", summary, term_summary
    minimum = (settings.probation_gpa_below_threshold if summary.attempted < settings.probation_credit_threshold
               else settings.probation_gpa)
    if gpa >= minimum and not (summary.attempted >= settings.dismissal_review_credits and gpa < settings.dismissal_review_gpa):
        return TermStanding.Standing.GOOD, "", summary, term_summary

    reason = f"Cumulative GPA {gpa} is under {minimum} with {summary.attempted} credits attempted."
    if summary.attempted >= settings.dismissal_review_credits and gpa < settings.dismissal_review_gpa:
        return (TermStanding.Standing.DEAN_REVIEW,
                f"{reason} Still under {settings.dismissal_review_gpa} after {settings.dismissal_review_credits} "
                f"credits attempted.", summary, term_summary)
    if previous is None:
        previous = (TermStanding.objects.filter(student=student, term__first_class_date__lt=term.first_class_date)
                    .order_by("-term__first_class_date").first()) if term.first_class_date else None
    if (previous and previous.standing != TermStanding.Standing.GOOD and previous.cumulative_gpa is not None
            and gpa - previous.cumulative_gpa < settings.probation_min_improvement):
        return (TermStanding.Standing.DEAN_REVIEW,
                f"{reason} On probation last term and the GPA rose by less than {settings.probation_min_improvement} "
                f"({previous.cumulative_gpa} to {gpa}).", summary, term_summary)
    return TermStanding.Standing.PROBATION, reason, summary, term_summary


def students_graded_in(term):
    ids = Registration.objects.filter(
        section__term=term, status__in=Registration.ON_RECORD, is_audit=False,
    ).exclude(grade="").values_list("student_id", flat=True).distinct()
    return Student.objects.filter(pk__in=ids).select_related("user")


@transaction.atomic
def update_standing(term, settings=None):
    """Works out every graded student's standing at the close of `term`. Dean decisions are kept."""
    settings = settings or RecordsSettings.load()
    counts = {choice: 0 for choice, _ in TermStanding.Standing.choices}
    for student in students_graded_in(term):
        standing, reason, summary, term_summary = evaluate_standing(student, term, settings)
        TermStanding.objects.update_or_create(
            student=student, term=term,
            defaults={
                "standing": standing, "reason": reason[:255],
                "term_gpa": term_summary.gpa, "cumulative_gpa": summary.gpa,
                "credits_attempted": summary.attempted, "credits_earned": summary.total_earned,
            },
        )
        counts[standing] += 1
    return counts


def record_dean_decision(standing, decision, note, user):
    if decision not in TermStanding.Decision.values:
        raise RecordsError("Choose a decision.")
    standing.dean_decision = decision
    standing.dean_note = note[:255]
    standing.decided_by = user
    standing.decided_on = timezone.localdate()
    standing.save(update_fields=["dean_decision", "dean_note", "decided_by", "decided_on", "updated_at"])
    if decision == TermStanding.Decision.DISMISSED:
        standing.student.status = Student.Status.DISMISSED
        standing.student.save(update_fields=["status", "updated_at"])
    elif decision == TermStanding.Decision.REINSTATED and standing.student.status == Student.Status.DISMISSED:
        standing.student.status = Student.Status.ACTIVE
        standing.student.save(update_fields=["status", "updated_at"])


def current_standing(student):
    return student.standings.select_related("term").order_by("-term__first_class_date").first()


# ---------------------------------------------------------------- degree audit

UNDERGRAD_ELECTIVE_EXTRAS = {"RE 100", "RE 105", "RE 301", "RE 302", "CLE 400"}


def is_undergrad_elective(course):
    return 1000 <= course.number <= 4999 or course.code in UNDERGRAD_ELECTIVE_EXTRAS


@dataclass
class CreditItem:
    """Something that can fill a line of the curriculum: an RLST course or a transfer credit."""

    course: object
    credits: int
    grade: str
    source: str                 # "RLST", "Transfer" or "Life experience"
    when: str                   # term name, or date accepted
    in_progress: bool = False
    level: str = TransferCredit.Level.UNDERGRADUATE
    description: str = ""
    sort_key: tuple = ()

    @property
    def is_transfer(self):
        return self.source != "RLST"

    @property
    def label(self):
        if self.course:
            return f"{self.course.code} {self.course.title}"
        return self.description or "Transfer credit"


@dataclass
class Applied:
    item: CreditItem
    credits: int


@dataclass
class AuditLine:
    label: str
    kind: str
    year: int | None
    min_credits: int
    max_credits: int
    course: object = None
    applied: list = field(default_factory=list)

    @property
    def completed_credits(self):
        return sum(a.credits for a in self.applied if not a.item.in_progress)

    @property
    def planned_credits(self):
        return sum(a.credits for a in self.applied)

    @property
    def status(self):
        if self.completed_credits >= self.min_credits:
            return "done"
        if self.planned_credits >= self.min_credits:
            return "in_progress"
        return "missing"

    @property
    def status_display(self):
        return {"done": "Done", "in_progress": "In progress", "missing": "Still needed"}[self.status]

    @property
    def credits_display(self):
        return str(self.min_credits) if self.min_credits == self.max_credits else f"{self.min_credits}-{self.max_credits}"


@dataclass
class Audit:
    enrollment: ProgramEnrollment
    lines: list
    cumulative_earned: int
    rlst_applied: int
    transfer_applied: int
    transfer_cap: int
    unused: list

    @property
    def program(self):
        return self.enrollment.program

    @property
    def program_credits(self):
        return sum(line.completed_credits for line in self.lines)

    @property
    def program_credits_planned(self):
        return sum(line.planned_credits for line in self.lines)

    @property
    def curriculum_done(self):
        return all(line.status == "done" for line in self.lines) and self.program_credits >= self.program.credits_required

    @property
    def lines_done(self):
        return sum(1 for line in self.lines if line.status == "done")

    @property
    def percent_done(self):
        need = self.program.credits_required or 1
        return min(100, round(100 * self.program_credits / need))


def credit_items(student, include_transfer=True):
    items = []
    final = apply_grade_forgiveness(load_attempts(student))
    for a in final:
        if a.is_audit:
            continue
        open_incomplete = a.grade == grades.I
        if a.grade in grades.EARNS_CREDIT or (a.registration.status == Registration.Status.REGISTERED and not a.grade) or open_incomplete:
            items.append(CreditItem(
                course=a.course, credits=a.credits, grade=a.grade_display, source="RLST", when=str(a.term),
                in_progress=a.grade not in grades.EARNS_CREDIT, sort_key=(0, _term_key(a.term)),
            ))
    if include_transfer:
        for t in student.transfer_credits.select_related("course").order_by("accepted_on", "id"):
            items.append(CreditItem(
                course=t.course, credits=t.credits, grade=t.grade,
                source="Life experience" if t.is_life_experience else "Transfer",
                when=f"{t.institution}, accepted {t.accepted_on:%b %-d, %Y}", level=t.level,
                description=t.description, sort_key=(0, (t.accepted_on, 0, t.pk)),
            ))
    # Finished work fills the curriculum first, then courses in progress.
    items.sort(key=lambda i: (i.in_progress, i.sort_key))
    return items


POOL_ORDER = [
    ProgramRequirement.Kind.NT_ELECTIVE, ProgramRequirement.Kind.OT_ELECTIVE,
    ProgramRequirement.Kind.ELECTIVE, ProgramRequirement.Kind.GRADUATE_ELECTIVE,
]
POOL_LABELS = {
    ProgramRequirement.Kind.NT_ELECTIVE: "New Testament electives (NTS)",
    ProgramRequirement.Kind.OT_ELECTIVE: "Old Testament electives (OTS)",
    ProgramRequirement.Kind.ELECTIVE: "Electives (any undergraduate course not already required)",
    ProgramRequirement.Kind.GRADUATE_ELECTIVE: "Graduate electives",
}


def _fits_pool(kind, item, required_ids):
    course = item.course
    if course is None:
        if kind == ProgramRequirement.Kind.ELECTIVE:
            return item.level == TransferCredit.Level.UNDERGRADUATE
        if kind == ProgramRequirement.Kind.GRADUATE_ELECTIVE:
            return item.level == TransferCredit.Level.GRADUATE
        return False
    if course.id in required_ids:
        return False
    if kind == ProgramRequirement.Kind.NT_ELECTIVE:
        return course.subject == "NTS" and 1000 <= course.number <= 4999
    if kind == ProgramRequirement.Kind.OT_ELECTIVE:
        return course.subject == "OTS" and 1000 <= course.number <= 4999
    if kind == ProgramRequirement.Kind.ELECTIVE:
        return is_undergrad_elective(course)
    if kind == ProgramRequirement.Kind.GRADUATE_ELECTIVE:
        return course.is_graduate
    return False


def degree_audit(enrollment):
    """
    Matches the student's passed courses, courses in progress and accepted transfer credit
    against the program's curriculum. Each course is used once. Transfer credit stops at the
    program's transfer limit (credits required minus the residency minimum).
    """
    program = enrollment.program
    student = enrollment.student
    requirements = list(program.requirements.select_related("course").prefetch_related("course__equivalent_courses"))
    items = credit_items(student, include_transfer=program.accepts_transfer_credit)
    used = set()
    transfer_cap = program.max_transfer_credits
    state = {"transfer": 0}

    def take(line, item_index, room):
        item = items[item_index]
        credits = min(item.credits, room)
        if item.is_transfer:
            credits = min(credits, transfer_cap - state["transfer"])
        if credits <= 0:
            return 0
        if item.is_transfer:
            state["transfer"] += credits
        line.applied.append(Applied(item, credits))
        used.add(item_index)
        return credits

    required_ids = set()
    lines = []
    for req in requirements:
        if req.kind == ProgramRequirement.Kind.COURSE and req.course:
            required_ids.add(req.course.id)
            required_ids.update(c.id for c in req.course.equivalent_courses.all())

    # 1. Required courses, in curriculum order.
    for req in requirements:
        if req.kind != ProgramRequirement.Kind.COURSE or not req.course:
            continue
        line = AuditLine(label=f"{req.course.code} {req.course.title}", kind=req.kind, year=req.year,
                         min_credits=req.min_credits, max_credits=req.max_credits, course=req.course)
        ids = {req.course.id, *(c.id for c in req.course.equivalent_courses.all())}
        for i, item in enumerate(items):
            if i in used or not item.course or item.course.id not in ids:
                continue
            if line.planned_credits >= line.max_credits:
                break
            take(line, i, line.max_credits - line.planned_credits)
        lines.append(line)

    # 2. Elective pools: every elective slot of a kind becomes one pool of credits.
    for kind in POOL_ORDER:
        slots = [r for r in requirements if r.kind == kind]
        if not slots:
            continue
        need, cap = sum(r.min_credits for r in slots), sum(r.max_credits for r in slots)
        label = POOL_LABELS[kind]
        if len(slots) > 1 and all(r.min_credits == 3 == r.max_credits for r in slots):
            label = f"{label}: {len(slots)} courses"
        line = AuditLine(label=label, kind=kind, year=None, min_credits=need, max_credits=cap)
        for i, item in enumerate(items):
            if line.planned_credits >= cap:
                break
            if i in used or not _fits_pool(kind, item, required_ids):
                continue
            take(line, i, cap - line.planned_credits)
        lines.append(line)

    all_items = credit_items(student)  # every credit counts toward the cumulative total
    cumulative_earned = sum(i.credits for i in all_items if not i.in_progress)
    rlst_applied = sum(a.credits for line in lines for a in line.applied if not a.item.is_transfer and not a.item.in_progress)
    transfer_applied = sum(a.credits for line in lines for a in line.applied if a.item.is_transfer)
    unused = [item for i, item in enumerate(items) if i not in used and not item.in_progress]
    return Audit(enrollment=enrollment, lines=lines, cumulative_earned=cumulative_earned, rlst_applied=rlst_applied,
                 transfer_applied=transfer_applied, transfer_cap=transfer_cap, unused=unused)


# ---------------------------------------------------------------- graduation

@dataclass
class Check:
    label: str
    ok: bool
    detail: str = ""


def honors_for(gpa, program, settings=None):
    settings = settings or RecordsSettings.load()
    if gpa is None or (program.level == Program.Level.CERTIFICATE and not settings.honors_for_certificates):
        return ""
    if gpa >= settings.summa_cum_laude_gpa:
        return "Summa Cum Laude"
    if gpa >= settings.magna_cum_laude_gpa:
        return "Magna Cum Laude"
    if gpa >= settings.cum_laude_gpa:
        return "Cum Laude"
    return ""


def graduation_checks(enrollment, audit=None, settings=None):
    settings = settings or RecordsSettings.load()
    audit = audit or degree_audit(enrollment)
    program = enrollment.program
    student = enrollment.student
    gpa = cumulative(student).gpa
    missing = [line.label for line in audit.lines if line.status != "done"]
    checks = [
        Check("Enrolled in the program", enrollment.status == ProgramEnrollment.Status.ACTIVE,
              enrollment.get_status_display()),
        Check("Every required course and elective done", not missing,
              "All done." if not missing else f"Still needed: {'; '.join(missing[:6])}{' ...' if len(missing) > 6 else ''}"),
        Check(f"{program.credits_required} credits in the program", audit.program_credits >= program.credits_required,
              f"{audit.program_credits} of {program.credits_required} (with courses in progress: {audit.program_credits_planned})"),
        Check(f"{program.cumulative_credits_required} credits in all", audit.cumulative_earned >= program.cumulative_credits_required,
              f"{audit.cumulative_earned} of {program.cumulative_credits_required}, transfer included"),
        Check(f"At least {program.min_rlst_credits} credits earned at RLST", audit.rlst_applied >= program.min_rlst_credits,
              f"{audit.rlst_applied} RLST credits count toward this program"),
        Check(f"Cumulative GPA of {settings.graduation_min_gpa} or higher",
              gpa is not None and gpa >= settings.graduation_min_gpa,
              f"GPA {gpa}" if gpa is not None else "No graded courses yet"),
    ]
    if program.final_project:
        name = program.get_final_project_display().lower()
        approved = enrollment.final_project_approved_on
        checks.append(Check(f"Final {name} approved", approved is not None,
                            f"Approved {approved:%b %-d, %Y}" if approved else f"Not approved yet (due {_final_project_due(enrollment)})"))
    hold = billing.has_financial_hold(student)
    checks.append(Check("No financial hold (diplomas are held)", not hold, "Account has a financial hold" if hold else "Clear"))
    return checks


def _final_project_due(enrollment):
    thesis = getattr(enrollment, "thesis", None)  # None until thesis tracking starts for this enrollment
    return f"{thesis.due_date:%b %-d, %Y}" if thesis else "Feb 1"


def is_eligible(checks):
    return all(c.ok for c in checks)


@transaction.atomic
def confer(enrollment, user, on_date=None):
    """Confer the degree or certificate. Records the date and honors and completes the enrollment."""
    enrollment = ProgramEnrollment.objects.select_for_update().select_related("program", "student").get(pk=enrollment.pk)
    checks = graduation_checks(enrollment)
    problems = [f"{c.label}: {c.detail}" for c in checks if not c.ok]
    if problems:
        raise RecordsError("Not eligible yet. " + " | ".join(problems))
    gpa = cumulative(enrollment.student).gpa
    enrollment.status = ProgramEnrollment.Status.COMPLETED
    enrollment.completed_on = on_date or timezone.localdate()
    enrollment.honors = honors_for(gpa, enrollment.program)
    enrollment.conferred_by = user
    enrollment.save()
    student = enrollment.student
    if not student.active_enrollments.exists():
        student.status = Student.Status.GRADUATED
        student.save(update_fields=["status", "updated_at"])
    return enrollment


# ---------------------------------------------------------------- transcript requests

def transcript_fee():
    try:
        return FeeType.objects.get(code=billing.TRANSCRIPT_FEE)
    except FeeType.DoesNotExist as exc:
        raise RecordsError("The transcript fee is missing from Fee types. Ask the Business Office to add it.") from exc


def _normalize(name):
    return " ".join(name.split()).casefold()


@transaction.atomic
def request_transcript(student, *, kind, copies, delivery, signature, user,
                       recipient_name="", recipient_address="", recipient_email=""):
    copies = int(copies)
    if not 1 <= copies <= 10:
        raise RecordsError("Request between 1 and 10 copies.")
    full_name = student.user.get_full_name()
    if not signature.strip():
        raise RecordsError("Type your full name to sign the records release.")
    if user.id == student.user_id and full_name and _normalize(signature) != _normalize(full_name):
        raise RecordsError(f"Sign with your full name as it is on your record: {full_name}.")
    if kind == TranscriptRequest.Kind.OFFICIAL:
        if not recipient_name.strip():
            raise RecordsError("Name the school, employer or person the official transcript goes to.")
    else:
        recipient_name = recipient_name.strip() or full_name or student.user.username
        recipient_email = recipient_email.strip() or student.user.email
        recipient_address = recipient_address.strip() or student.address
    if delivery == TranscriptRequest.Delivery.MAIL and not recipient_address.strip():
        raise RecordsError("Give the mailing address.")
    if delivery == TranscriptRequest.Delivery.EMAIL and not recipient_email.strip():
        raise RecordsError("Give the email address.")
    fee = transcript_fee()
    label = "Official" if kind == TranscriptRequest.Kind.OFFICIAL else "Unofficial"
    entry = AccountEntry.objects.create(
        student=student, kind=AccountEntry.Kind.FEE, fee_type=fee,
        description=f"{label} transcript fee" + (f" ({copies} copies)" if copies > 1 else ""),
        amount=fee.amount * copies, created_by=user,
    )
    return TranscriptRequest.objects.create(
        student=student, kind=kind, copies=copies, delivery=delivery, signature=signature.strip(),
        recipient_name=recipient_name.strip(), recipient_address=recipient_address.strip(),
        recipient_email=recipient_email.strip(), requested_by=user, fee_entry=entry,
    )


def release_problems(transcript_request, today=None):
    """Why a transcript can't be released yet (empty list = it can)."""
    student = transcript_request.student
    today = today or timezone.localdate()
    problems = []
    if billing.has_financial_hold(student, today):
        problems.append("The student has a financial hold.")
    if RecordsSettings.load().transcripts_need_zero_balance:
        owed = billing.balance(student)
        if owed > 0:
            problems.append(f"The account is not paid in full (balance ${owed:,.2f}).")
    else:
        due = billing.amount_due_by(student, today)
        if due > 0:
            problems.append(f"${due:,.2f} is due on the account, including the transcript fee.")
    return problems


@transaction.atomic
def issue_transcript(transcript_request, user):
    from . import pdf

    transcript_request = TranscriptRequest.objects.select_for_update().get(pk=transcript_request.pk)
    if transcript_request.status != TranscriptRequest.Status.WAITING:
        raise RecordsError("This request has already been issued or cancelled.")
    problems = release_problems(transcript_request)
    if problems:
        raise RecordsError("Can't release this transcript yet. " + " ".join(problems))
    transcript_request.verification_code = get_random_string(10, "ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
    transcript_request.issued_at = timezone.now()
    transcript_request.issued_by = user
    mode = pdf.OFFICIAL if transcript_request.kind == TranscriptRequest.Kind.OFFICIAL else pdf.UNOFFICIAL
    content = pdf.render(build_transcript(transcript_request.student), mode=mode, request=transcript_request)
    transcript_request.pdf.save(f"{transcript_request.pk}.pdf", ContentFile(content), save=False)
    transcript_request.status = TranscriptRequest.Status.ISSUED
    transcript_request.save()
    return transcript_request


@transaction.atomic
def cancel_request(transcript_request, user, note=""):
    """Cancel a request that hasn't been issued. The fee comes off the account."""
    transcript_request = TranscriptRequest.objects.select_for_update().get(pk=transcript_request.pk)
    if transcript_request.status != TranscriptRequest.Status.WAITING:
        raise RecordsError("Only a request that hasn't been issued can be cancelled.")
    if transcript_request.fee_entry_id:
        AccountEntry.objects.create(
            student=transcript_request.student, kind=AccountEntry.Kind.ADJUSTMENT,
            description="Transcript request cancelled: fee removed", amount=-transcript_request.fee_entry.amount,
            created_by=user,
        )
    transcript_request.status = TranscriptRequest.Status.CANCELLED
    transcript_request.staff_note = note[:255]
    transcript_request.save(update_fields=["status", "staff_note"])
    return transcript_request
