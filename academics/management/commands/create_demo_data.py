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
from registration.models import Section
from students.models import ProgramEnrollment, Student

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

        self.stdout.write(self.style.SUCCESS("Demo data ready. Sign in with any of these usernames:"))
        for username, *_rest, role in DEMO_USERS:
            self.stdout.write(f"  {username:<14} ({role})")
        self.stdout.write(f"Password for all of them: {DEMO_PASSWORD}")
