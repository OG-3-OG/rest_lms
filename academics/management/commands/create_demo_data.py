"""
Create practice users and a sample term so you can try each role.

    python manage.py create_demo_data

For your own computer only: it refuses to run unless DJANGO_DEBUG is on.
Every demo user's password is printed when the command finishes.
"""

from datetime import date

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import roles
from accounts.models import User
from academics.models import Course, Program, Term
from billing import services as billing
from billing.models import AccountEntry
from registration import services as registration_services
from registration.models import Registration, Section
from students.models import ProgramEnrollment, Student, TransferCredit
from teaching import services as teaching
from teaching.models import Announcement, Assignment, CoursePage, GradeCategory, Material

# (course, meeting day) for the sample sections in each demo term.
DEMO_SECTIONS = [("BTH 1200", "Monday"), ("BTH 1300", "Tuesday"), ("NTS 1300", "Thursday"), ("BTH 2200", "Monday")]

DEMO_PASSWORD = "rlst-demo-2026"

DEMO_USERS = [
    ("dean", "Demo", "Dean", roles.DEAN),
    ("admin.office", "Demo", "Administrator", roles.ADMINISTRATOR),
    ("advisor", "Demo", "Advisor", roles.ADVISOR),
    ("instructor", "Demo", "Instructor", roles.INSTRUCTOR),
    ("business", "Demo", "Business Office", roles.BUSINESS_OFFICE),
    ("student", "Demo", "Student", roles.STUDENT),
]


class Command(BaseCommand):
    help = "Create demo users (one per role), sample terms with sections, and a sample student. Development only."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data is for local development only (set DJANGO_DEBUG=True).")
        if not Program.objects.exists():
            raise CommandError("Run `python manage.py load_catalog` first.")

        users = {}
        for username, first, last, role in DEMO_USERS:
            user, created = User.objects.get_or_create(
                username=username, defaults={"first_name": first, "last_name": last}
            )
            if created:
                user.set_password(DEMO_PASSWORD)
                user.save()
            user.groups.add(Group.objects.get(name=role))
            users[role] = user

        term, _ = Term.objects.get_or_create(
            season=Term.Season.WINTER, year=2026,
            defaults={"first_class_date": date(2026, 12, 7), "registration_night": date(2026, 12, 3)},
        )

        spring, _ = Term.objects.get_or_create(
            season=Term.Season.SPRING, year=2027,
            defaults={"first_class_date": date(2027, 3, 29), "registration_night": date(2027, 3, 25)},
        )
        for demo_term in (term, spring):
            for code, day in DEMO_SECTIONS:
                Section.objects.get_or_create(
                    course=Course.objects.get(code=code), term=demo_term, section_code="A",
                    defaults={
                        "instructor": users[roles.INSTRUCTOR], "meeting_days": day, "meeting_time": "7:00-9:30 PM",
                        "room": "Room 1", "zoom_url": "https://zoom.us/j/0000000000", "capacity": 25,
                    },
                )

        student, _ = Student.objects.get_or_create(
            user=users[roles.STUDENT],
            defaults={"status": Student.Status.ACTIVE, "advisor": users[roles.ADVISOR], "admitted_on": date(2026, 11, 15)},
        )
        ProgramEnrollment.objects.get_or_create(
            student=student, program=Program.objects.get(code="BTH-AA"),
            defaults={"start_term": term, "started_on": term.first_class_date},
        )

        self.add_teaching_demo(term, student, users)
        self.add_records_demo(student, users)

        self.stdout.write(self.style.SUCCESS("Demo data ready. Sign in with any of these usernames:"))
        for username, *_rest, role in DEMO_USERS:
            self.stdout.write(f"  {username:<14} ({role})")
        self.stdout.write(f"Password for all of them: {DEMO_PASSWORD}")

    def add_records_demo(self, student, users):
        """A finished Fall 2026 term with grades, and one transfer course, so the academic record has something to show."""
        fall, _ = Term.objects.get_or_create(
            season=Term.Season.FALL, year=2026,
            defaults={"first_class_date": date(2026, 9, 7), "registration_night": date(2026, 9, 3)},
        )
        for code, grade in (("BTH 1400", "A"), ("NTS 1100", "B"), ("NTS 1200", "A")):
            section, _ = Section.objects.get_or_create(
                course=Course.objects.get(code=code), term=fall, section_code="A",
                defaults={"instructor": users[roles.INSTRUCTOR], "meeting_days": "Tuesday", "meeting_time": "7:00-9:30 PM"},
            )
            Registration.objects.get_or_create(
                student=student, section=section,
                defaults={"credits": 3, "grade": grade, "status": Registration.Status.REGISTERED,
                          "requested_on": fall.registration_night, "approved_by": users[roles.ADVISOR]},
            )
        TransferCredit.objects.get_or_create(
            student=student, course=Course.objects.get(code="BTH 1300"),
            defaults={"institution": "Grace Bible Institute", "description": "Doctrine II", "credits": 3, "grade": "B",
                      "accepted_on": date(2026, 8, 20), "evaluated_by": users[roles.ADMINISTRATOR]},
        )

    def add_teaching_demo(self, term, student, users):
        """Register the demo student in one Winter 2026 course and fill its course page, so every role has something to see."""
        section = Section.objects.get(course__code="BTH 1200", term=term, section_code="A")
        if not Registration.objects.filter(student=student, section=section).exists():
            registration, _ = registration_services.register(
                student, section, user=users[roles.STUDENT], on_date=term.registration_night,
            )
            registration_services.approve(registration, users[roles.ADVISOR])
            # Pay it, so the demo student has no financial hold (which would hide grades and the final exam).
            owed = billing.balance(student)
            if owed > 0:
                AccountEntry.objects.create(
                    student=student, term=term, kind=AccountEntry.Kind.PAYMENT, amount=owed, description="Demo payment",
                    method=AccountEntry.Method.CASH, posted_on=term.registration_night, created_by=users[roles.BUSINESS_OFFICE],
                )
        page, created = CoursePage.objects.get_or_create(section=section)
        if not created:
            return
        page.welcome = "Welcome to Foundations of Christian Doctrine I. Join in person or on Zoom each Monday evening."
        page.syllabus = (
            "Course goals\nStudents will be able to state and defend the core doctrines of the Christian faith.\n\n"
            "Grading\nPapers 50%, Exams 40%, Participation 10%.\n\n"
            "Attendance\nMore than 3 absences may cost the credit for the course. Zoom attendance counts as present."
        )
        page.office_hours = "Mondays 6:00-6:45 PM, Room 1"
        page.save()
        Announcement.objects.create(section=section, title="Welcome!", posted_by=users[roles.INSTRUCTOR],
                                    body="Please read chapter 1 before our first class.")
        Material.objects.create(section=section, title="Chapter 1 reading guide", week=1, posted_by=users[roles.INSTRUCTOR],
                                description="Questions to think about while you read.")
        papers = GradeCategory.objects.create(section=section, name="Papers", weight=50)
        exams = GradeCategory.objects.create(section=section, name="Exams", weight=40)
        GradeCategory.objects.create(section=section, name="Participation", weight=10)
        first = term.first_class_date
        Assignment.objects.create(section=section, category=papers, title="Paper 1: The doctrine of God", points=100,
                                  due_at=self._due(first, 3), instructions="2-3 pages. Upload a Word or PDF file.")
        Assignment.objects.create(section=section, category=exams, title="Midterm exam", points=100,
                                  due_at=self._due(first, 6), accepts_submissions=False)
        Assignment.objects.create(section=section, category=exams, title="Final exam", points=100,
                                  due_at=self._due(first, 12), is_final_exam=True)
        teaching.create_weekly_sessions(section)

    @staticmethod
    def _due(first_class, week):
        from datetime import datetime, time, timedelta
        from django.utils import timezone
        day = first_class + timedelta(weeks=week - 1, days=6)
        return timezone.make_aware(datetime.combine(day, time(23, 59)))
