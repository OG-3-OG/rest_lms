"""
Checks that the LMS is ready for a term: server settings, staff roles, prices, the term's
sections, students and their advisors. Prints OK / WARN / FAIL for each check.

    python manage.py pilot_check                    # the next term to start
    python manage.py pilot_check --term "Winter 2026"
    python manage.py pilot_check --local            # skip the live-server checks on your own computer

Exits with status 1 if anything FAILs. See docs/PILOT_TERM_RUNBOOK.md.
"""

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from academics.models import Term
from accounts import roles
from accounts.models import User
from billing.models import FeeType, TuitionBand
from registration.models import Section
from students.models import ProgramEnrollment, Student


class Command(BaseCommand):
    help = "Checks that the LMS is ready for a term (settings, staff, prices, sections, students)."

    def add_arguments(self, parser):
        parser.add_argument("--term", help='e.g. "Winter 2026". Default: the next term to start (or the one running).')
        parser.add_argument("--local", action="store_true", help="Skip the live-server checks.")

    def handle(self, *args, term=None, local=False, **options):
        self.fails = self.warns = 0
        if not local:
            self.section("Live server")
            self.server_checks()
        self.section("People and prices")
        self.people_checks()
        self.section("Term")
        chosen = self.find_term(term)
        if chosen:
            self.term_checks(chosen)
        self.section("Students")
        self.student_checks()
        self.section("Theses and dissertations")
        self.thesis_checks()
        self.stdout.write("")
        summary = f"{self.fails} failed, {self.warns} warnings."
        if self.fails:
            self.stdout.write(self.style.ERROR(summary + " Fix the FAIL lines before the term starts."))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS(summary + (" Read the WARN lines." if self.warns else " Ready.")))

    # ------------------------------------------------------------ output
    def section(self, title):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n{title}"))

    def ok(self, msg):
        self.stdout.write(f"  OK    {msg}")

    def warn(self, msg):
        self.warns += 1
        self.stdout.write(self.style.WARNING(f"  WARN  {msg}"))

    def fail(self, msg):
        self.fails += 1
        self.stdout.write(self.style.ERROR(f"  FAIL  {msg}"))

    def expect(self, condition, ok_msg, bad_msg, level="fail"):
        if condition:
            self.ok(ok_msg)
        else:
            (self.fail if level == "fail" else self.warn)(bad_msg)

    # ------------------------------------------------------------ checks
    def server_checks(self):
        self.expect(not settings.DEBUG, "Debug mode is off.", "DJANGO_DEBUG is on. Set DJANGO_DEBUG=False on the live server.")
        key = settings.SECRET_KEY
        self.expect(key and not key.startswith("dev-only") and len(key) >= 40, "Secret key set.",
                   "DJANGO_SECRET_KEY is missing or too short.")
        engine = settings.DATABASES["default"]["ENGINE"]
        self.expect("postgresql" in engine, "Database is PostgreSQL.",
                   f"Database is {engine.rsplit('.', 1)[-1]}. Use PostgreSQL on the live server (DATABASE_URL).")
        hosts = [h for h in settings.ALLOWED_HOSTS if h not in ("localhost", "127.0.0.1")]
        self.expect(hosts, f"Site address: {', '.join(hosts)}.", "DJANGO_ALLOWED_HOSTS lists only this computer. Add the site's address.")
        self.expect(settings.EMAIL_HOST and "console" not in getattr(settings, "EMAIL_BACKEND", ""),
                   f"Email goes out through {settings.EMAIL_HOST}.",
                   "EMAIL_HOST isn't set, so password-reset emails won't be sent.")
        self.expect("localhost" not in settings.DEFAULT_FROM_EMAIL, f"Emails come from {settings.DEFAULT_FROM_EMAIL}.",
                   "Set DEFAULT_FROM_EMAIL to the school's address.", level="warn")
        self.expect(settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET,
                   "Stripe is set up" + (" (TEST keys)" if settings.STRIPE_SECRET_KEY.startswith("sk_test") else "") + ".",
                   "Stripe keys not set: online card payments are off (office payments still work).", level="warn")
        if settings.STRIPE_SECRET_KEY.startswith("sk_test"):
            self.warn("Stripe is using TEST keys: no real money is taken. Switch to live keys before the term.")
        media = settings.MEDIA_ROOT
        writable = os.path.isdir(media) and os.access(media, os.W_OK)
        self.expect(writable, f"Uploads folder is writable: {media}.", f"Uploads folder {media} is missing or not writable.")
        static = settings.STATIC_ROOT
        self.expect(os.path.isdir(static) and any(os.scandir(static)), "Static files collected.",
                   "Run `python manage.py collectstatic` so the site has its styles.", level="warn")

    def people_checks(self):
        for role in (roles.ADMINISTRATOR, roles.DEAN, roles.BUSINESS_OFFICE, roles.ADVISOR, roles.INSTRUCTOR):
            people = User.objects.filter(groups__name=role, is_active=True)
            n = people.count()
            self.expect(n, f"{role}: {n} person{'s' if n != 1 else ''}.", f"No one has the {role} role.")
        bands = TuitionBand.objects.count()
        self.expect(bands, f"{bands} tuition bands.", "No tuition bands: nobody can be charged.")
        fees = set(FeeType.objects.filter(is_active=True).values_list("code", flat=True))
        for code in ("transcript", "late-registration"):
            self.expect(code in fees, f"Fee '{code}' is set up.", f"Fee type '{code}' is missing or inactive.", level="warn")

    def find_term(self, name):
        today = timezone.localdate()
        if name:
            parts = name.lower().split()
            if len(parts) != 2 or not parts[1].isdigit():
                raise CommandError('Give the term like "Winter 2026".')
            term = Term.objects.filter(season=parts[0], year=int(parts[1])).first()
            if not term:
                self.fail(f"{name} isn't in the LMS. Add it under Staff screens > Terms.")
            return term
        terms = [t for t in Term.objects.filter(first_class_date__isnull=False).order_by("first_class_date") if t.end_date >= today]
        if not terms:
            self.fail("No upcoming term with a first class date. The Dean adds it under Staff screens > Terms.")
            return None
        return terms[0]

    def term_checks(self, term):
        self.ok(f"{term}: first class {term.first_class_date:%a %b %-d, %Y}, ends {term.end_date:%b %-d}.")
        self.expect(term.registration_night, f"Registration night {term.registration_night:%b %-d}." if term.registration_night else "",
                   f"{term} has no registration night, so no late fee will be charged.", level="warn")
        sections = list(Section.objects.filter(term=term, is_cancelled=False).select_related("course", "instructor"))
        self.expect(sections, f"{len(sections)} sections offered.", f"No sections in {term} yet.")
        no_teacher = [s for s in sections if not s.instructor_id]
        self.expect(not no_teacher, "Every section has an instructor.",
                   f"No instructor: {', '.join(str(s.course.code) for s in no_teacher)}.")
        no_zoom = [s for s in sections if s.delivery != Section.Delivery.IN_PERSON and not s.zoom_url]
        self.expect(not no_zoom, "Every Zoom section has its link.",
                   f"No Zoom link: {', '.join(s.course.code for s in no_zoom)}.", level="warn")
        no_time = [s for s in sections if not (s.meeting_days and s.meeting_time)]
        self.expect(not no_time, "Every section has a meeting day and time.",
                   f"No meeting day/time: {', '.join(s.course.code for s in no_time)}.", level="warn")
        never = sorted({s.instructor.username for s in sections if s.instructor and s.instructor.last_login is None})
        self.expect(not never, "Every instructor has signed in at least once.",
                   f"Never signed in yet: {', '.join(never)}.", level="warn")

    def student_checks(self):
        active = Student.objects.filter(status=Student.Status.ACTIVE)
        n = active.count()
        self.expect(n, f"{n} active students.", "No active students yet (import them, or add them in Staff screens).", level="warn")
        no_advisor = active.filter(advisor__isnull=True).count()
        self.expect(not no_advisor, "Every active student has an advisor.",
                   f"{no_advisor} active student(s) have no advisor, so their registrations can't be approved.")
        no_program = active.exclude(enrollments__status=ProgramEnrollment.Status.ACTIVE).count()
        self.expect(not no_program, "Every active student is in a program.",
                   f"{no_program} active student(s) aren't enrolled in any program.", level="warn")
        no_email = active.filter(Q(user__email="") | Q(user__email__isnull=True)).count()
        self.expect(not no_email, "Every active student has an email.",
                   f"{no_email} active student(s) have no email, so they can't reset a password.")
        never = active.filter(user__last_login__isnull=True).count()
        if never:
            self.warn(f"{never} active student(s) have never signed in. Send the welcome email (runbook step 6).")

    def thesis_checks(self):
        from theses import services as thesis
        from theses.models import Stage

        made = thesis.ensure_projects()
        if made:
            self.ok(f"Made {made} thesis/dissertation record(s) for master's and doctoral students.")
        for kind in ("thesis", "dissertation"):
            n = Stage.objects.filter(kind=kind, is_active=True).count()
            self.expect(n, f"{kind.title()}: {n} stages.", f"No {kind} stages. Add them under Staff screens > Stages.")
