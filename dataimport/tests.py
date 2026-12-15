import csv
import io
import shutil
import tempfile
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from academics.models import Program, Term
from accounts import roles
from accounts.models import User
from billing import services as billing
from billing.models import AccountEntry
from records import services as records
from registration.models import Registration
from students.models import ProgramEnrollment, Student, TransferCredit

from . import importers


def csv_rows(header, *rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    w.writerows(rows)
    return importers.read_table(out.getvalue().encode(), "x.csv")[1]


STAFF = csv_rows(["username", "first_name", "last_name", "email", "roles"],
                 ["jsmith", "John", "Smith", "js@example.com", "Instructor; Advisor"])
STUDENTS = csv_rows(["student_number", "first_name", "last_name", "email", "status", "advisor", "date_of_birth"],
                    ["2019-014", "Mary", "Jones", "mary@example.com", "", "jsmith", "04/02/1975"],
                    ["", "Paul", "Brown", "paul@example.com", "active", "", ""])
ENROLLMENTS = csv_rows(["student", "program", "status", "started_on", "completed_on", "honors"],
                       ["2019-014", "BTH-AA", "completed", "2023-09-01", "2024-06-01", "Cum Laude"],
                       ["2019-014", "BTH-BA", "", "2024-09-01", "", ""],
                       ["paul@example.com", "CHAP-CERT", "active", "2025-09-01", "", ""])
TRANSFER = csv_rows(["student", "institution", "credits", "grade", "accepted_on", "course", "source"],
                    ["2019-014", "Other College", "3", "B", "2023-09-01", "BTH 1200", ""],
                    ["2019-014", "Life experience", "6", "S", "2023-09-01", "", "life experience"])
HISTORY = csv_rows(["student", "term", "course", "grade", "instructor", "first_class_date"],
                   ["2019-014", "Fall 2023", "OTS 2100", "D", "jsmith", "2023-09-11"],
                   ["2019-014", "Winter 2023", "OTS 2100", "A", "", ""],
                   ["2019-014", "Winter 2023", "BTH 1200", "WP", "", ""])
BALANCES = csv_rows(["student", "amount", "due_on"],
                    ["2019-014", "$1,250.00", "2026-01-01"],
                    ["paul@example.com", "(25.00)", ""])

ALL = [("staff", "staff.csv", STAFF), ("students", "students.csv", STUDENTS), ("enrollments", "e.csv", ENROLLMENTS),
       ("transfer_credits", "t.csv", TRANSFER), ("course_history", "h.csv", HISTORY), ("balances", "b.csv", BALANCES)]


class ImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    def test_dry_run_saves_nothing(self):
        reports = importers.run(list(reversed(ALL)))  # order of the files given doesn't matter
        self.assertEqual([r.kind for r in reports], importers.ORDER)
        self.assertTrue(all(r.ok for r in reports), [p.message for r in reports for p in r.errors])
        self.assertFalse(any(r.saved for r in reports))
        self.assertFalse(Student.objects.exists())
        self.assertFalse(User.objects.filter(username="jsmith").exists())
        self.assertFalse(Term.objects.exists())

    def test_commit_imports_everything(self):
        reports = importers.run(ALL, commit=True)
        self.assertTrue(all(r.saved for r in reports))
        jsmith = User.objects.get(username="jsmith")
        self.assertTrue(jsmith.has_role(roles.ADVISOR) and jsmith.is_staff)
        # Imported people set their own password through Forgot password?
        self.client.post("/accounts/password_reset/", {"email": "mary@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/accounts/reset/", mail.outbox[0].body)
        mary = Student.objects.get(student_number="2019-014")
        self.assertEqual((mary.advisor, mary.date_of_birth, mary.status), (jsmith, date(1975, 4, 2), "active"))
        self.assertTrue(mary.user.has_role(roles.STUDENT))
        paul = Student.objects.get(user__email="paul@example.com")
        self.assertTrue(paul.student_number.startswith("RLST"))
        # Enrollments; Chaplaincy's flat price is not charged again.
        self.assertEqual(mary.enrollments.get(program__code="BTH-AA").honors, "Cum Laude")
        self.assertFalse(paul.account_entries.filter(kind=AccountEntry.Kind.FLAT_TUITION).exists())
        # Transfer credit.
        self.assertEqual(TransferCredit.objects.filter(student=mary).count(), 2)
        # History: D then A retake (forgiveness), WP withdrawn; terms made.
        regs = Registration.objects.filter(student=mary)
        self.assertEqual(regs.count(), 3)
        retake = regs.get(section__term__season="winter", section__course__code="OTS 2100")
        self.assertTrue(retake.is_retake)
        self.assertEqual(regs.get(grade="WP").status, Registration.Status.WITHDRAWN)
        self.assertEqual(Term.objects.get(season="winter", year=2023).first_class_date, date(2023, 12, 1))
        self.assertEqual(regs.get(grade="D").section.instructor, jsmith)
        self.assertEqual(records.cumulative(mary).gpa, Decimal("4.00"))
        # Balances: Mary owes and is past due -> financial hold; Paul is owed $25.
        self.assertEqual(billing.balance(mary), Decimal("1250.00"))
        self.assertTrue(billing.has_financial_hold(mary))
        self.assertEqual(billing.balance(paul), Decimal("-25.00"))

    def test_rerun_is_safe(self):
        importers.run(ALL, commit=True)
        reports = importers.run(ALL, commit=True)
        self.assertTrue(all(r.ok for r in reports))
        self.assertEqual(sum(r.created for r in reports), 0)
        self.assertEqual(Student.objects.count(), 2)
        self.assertEqual(Registration.objects.count(), 3)
        self.assertEqual(TransferCredit.objects.count(), 2)
        self.assertEqual(AccountEntry.objects.count(), 2)
        self.assertEqual(ProgramEnrollment.objects.count(), 3)

    def test_errors_block_the_whole_import(self):
        bad = csv_rows(["student", "term", "course", "grade", "credits"],
                       ["2019-014", "Fall 2023", "XYZ 9999", "A", ""],
                       ["2019-014", "Fall 2023", "BTH 1200", "I", ""],
                       ["2019-014", "Autumn", "BTH 1200", "A", ""],
                       ["nobody", "Fall 2023", "BTH 1200", "A", ""],
                       ["2019-014", "Fall 2023", "BTH 1200", "A", "7"],
                       ["2019-014", "Fall 2023", "BTH 1200", "A", ""])
        reports = importers.run(ALL[:2] + [("course_history", "bad.csv", bad)], commit=True)
        errors = reports[-1].errors
        self.assertEqual([p.row for p in errors], [2, 3, 4, 5, 6])
        self.assertIn("isn't in the course catalog", errors[0].message)
        self.assertIn("Incomplete", errors[1].message)
        self.assertIn("Fall 2023", errors[2].message)
        self.assertIn("Import students.csv first", errors[3].message)
        self.assertIn("not 7", errors[4].message)
        self.assertEqual(reports[-1].created, 1)
        self.assertFalse(any(r.saved for r in reports))
        self.assertFalse(Student.objects.exists())

    def test_missing_columns_and_bad_values(self):
        reports = importers.run([("students", "s.csv", csv_rows(["first_name", "email"], ["A", "a@example.com"]))])
        self.assertIn("Missing column(s): last_name", reports[0].errors[0].message)
        rows = csv_rows(["student_number", "first_name", "last_name", "email", "status", "date_of_birth"],
                        ["RLST00001", "A", "B", "a@example.com", "", ""],
                        ["", "A", "B", "b@example.com", "enrolled", ""],
                        ["", "A", "B", "c@example.com", "", "31/31/2020"])
        errors = importers.run([("students", "s.csv", rows)])[0].errors
        self.assertEqual(len(errors), 3)
        self.assertIn("looks like a number the LMS makes", errors[0].message)
        self.assertIn("should be one of", errors[1].message)
        self.assertIn("isn't a date", errors[2].message)
        rows = csv_rows(["username", "first_name", "last_name", "email", "roles"], ["x", "X", "Y", "x@example.com", "Pastor"])
        self.assertIn("isn't a staff role", importers.run([("staff", "s.csv", rows)])[0].errors[0].message)
        rows = csv_rows(["student", "institution", "credits", "grade", "accepted_on"], ["2019-014", "X", "3", "D", "2020-01-01"])
        self.assertIn("doesn't transfer", importers.run(ALL[:2] + [("transfer_credits", "t.csv", rows)])[-1].errors[0].message)

    def test_excel_file_and_kind_from_name(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(["Student Number", "First Name", "Last Name", "Email", "Date of birth"])
        ws.append(["A-1", "Ann", "Lee", "ann@example.com", date(1980, 1, 2)])
        buf = io.BytesIO()
        wb.save(buf)
        headers, rows = importers.read_table(buf.getvalue(), "Students 2026.xlsx")
        self.assertIn("student_number", headers)
        importers.run([("students", "s.xlsx", rows)], commit=True)
        self.assertEqual(Student.objects.get(student_number="A-1").date_of_birth, date(1980, 1, 2))
        self.assertEqual(importers.kind_from_filename("Course_History.xlsx"), "course_history")
        self.assertEqual(importers.kind_from_filename("students-final.csv"), "students")
        self.assertIsNone(importers.kind_from_filename("notes.csv"))

    def test_command_and_templates(self):
        folder = Path(tempfile.mkdtemp())
        try:
            call_command("import_data", str(folder), templates=True, stdout=StringIO())
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(t.filename for t in importers.TEMPLATES))
            out = StringIO()
            call_command("import_data", str(folder), stdout=out, stderr=StringIO())
            self.assertIn("All clean", out.getvalue())
            self.assertFalse(Student.objects.exists())
            call_command("import_data", str(folder), commit=True, stdout=StringIO(), stderr=StringIO())
            self.assertEqual(Student.objects.count(), 2)
            (folder / "students.csv").write_text("first_name\nX\n")
            with self.assertRaises(SystemExit):
                call_command("import_data", str(folder / "students.csv"), stdout=StringIO())
        finally:
            shutil.rmtree(folder)

    def test_page_is_for_superusers_only(self):
        staff = User.objects.create_user("admin", password="a-long-test-password", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("dataimport:home")).status_code, 302)
        boss = User.objects.create_superuser("boss", password="a-long-test-password")
        self.client.force_login(boss)
        self.assertContains(self.client.get(reverse("dataimport:home")), "course_history.csv")
        self.assertContains(self.client.get(reverse("dataimport:template", args=["balances"])), "student,amount")
        upload = io.BytesIO(b"username,first_name,last_name,email,roles\nzed,Z,Z,z@example.com,Dean\n")
        upload.name = "staff.csv"
        r = self.client.post(reverse("dataimport:home"), {"kind": "staff", "file": upload})
        self.assertContains(r, "Clean: ready to save")
        self.assertFalse(User.objects.filter(username="zed").exists())
        upload.seek(0)
        r = self.client.post(reverse("dataimport:home"), {"kind": "staff", "file": upload, "commit": "on"})
        self.assertContains(r, "Saved")
        self.assertTrue(User.objects.get(username="zed").has_role(roles.DEAN))


class PilotCheckTests(TestCase):
    def test_runs_and_fails_without_setup(self):
        out = StringIO()
        with self.assertRaises(SystemExit):
            call_command("pilot_check", local=True, stdout=out)
        self.assertIn("No one has the Dean role", out.getvalue())
        self.assertIn("No upcoming term", out.getvalue())
