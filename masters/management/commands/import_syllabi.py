"""
Read a folder of syllabi, course outlines and course materials into master courses.

    python manage.py import_syllabi ~/Syllabi                 # dry run: shows what would happen, saves nothing
    python manage.py import_syllabi ~/Syllabi --commit        # do it
    python manage.py import_syllabi ~/Scans --course "BTH 3800" --as material --commit
    python manage.py import_syllabi ~/Syllabi --map files.csv --commit

Each file is matched to a catalog course by a code in its name or first lines (BTH 1200), or by the
course title ("Church History 1" -> SSO 3300 Church History I). A --map CSV (columns: file, course,
kind) settles the files that can't be matched. Word, PDF and text files with an outline or syllabus
headings become the master's syllabus; slides (.pptx) and anything else become materials.
Nothing already in a master is overwritten except its syllabus text (and only by a new syllabus).
"""

import csv
import os

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics.models import Course
from masters import syllabus_import
from masters.models import MasterCourse, MasterMaterial

READABLE = (".docx", ".pdf", ".txt", ".md", ".pptx")


class Command(BaseCommand):
    help = "Import syllabi, course outlines and materials from a folder into master courses (dry run unless --commit)."

    def add_arguments(self, parser):
        parser.add_argument("folder")
        parser.add_argument("--commit", action="store_true", help="Save. Without it nothing is changed.")
        parser.add_argument("--course", help="Put every file in this course's master (e.g. \"BTH 3800\").")
        parser.add_argument("--as", dest="kind", choices=["syllabus", "material", "auto"], default="auto")
        parser.add_argument("--map", help="CSV with columns file, course, kind (syllabus/material/skip).")
        parser.add_argument("--required", action="store_true", help="Mark the materials as required (locked).")

    def handle(self, folder, commit, course, kind, map, required, **options):
        folder = os.path.expanduser(folder)
        if not os.path.isdir(folder):
            raise CommandError(f"No folder at {folder}")
        forced = None
        if course:
            forced = Course.objects.filter(code__iexact=course.strip()).first()
            if forced is None:
                raise CommandError(f"No course {course} in the catalog.")
        mapping = self._read_map(map) if map else {}
        known = {code.replace(" ", ""): code for code in Course.objects.values_list("code", flat=True)}
        titles = dict(Course.objects.filter(is_active=True).values_list("code", "title"))

        plan = []
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if not os.path.isfile(path) or name.startswith((".", "~$")):
                continue
            plan.append(self._plan_file(path, name, forced, kind, mapping, known, titles))

        width = max([len(p["name"]) for p in plan] + [4])
        for p in plan:
            target = p["course"].code if p["course"] else "-"
            self.stdout.write(f"{p['name']:<{width}}  {p['action']:<9} {target:<9} {p['note']}")
        todo = [p for p in plan if p["action"] in ("syllabus", "material")]
        self.stdout.write("")
        self.stdout.write(f"{len(todo)} of {len(plan)} file(s) can be imported.")
        if not commit:
            self.stdout.write("Dry run: nothing was saved. Add --commit to import.")
            return
        with transaction.atomic():
            for p in todo:
                self._save(p, required)
        self.stdout.write(self.style.SUCCESS(f"Imported {len(todo)} file(s)."))

    def _read_map(self, path):
        mapping = {}
        with open(os.path.expanduser(path), newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
                if row.get("file"):
                    mapping[row["file"]] = row
        return mapping

    def _plan_file(self, path, name, forced, kind, mapping, known, titles):
        plan = {"path": path, "name": name, "course": forced, "action": "skip", "note": "", "parsed": None}
        ext = os.path.splitext(name)[1].lower()
        row = mapping.get(name)
        if row:
            if row.get("kind") == "skip":
                plan["note"] = "skipped in the map"
                return plan
            if row.get("course"):
                plan["course"] = Course.objects.filter(code__iexact=row["course"]).first()
                if plan["course"] is None:
                    plan["note"] = f"map names {row['course']}, which isn't in the catalog"
                    return plan
            kind = row.get("kind") or kind
        if ext not in READABLE:
            plan["note"] = "not a Word (.docx), PDF, PowerPoint (.pptx) or text file"
            return plan
        with open(path, "rb") as handle:
            data = handle.read()
        plan["data"] = data
        parsed = None
        if ext != ".pptx" and kind != "material":
            try:
                parsed = syllabus_import.parse(name, data, known, titles)
            except syllabus_import.SyllabusError as error:
                if kind == "syllabus":
                    plan["note"] = str(error)
                    return plan
        plan["parsed"] = parsed
        if plan["course"] is None:
            text = parsed.text if parsed else ""
            if not text:
                try:
                    text = syllabus_import.extract_text(name, data)
                except syllabus_import.SyllabusError:
                    text = ""
            code = (parsed.course_code if parsed else "") or syllabus_import.find_course_code(name, text, known)
            if not code:
                code, note = syllabus_import.find_course_by_title(name, text, titles)
                plan["note"] = note
            plan["course"] = Course.objects.filter(code=code).first() if code else None
        if plan["course"] is None:
            plan["note"] = "no course found: add it to a --map file"
            return plan
        looks_like_syllabus = bool(parsed and (parsed.is_outline or {"objectives", "grading", "description"} & set(parsed.parts)))
        if kind == "syllabus" or (kind == "auto" and looks_like_syllabus):
            plan["action"] = "syllabus"
            found = [syllabus_import.LABELS.get(k, k) for k in parsed.parts] if parsed else []
            plan["note"] = plan["note"] or ("found: " + ", ".join(found) if found else "kept as the syllabus text")
        else:
            plan["action"] = "material"
        return plan

    def _save(self, plan, required):
        course, data = plan["course"], plan["data"]
        name = syllabus_import.clean_filename(plan["name"])
        master, _ = MasterCourse.objects.get_or_create(course=course)
        if plan["action"] == "syllabus":
            parsed = plan["parsed"]
            values = {"syllabus": parsed.text}
            for part in syllabus_import.TEXT_PARTS:
                if parsed.parts.get(part) and not getattr(master, part):
                    values[part] = parsed.parts[part]
            syllabus_import.save_to_master(master, values=values, weights=parsed.grade_weights, filename=name, data=data)
        else:
            if master.materials.filter(file_name=name).exists():
                return
            material = MasterMaterial(master=master, title=syllabus_import.title_from_filename(name), file_name=name[:255],
                                      is_locked=required)
            material.file.save(name, ContentFile(data), save=False)
            material.save()
