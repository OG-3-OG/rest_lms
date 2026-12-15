"""
Import records from the old system. Dry run unless --commit.

    python manage.py import_data import_files/                 # check every file in the folder
    python manage.py import_data import_files/ --commit        # save them (only if every file is clean)
    python manage.py import_data students.xlsx --kind students # one file whose name doesn't say what it is
    python manage.py import_data --templates import_files/     # write blank templates to fill in
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from dataimport import importers


class Command(BaseCommand):
    help = "Check (dry run) or import staff, students, enrollments, transfer credit, past grades and balances from CSV/Excel."

    def add_arguments(self, parser):
        parser.add_argument("path", help="A .csv/.xlsx file, or a folder of them named staff.csv, students.csv ...")
        parser.add_argument("--kind", choices=importers.ORDER, help="What a single file holds, if its name doesn't say.")
        parser.add_argument("--commit", action="store_true", help="Save the records. Without this nothing is saved.")
        parser.add_argument("--templates", action="store_true", help="Write the blank templates into PATH (a folder) and stop.")

    def handle(self, path, kind=None, commit=False, templates=False, **options):
        target = Path(path).expanduser()
        if templates:
            target.mkdir(parents=True, exist_ok=True)
            for t in importers.TEMPLATES:
                (target / t.filename).write_text(t.csv_text(), encoding="utf-8")
                self.stdout.write(f"Wrote {target / t.filename}")
            self.stdout.write("Delete the example rows before importing.")
            return
        if target.is_dir():
            paths = sorted(p for p in target.iterdir() if p.suffix.lower() in (".csv", ".xlsx") and not p.name.startswith("~$"))
        elif target.exists():
            paths = [target]
        else:
            raise CommandError(f"{target} doesn't exist.")
        files = []
        for p in paths:
            k = kind if (kind and len(paths) == 1) else importers.kind_from_filename(p.name)
            if not k:
                self.stderr.write(f"Skipping {p.name}: name it after what it holds ({', '.join(importers.ORDER)}) or use --kind.")
                continue
            try:
                _, rows = importers.read_table(p.read_bytes(), p.name)
            except importers.FileError as exc:
                raise CommandError(f"{p.name}: {exc}")
            files.append((k, p.name, rows))
        if not files:
            raise CommandError("No files to import.")
        reports = importers.run(files, commit=commit)
        for r in reports:
            style = self.style.SUCCESS if r.ok else self.style.ERROR
            self.stdout.write(style(r.summary()))
            for p in r.errors:
                self.stdout.write(self.style.ERROR(f"  row {p.row}: {p.message}"))
            for p in r.warnings:
                self.stdout.write(self.style.WARNING(f"  row {p.row}: {p.message}"))
        if any(not r.ok for r in reports):
            self.stdout.write(self.style.ERROR("Nothing was saved. Fix the rows above and run again."))
            raise SystemExit(1)
        if not commit:
            self.stdout.write(self.style.SUCCESS("All clean. Run again with --commit to save."))
        else:
            self.stdout.write(self.style.SUCCESS("Saved. Next: python manage.py update_standing --days 36500 (see docs/PILOT_TERM_RUNBOOK.md)."))
