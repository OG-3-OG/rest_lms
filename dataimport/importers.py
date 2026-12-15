"""
Bring records over from the school's old system: staff, students, program enrollments,
transfer credit, past courses and grades, and opening account balances.

Each kind of record has a spreadsheet template (TEMPLATES below). Fill one in, save it as
CSV or Excel (.xlsx), and run it through `python manage.py import_data` or the Import data
page. Every run is a dry run unless you ask to save: the file is checked row by row
inside a database transaction that is then thrown away, so nothing changes until the
whole file is clean. With --commit, a file with any error saves nothing at all.

Imports are safe to run again: a row that matches a record already in the LMS updates it
(or is skipped) instead of making a duplicate.
"""

import csv
import io
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.signals import post_save
from django.utils import timezone

from academics import grades
from academics.models import Course, Program, Term
from accounts import roles
from accounts.models import User
from billing.models import AccountEntry
from registration.models import Registration, Section
from students.models import ProgramEnrollment, Student, TransferCredit

# ---------------------------------------------------------------- templates


@dataclass
class Column:
    name: str
    required: bool
    help: str
    example: str = ""
    example2: str = ""


@dataclass
class Template:
    kind: str
    title: str
    about: str
    columns: list

    @property
    def filename(self):
        return f"{self.kind}.csv"

    def csv_text(self):
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow([c.name for c in self.columns])
        writer.writerow([c.example for c in self.columns])
        if any(c.example2 for c in self.columns):
            writer.writerow([c.example2 for c in self.columns])
        return out.getvalue()


STUDENT_COL = Column("student", True, "The student's number (as in students.csv) or their email.", "2019-014", "paul@example.com")

TEMPLATES = [
    Template("staff", "Staff (instructors, advisors, Dean, Administrator, Business Office)",
             "One row per staff member. Do this file first, so students can be given an advisor and past courses an instructor.", [
        Column("username", True, "What they type to sign in.", "jsmith", "dlee"),
        Column("first_name", True, "", "John", "Dana"),
        Column("last_name", True, "", "Smith", "Lee"),
        Column("email", True, "Used to set their password (Forgot password? on the sign-in page).", "jsmith@example.com", "dlee@example.com"),
        Column("roles", True, "Separate several with ; Choose from: Instructor; Advisor; Dean; Administrator; Business Office.",
               "Instructor;Advisor", "Dean"),
    ]),
    Template("students", "Students",
             "One row per person, however many programs they have been in.", [
        Column("student_number", False, "Their number in the old system, kept as is. Leave blank and the LMS gives one "
               "(RLST00042). Don't use the RLST00000 style for old numbers.", "2019-014", ""),
        Column("first_name", True, "", "Mary", "Paul"),
        Column("last_name", True, "", "Jones", "Brown"),
        Column("email", True, "Must be different for each student. They set their password from it.", "mary@example.com", "paul@example.com"),
        Column("username", False, "What they type to sign in. Blank = their email.", "", ""),
        Column("status", False, "active, inactive, graduated, withdrawn, dismissed or applicant. Blank = active.", "active", "graduated"),
        Column("date_of_birth", False, "YYYY-MM-DD or MM/DD/YYYY", "1975-04-02", ""),
        Column("address", False, "", "12 Oak St, Tampa FL", ""),
        Column("phone", False, "", "813-555-0100", ""),
        Column("applied_on", False, "Date", "2019-08-01", ""),
        Column("admitted_on", False, "Date", "2019-08-15", ""),
        Column("advisor", False, "The advisor's username or email (from staff.csv).", "jsmith", ""),
        Column("notes", False, "Staff-only notes.", "", ""),
    ]),
    Template("enrollments", "Program enrollments",
             "One row per student per program (AA, then BA, then MA...). Chaplaincy's $3,000 is NOT charged by the import; "
             "bring over what they still owe in balances.csv.", [
        STUDENT_COL,
        Column("program", True, "Program code: SOM-CERT, BTH-AA, BTH-BA, RE-AA, RE-BA, MBT, DMIN, CHAP-CERT "
               "(see Staff screens > Programs).", "BTH-AA", "MBT"),
        Column("status", False, "active, completed or withdrawn. Blank = active.", "completed", "active"),
        Column("started_on", False, "Date", "2019-09-09", "2024-09-09"),
        Column("start_term", False, "e.g. Fall 2019", "Fall 2019", "Fall 2024"),
        Column("completed_on", False, "Date the degree was conferred (needed when status is completed).", "2022-06-10", ""),
        Column("honors", False, "e.g. Cum Laude", "Cum Laude", ""),
        Column("thesis_approved_on", False, "Master's/DMin: date the final thesis or dissertation was approved.", "", ""),
    ]),
    Template("transfer_credits", "Transfer and life-experience credit", "One row per course (or block of credit) accepted.", [
        STUDENT_COL,
        Column("institution", True, 'School name, or "Life experience".', "Florida Bible College", "Life experience"),
        Column("credits", True, "", "3", "6"),
        Column("grade", True, "A, B or C (C or better only). Life experience is S.", "B", "S"),
        Column("accepted_on", True, "Date", "2019-09-01", "2020-01-10"),
        Column("source", False, "transfer or life_experience. Blank = transfer.", "transfer", "life_experience"),
        Column("course", False, "The RLST course it counts as, e.g. BTH 1200. Blank = elective credit.", "BTH 1200", "CLE 400"),
        Column("level", False, "undergraduate or graduate (for elective credit). Blank = undergraduate.", "", ""),
        Column("description", False, "Course title at the other school.", "Intro to the Bible", "Pastoral ministry"),
        Column("notes", False, "", "", ""),
    ]),
    Template("course_history", "Past courses and grades",
             "One row per course a student took at RLST. Terms and sections are made if missing. "
             "Withdrawals (WP/WF) are kept on the record; drops with no record are left out.", [
        STUDENT_COL,
        Column("term", True, "Season and year: Fall 2023, Winter 2023, Spring 2024, Summer 2024.", "Fall 2023", "Winter 2023"),
        Column("course", True, "Course code, e.g. BTH 1200.", "BTH 1200", "OTS 2100"),
        Column("grade", True, "A, B, C, D, F, S, U, WP, WF or AU. No I: settle Incompletes first.", "A", "WF"),
        Column("credits", False, "Blank = the course's credits (needed for variable-credit courses).", "", ""),
        Column("instructor", False, "Username or email from staff.csv.", "jsmith", ""),
        Column("first_class_date", False, "Only used when the term isn't in the LMS yet. Blank = an approximate date "
               "(fix it later under Staff screens > Terms).", "2023-09-11", ""),
        Column("section", False, "Blank = A.", "", ""),
    ]),
    Template("balances", "Opening account balances",
             "One row per student who owes money (or is owed). Posted as an adjustment, so the statement starts from it. "
             "A balance due before today puts a financial hold on the account until paid.", [
        STUDENT_COL,
        Column("amount", True, "What they owe. Negative (or in brackets) if the school owes them.", "450.00", "-25.00"),
        Column("due_on", False, "When it was (or is) due. Blank = today.", "2026-12-01", ""),
        Column("description", False, 'Blank = "Opening balance from previous records".', "", ""),
    ]),
]
TEMPLATES_BY_KIND = {t.kind: t for t in TEMPLATES}
ORDER = [t.kind for t in TEMPLATES]
OPENING_BALANCE_REF = "opening-balance"

# ---------------------------------------------------------------- reading files


class FileError(Exception):
    pass


def _header(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def read_table(data, filename):
    """Rows of a CSV or .xlsx file as dicts keyed by column name (lower case, spaces as _)."""
    name = filename.lower()
    if name.endswith(".xlsx"):
        try:
            from openpyxl import load_workbook
        except ImportError:  # pragma: no cover
            raise FileError("Excel files need the openpyxl package (pip install -r requirements.txt). Or save as CSV.")
        try:
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        except Exception as exc:
            raise FileError(f"Couldn't open the Excel file: {exc}")
        raw = [list(r) for r in sheet.iter_rows(values_only=True)]
    elif name.endswith(".csv") or name.endswith(".txt"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252")  # Excel on Windows "CSV" files
        raw = list(csv.reader(io.StringIO(text)))
    else:
        raise FileError("Use a .csv or .xlsx file.")
    if not raw:
        raise FileError("The file is empty.")
    headers = [_header(h) for h in raw[0]]
    rows = []
    for values in raw[1:]:
        cells = ["" if v is None else v for v in values]
        if all(str(v).strip() == "" for v in cells):
            continue
        rows.append({h: (v.strip() if isinstance(v, str) else v) for h, v in zip(headers, cells) if h})
    return headers, rows


# ---------------------------------------------------------------- value parsing


class RowError(Exception):
    pass


def text(row, col):
    value = row.get(col, "")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip() if value is not None else ""


def required(row, col):
    value = text(row, col)
    if not value:
        raise RowError(f"{col} is required.")
    return value


DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%d %b %Y", "%b %d, %Y", "%B %d, %Y"]


def parse_date(row, col, required_=False):
    value = row.get(col, "")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    value = text(row, col)
    if not value:
        if required_:
            raise RowError(f"{col} is required.")
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise RowError(f"{col}: '{value}' isn't a date. Use YYYY-MM-DD (e.g. 2024-09-09) or MM/DD/YYYY.")


def parse_money(row, col):
    value = text(row, col).replace("$", "").replace(",", "").strip()
    negative = value.startswith("(") and value.endswith(")")
    value = value.strip("()")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise RowError(f"{col}: '{text(row, col)}' isn't an amount.")
    return -amount if negative else amount


def parse_int(row, col):
    value = text(row, col)
    if not value:
        return None
    try:
        return int(Decimal(value))
    except InvalidOperation:
        raise RowError(f"{col}: '{value}' isn't a whole number.")


def choice(row, col, choices, default=None):
    value = text(row, col).lower().replace(" ", "_").replace("-", "_")
    if not value:
        if default is None:
            raise RowError(f"{col} is required.")
        return default
    if value not in choices:
        raise RowError(f"{col}: '{text(row, col)}' should be one of: {', '.join(choices)}.")
    return value


SEASONS = {"fall": "fall", "winter": "winter", "spring": "spring", "summer": "summer"}
# Approximate first class dates for terms made by the import with no date given (catalog: Fall Sep, Winter Dec,
# Spring late March, Summer June).
APPROX_START = {"fall": (9, 8), "winter": (12, 1), "spring": (3, 25), "summer": (6, 15)}


def parse_term(value):
    parts = re.split(r"[\s/-]+", value.strip().lower())
    season = next((SEASONS[p] for p in parts if p in SEASONS), None)
    year = next((int(p) for p in parts if p.isdigit() and len(p) == 4), None)
    if not season or not year:
        raise RowError(f"term: '{value}' should look like 'Fall 2023'.")
    return season, year


def find_course(code):
    normalized = re.sub(r"\s+", " ", code.strip().upper())
    m = re.match(r"^([A-Z]{2,4})\s?(\d+)$", normalized)
    if not m:
        raise RowError(f"course: '{code}' should look like 'BTH 1200'.")
    course = Course.objects.filter(subject=m.group(1), number=int(m.group(2))).first()
    if not course:
        raise RowError(f"course: {m.group(1)} {m.group(2)} isn't in the course catalog (Staff screens > Courses).")
    return course


def find_user(value, col):
    user = User.objects.filter(username__iexact=value).first() or User.objects.filter(email__iexact=value).first()
    if not user:
        raise RowError(f"{col}: no one with username or email '{value}'. Import staff.csv first.")
    return user


def find_student(row):
    value = required(row, "student")
    student = Student.objects.filter(student_number__iexact=value).first()
    if not student and "@" in value:
        matches = list(Student.objects.filter(user__email__iexact=value)[:2])
        if len(matches) > 1:
            raise RowError(f"student: two students have the email {value}. Use the student number.")
        student = matches[0] if matches else None
    if not student:
        raise RowError(f"student: no student '{value}'. Import students.csv first (or check the number).")
    return student


# ---------------------------------------------------------------- one row of each kind
# Each returns "created", "updated" or "skipped", and may add warnings.


def import_staff(row, ctx):
    username = required(row, "username")
    email = required(row, "email")
    names = [r.strip() for r in re.split(r"[;,]", required(row, "roles")) if r.strip()]
    known = {r.lower(): r for r in roles.ALL_ROLES if r != roles.STUDENT}
    bad = [n for n in names if n.lower() not in known]
    if bad:
        raise RowError(f"roles: {', '.join(bad)} isn't a staff role. Use: {'; '.join(known.values())}.")
    user = User.objects.filter(username__iexact=username).first()
    created = user is None
    if created:
        if User.objects.filter(email__iexact=email).exists():
            raise RowError(f"email: {email} already belongs to another user.")
        user = User(username=username)
        _random_password(user)
    user.first_name = required(row, "first_name")
    user.last_name = required(row, "last_name")
    user.email = email
    user.full_clean(exclude=["password"])
    user.save()
    user.groups.add(*Group.objects.filter(name__in=[known[n.lower()] for n in names]))
    return "created" if created else "updated"


def _random_password(user):
    """A long random password nobody knows. (Not an "unusable" one: Django won't send a reset link to those.)
    The person chooses their own with Forgot password? on the sign-in page."""
    user.set_password(secrets.token_urlsafe(32))


RESERVED_NUMBER = re.compile(r"^RLST\d+$", re.I)


def import_students(row, ctx):
    number = text(row, "student_number")
    email = required(row, "email")
    student = None
    if number:
        student = Student.objects.filter(student_number__iexact=number).first()
        if not student and RESERVED_NUMBER.match(number):
            raise RowError(f"student_number: {number} looks like a number the LMS makes itself. Keep the old system's "
                           "number in its own style, or leave it blank.")
    if not student:
        student = Student.objects.filter(user__email__iexact=email).first()
        if student and number and student.student_number != number:
            raise RowError(f"email: {email} already belongs to student {student.student_number}.")
    created = student is None
    username = text(row, "username") or email
    if created:
        user = User.objects.filter(username__iexact=username).first()
        if user is not None and hasattr(user, "student"):
            raise RowError(f"username: {username} is already a student.")
        if user is None:
            if User.objects.filter(email__iexact=email).exists():
                raise RowError(f"email: {email} already belongs to a staff member. Students need their own email.")
            user = User(username=username[:150])
            _random_password(user)
        student = Student(user=user, student_number=number)
    user = student.user
    user.first_name = required(row, "first_name")
    user.last_name = required(row, "last_name")
    user.email = email
    if text(row, "phone"):
        user.phone = text(row, "phone")
    user.full_clean(exclude=["password"])
    user.save()
    student.user = user
    student.status = choice(row, "status", [s.value for s in Student.Status], default=Student.Status.ACTIVE)
    for col in ("date_of_birth", "applied_on", "admitted_on"):
        value = parse_date(row, col)
        if value or created:
            setattr(student, col, value)
    if text(row, "address"):
        student.address = text(row, "address")
    if text(row, "notes"):
        student.notes = text(row, "notes")
    if text(row, "advisor"):
        advisor = find_user(text(row, "advisor"), "advisor")
        if not advisor.has_role(roles.ADVISOR):
            ctx.warn(f"advisor: {advisor.username} doesn't have the Advisor role, so can't approve registrations.")
        student.advisor = advisor
    student.save()
    user.groups.add(Group.objects.get(name=roles.STUDENT))
    return "created" if created else "updated"


def term_for(value, ctx, first_class_date=None):
    """The term named, made if it isn't in the LMS yet (with an approximate first class date if none is given)."""
    season, year = parse_term(value)
    term = Term.objects.filter(season=season, year=year).first()
    if term:
        return term
    if first_class_date is None:
        month, day = APPROX_START[season]
        first_class_date = date(year, month, day)
        ctx.warn(f"term: made {season.title()} {year} with an approximate first class date ({first_class_date:%b %-d, %Y}). "
                 "Correct it under Staff screens > Terms.", once=f"term-{season}-{year}")
    term = Term(season=season, year=year, first_class_date=first_class_date)
    term.full_clean()
    term.save()
    return term


def import_enrollments(row, ctx):
    student = find_student(row)
    code = required(row, "program").upper()
    program = Program.objects.filter(code__iexact=code).first()
    if not program:
        raise RowError(f"program: no program '{code}'. Codes: {', '.join(Program.objects.values_list('code', flat=True))}.")
    status = choice(row, "status", [s.value for s in ProgramEnrollment.Status], default=ProgramEnrollment.Status.ACTIVE)
    start_term = term_for(text(row, "start_term"), ctx) if text(row, "start_term") else None
    started_on = parse_date(row, "started_on")
    completed_on = parse_date(row, "completed_on")
    if status == ProgramEnrollment.Status.COMPLETED and not completed_on:
        raise RowError("completed_on is required when status is completed.")
    approved = parse_date(row, "thesis_approved_on")
    if approved and not program.final_project:
        raise RowError(f"thesis_approved_on: {program.name} has no thesis or dissertation.")
    enrollment = (ProgramEnrollment.objects.filter(student=student, program=program, started_on=started_on).first()
                  or ProgramEnrollment.objects.filter(student=student, program=program, status=status).first())
    created = enrollment is None
    if created:
        if status == ProgramEnrollment.Status.ACTIVE and ProgramEnrollment.objects.filter(
                student=student, program=program, status=ProgramEnrollment.Status.ACTIVE).exists():
            raise RowError(f"{student.student_number} is already active in {program.code}.")
        enrollment = ProgramEnrollment(student=student, program=program)
    enrollment.status = status
    enrollment.started_on = started_on
    enrollment.start_term = start_term or enrollment.start_term
    enrollment.completed_on = completed_on
    enrollment.honors = text(row, "honors")
    enrollment.final_project_approved_on = approved or enrollment.final_project_approved_on
    enrollment.full_clean(exclude=["student", "program", "start_term"])
    enrollment.save()
    if program.flat_tuition is not None and created:
        ctx.warn(f"{program.code}: the ${program.flat_tuition:,.0f} program price was NOT charged. Bring any amount "
                 "still owed over in balances.csv.")
    return "created" if created else "updated"


def import_transfer_credits(row, ctx):
    student = find_student(row)
    source = choice(row, "source", [s.value for s in TransferCredit.Source], default=TransferCredit.Source.TRANSFER)
    grade = required(row, "grade").upper()
    if grade not in TransferCredit.Grade.values:
        raise RowError(f"grade: {grade} doesn't transfer. Only A, B, C (or S for life experience).")
    credits = parse_int(row, "credits")
    if not credits:
        raise RowError("credits is required.")
    course = find_course(text(row, "course")) if text(row, "course") else None
    level = choice(row, "level", [s.value for s in TransferCredit.Level], default=TransferCredit.Level.UNDERGRADUATE)
    accepted_on = parse_date(row, "accepted_on", required_=True)
    institution = required(row, "institution")
    description = text(row, "description")
    if TransferCredit.objects.filter(student=student, institution__iexact=institution, course=course,
                                     description=description, credits=credits, accepted_on=accepted_on).exists():
        return "skipped"
    credit = TransferCredit(student=student, source=source, institution=institution, description=description,
                            course=course, level=level, credits=credits, grade=grade, accepted_on=accepted_on,
                            notes=text(row, "notes"))
    credit.full_clean()
    credit.save()
    program_codes = list(student.enrollments.filter(program__accepts_transfer_credit=False).values_list("program__code", flat=True))
    if program_codes:
        ctx.warn(f"{', '.join(program_codes)} doesn't accept transfer credit; it won't count toward that program.")
    return "created"


def import_course_history(row, ctx):
    student = find_student(row)
    course = find_course(required(row, "course"))
    grade = required(row, "grade").upper()
    valid = {g for g, _ in grades.CHOICES}
    if grade == grades.I:
        raise RowError("grade: I (Incomplete) can't be imported. Settle it in the old records first, or import the "
                       "earned grade and add the Incomplete by hand.")
    if grade not in valid:
        raise RowError(f"grade: '{grade}' isn't a grade. Use {', '.join(sorted(valid - {grades.I}))}.")
    credits = parse_int(row, "credits")
    if credits is None:
        if course.is_variable_credit:
            raise RowError(f"credits: {course.code} is {course.credits_display} credits; say how many.")
        credits = course.min_credits
    if not course.min_credits <= credits <= course.max_credits:
        raise RowError(f"credits: {course.code} is {course.credits_display} credits, not {credits}.")
    term = term_for(required(row, "term"), ctx, parse_date(row, "first_class_date"))
    section_code = (text(row, "section") or "A").upper()[:5]
    section, made = Section.objects.get_or_create(course=course, term=term, section_code=section_code)
    if text(row, "instructor"):
        instructor = find_user(text(row, "instructor"), "instructor")
        if section.instructor_id is None:
            section.instructor = instructor
            section.save(update_fields=["instructor"])
    status = Registration.Status.WITHDRAWN if grade in (grades.WP, grades.WF) else Registration.Status.REGISTERED
    existing = student.registrations.filter(section=section, status__in=Registration.ON_RECORD).first()
    if existing:
        changed = (existing.grade, existing.credits, existing.status) != (grade, credits, status)
        existing.grade, existing.credits, existing.status, existing.is_audit = grade, credits, status, grade == grades.AU
        existing.save()
        return "updated" if changed else "skipped"
    earlier = student.registrations.filter(
        section__course=course, status__in=Registration.ON_RECORD,
        section__term__first_class_date__lt=term.first_class_date,
    ).exclude(is_audit=True).exists()
    reg = Registration(student=student, section=section, credits=credits, is_audit=grade == grades.AU, status=status,
                       grade=grade, is_retake=earlier, requested_on=term.first_class_date, approved_at=timezone.now())
    reg.full_clean(exclude=["student", "section"])
    reg.save()
    return "created"


def import_balances(row, ctx):
    student = find_student(row)
    amount = parse_money(row, "amount")
    if amount == 0:
        return "skipped"
    if student.account_entries.filter(reference=OPENING_BALANCE_REF).exists():
        ctx.warn(f"{student.student_number} already has an opening balance; row skipped. Delete the old entry first to replace it.")
        return "skipped"
    AccountEntry.objects.create(
        student=student, kind=AccountEntry.Kind.ADJUSTMENT, amount=amount,
        description=text(row, "description") or "Opening balance from previous records",
        posted_on=parse_date(row, "due_on") or timezone.localdate(), reference=OPENING_BALANCE_REF,
        created_by=ctx.user,
    )
    return "created"


IMPORTERS = {
    "staff": import_staff,
    "students": import_students,
    "enrollments": import_enrollments,
    "transfer_credits": import_transfer_credits,
    "course_history": import_course_history,
    "balances": import_balances,
}

# ---------------------------------------------------------------- running a file


@dataclass
class Problem:
    row: int          # spreadsheet row number (the header is row 1)
    message: str


@dataclass
class Report:
    kind: str
    filename: str
    rows: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    saved: bool = False
    _seen: set = field(default_factory=set)
    _row: int = 0
    user: object = None

    @property
    def ok(self):
        return not self.errors

    @property
    def title(self):
        return TEMPLATES_BY_KIND[self.kind].title

    def warn(self, message, once=None):
        if once:
            if once in self._seen:
                return
            self._seen.add(once)
        self.warnings.append(Problem(self._row, message))

    def summary(self):
        verb = "Saved" if self.saved else "Checked (nothing saved)"
        return (f"{self.title} ({self.filename}): {verb}. {self.rows} rows: {self.created} new, {self.updated} updated, "
                f"{self.skipped} already there, {len(self.errors)} with errors, {len(self.warnings)} warnings.")


def check_columns(kind, headers):
    template = TEMPLATES_BY_KIND[kind]
    names = {c.name for c in template.columns}
    missing = [c.name for c in template.columns if c.required and c.name not in headers]
    unknown = [h for h in headers if h and h not in names]
    return missing, unknown


class _Rollback(Exception):
    pass


def _disconnect_billing():
    """Importing an enrollment must not bill the Chaplaincy flat price again (balances.csv carries what's owed)."""
    from billing import signals as billing_signals
    return post_save.disconnect(billing_signals.bill_flat_price_programs, sender=ProgramEnrollment)


def _reconnect_billing():
    from billing import signals as billing_signals
    post_save.connect(billing_signals.bill_flat_price_programs, sender=ProgramEnrollment)


def _run_rows(kind, rows, report):
    importer = IMPORTERS[kind]
    for i, row in enumerate(rows, start=2):
        report._row = i
        report.rows += 1
        try:
            with transaction.atomic():
                result = importer(row, report)
        except RowError as exc:
            report.errors.append(Problem(i, str(exc)))
            continue
        except ValidationError as exc:
            msgs = [f"{k}: {'; '.join(v)}" if k != "__all__" else "; ".join(v) for k, v in exc.message_dict.items()] \
                if hasattr(exc, "message_dict") else exc.messages
            report.errors.append(Problem(i, " | ".join(msgs)))
            continue
        setattr(report, result, getattr(report, result) + 1)


def run(files, commit=False, user=None):
    """
    Import several files together, in the right order (staff, students, enrollments...).
    `files` is a list of (kind, filename, rows). Everything happens in one transaction,
    so a dry run can check later files against earlier ones. Nothing is saved unless
    `commit` is true and every file is free of errors.
    """
    files = sorted(files, key=lambda f: ORDER.index(f[0]))
    reports = []
    reconnect = _disconnect_billing()
    try:
        with transaction.atomic():
            for kind, filename, rows in files:
                report = Report(kind=kind, filename=filename, user=user)
                reports.append(report)
                headers = set().union(*(r.keys() for r in rows)) if rows else set()
                missing, unknown = check_columns(kind, headers) if rows else ([], [])
                if missing:
                    report.errors.append(Problem(1, f"Missing column(s): {', '.join(missing)}. Start from the template."))
                    continue
                if unknown:
                    report.warnings.append(Problem(1, f"Column(s) not used: {', '.join(unknown)}."))
                _run_rows(kind, rows, report)
            if not commit or any(r.errors for r in reports):
                raise _Rollback
            for r in reports:
                r.saved = True
    except _Rollback:
        pass
    finally:
        if reconnect:
            _reconnect_billing()
    return reports


def kind_from_filename(filename):
    stem = re.sub(r"\.(csv|xlsx|txt)$", "", filename.lower().rsplit("/", 1)[-1])
    stem = _header(stem)
    for kind in ORDER:
        if stem == kind or stem.startswith(kind):
            return kind
    return None
