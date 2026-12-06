"""
Load RLST's programs, courses, curricula and prerequisites from the catalog.

    python manage.py load_catalog

Safe to run more than once: it only adds what is missing and never
overwrites changes you made on screen. Use --update-courses to refresh
course titles, credits and descriptions from academics/data/courses.json.
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics import catalog_data as data
from academics.models import Course, Prerequisite, Program, ProgramRequirement

COURSES_FILE = Path(__file__).resolve().parents[2] / "data" / "courses.json"


def split_code(code):
    subject, number = code.split()
    return subject, int(number)


class Command(BaseCommand):
    help = "Load programs, courses, curricula and prerequisites from the RLST catalog."

    def add_arguments(self, parser):
        parser.add_argument(
            "--update-courses", action="store_true",
            help="Overwrite course titles, credits and descriptions with the catalog versions.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        courses = self.load_courses(options["update_courses"])
        programs = self.load_programs()
        self.load_curricula(programs, courses)
        self.load_prerequisites(programs, courses)
        self.load_equivalents(courses)
        self.stdout.write(self.style.SUCCESS("Catalog loaded."))

    def load_courses(self, update):
        rows = json.loads(COURSES_FILE.read_text(encoding="utf-8"))
        created = 0
        for row in rows:
            values = {
                "title": row["title"],
                "description": row["description"],
                "min_credits": row["min_credits"],
                "max_credits": row["max_credits"],
            }
            course, was_created = Course.objects.get_or_create(
                subject=row["subject"], number=row["number"], defaults=values
            )
            if was_created:
                created += 1
            elif update:
                for field, value in values.items():
                    setattr(course, field, value)
                course.save()
        self.stdout.write(f"Courses: {created} added, {len(rows) - created} already there.")
        return {c.code: c for c in Course.objects.all()}

    def load_programs(self):
        created = 0
        for i, row in enumerate(data.PROGRAMS):
            values = {k: v for k, v in row.items() if k != "code"}
            values["sort_order"] = (i + 1) * 10
            _, was_created = Program.objects.get_or_create(code=row["code"], defaults=values)
            created += was_created
        self.stdout.write(f"Programs: {created} added, {len(data.PROGRAMS) - created} already there.")
        return {p.code: p for p in Program.objects.all()}

    def load_curricula(self, programs, courses):
        for code, lines in data.CURRICULA.items():
            program = programs[code]
            if program.requirements.exists():
                self.stdout.write(f"Curriculum for {code}: already there, left as is.")
                continue
            for order, (year, item, min_credits, max_credits) in enumerate(lines, start=1):
                if " " in item:  # a course code such as "BTH 1200"
                    if item not in courses:
                        raise CommandError(f"{code} lists {item}, which is not in courses.json.")
                    kind, course = ProgramRequirement.Kind.COURSE, courses[item]
                else:
                    kind, course = item, None
                ProgramRequirement.objects.create(
                    program=program, kind=kind, course=course, year=year,
                    min_credits=min_credits, max_credits=max_credits, sort_order=order,
                )
            self.stdout.write(f"Curriculum for {code}: {len(lines)} lines added.")

    def load_prerequisites(self, programs, courses):
        added = 0
        for course_code, satisfied_by, waived_for, notes in data.PREREQUISITES:
            course = courses[course_code]
            if course.prerequisites.exists():
                continue
            prereq = Prerequisite.objects.create(course=course, notes=notes)
            prereq.satisfied_by.set([courses[c] for c in satisfied_by])
            prereq.waived_for_programs.set([programs[p] for p in waived_for])
            added += 1
        self.stdout.write(f"Prerequisites: {added} added.")

    def load_equivalents(self, courses):
        for a, b in data.EQUIVALENT_COURSES:
            courses[a].equivalent_courses.add(courses[b])
