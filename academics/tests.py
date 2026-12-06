from datetime import date
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db.models import Sum
from django.test import TestCase

from academics.models import Course, Program, ProgramRequirement, Term


class CatalogLoadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    def test_programs_are_degrees_and_certificates_only(self):
        self.assertEqual(Program.objects.count(), 8)
        self.assertFalse(Program.objects.exclude(level__in=Program.Level.values).exists())
        self.assertFalse(Program.objects.filter(name__icontains="diploma").exists())

    def test_undergraduate_curricula_add_up(self):
        for program in Program.objects.exclude(level__in=["master", "doctorate"]):
            total = program.requirements.aggregate(total=Sum("min_credits"))["total"]
            self.assertEqual(total, program.credits_required, program.code)

    def test_graduate_curricula_can_reach_exactly_36(self):
        for code in ["MBT", "DMIN"]:
            program = Program.objects.get(code=code)
            totals = program.requirements.aggregate(lo=Sum("min_credits"), hi=Sum("max_credits"))
            self.assertLessEqual(totals["lo"], 36, code)
            self.assertGreaterEqual(totals["hi"], 36, code)

    def test_prerequisites(self):
        ots4100 = Course.objects.get(code="OTS 4100").prerequisites.get()
        self.assertEqual(set(ots4100.satisfied_by.values_list("code", flat=True)), {"SOM 1100", "OTS 2100"})
        com3200 = Course.objects.get(code="COM 3200").prerequisites.get()
        self.assertEqual(set(com3200.waived_for_programs.values_list("code", flat=True)), {"RE-AA", "RE-BA"})

    def test_equivalent_courses(self):
        mth = Course.objects.get(code="MTH 1001")
        self.assertIn(Course.objects.get(code="SSO 2100"), mth.equivalent_courses.all())

    def test_chaplaincy_has_flat_tuition_and_no_transfer(self):
        chap = Program.objects.get(code="CHAP-CERT")
        self.assertEqual(chap.flat_tuition, 3000)
        self.assertEqual(chap.max_transfer_credits, 0)
        self.assertEqual(Program.objects.get(code="SOM-CERT").max_transfer_credits, 21)

    def test_running_again_changes_nothing(self):
        before = (Course.objects.count(), ProgramRequirement.objects.count())
        call_command("load_catalog", stdout=StringIO())
        self.assertEqual(before, (Course.objects.count(), ProgramRequirement.objects.count()))

    def test_running_again_keeps_staff_edits(self):
        Course.objects.filter(code="BTH 1200").update(title="Edited title")
        call_command("load_catalog", stdout=StringIO())
        self.assertEqual(Course.objects.get(code="BTH 1200").title, "Edited title")


class CourseTests(TestCase):
    def test_code_is_built_from_subject_and_number(self):
        course = Course.objects.create(subject="bth", number=9999, title="Test")
        self.assertEqual(course.code, "BTH 9999")

    def test_graduate_level(self):
        self.assertTrue(Course(subject="BTH", number=5600).is_graduate)
        self.assertTrue(Course(subject="RE", number=509).is_graduate)
        self.assertTrue(Course(subject="CLE", number=500).is_graduate)
        self.assertFalse(Course(subject="RE", number=302).is_graduate)
        self.assertFalse(Course(subject="BTH", number=4500).is_graduate)

    def test_variable_credit(self):
        course = Course(subject="BTH", number=5600, min_credits=3, max_credits=9)
        self.assertTrue(course.is_variable_credit)
        self.assertEqual(course.credits_display, "3-9")
        with self.assertRaises(ValidationError):
            Course(subject="X", number=1, title="t", min_credits=9, max_credits=3).full_clean()


class TermDateTests(TestCase):
    def setUp(self):
        # A Monday. Day 1 of the term.
        self.term = Term(season=Term.Season.FALL, year=2026, first_class_date=date(2026, 9, 7))

    def test_dates_are_worked_out_from_first_class(self):
        t = self.term
        self.assertEqual(t.drop_deadline, date(2026, 9, 13))             # end of week 1
        self.assertEqual(t.late_registration_deadline, date(2026, 9, 13))  # day 7
        self.assertEqual(t.midterm_week_start, date(2026, 10, 12))       # start of week 6
        self.assertEqual(t.withdraw_deadline, date(2026, 10, 18))        # end of week 6
        self.assertEqual(t.end_date, date(2026, 11, 29))                 # end of week 12
        self.assertEqual(t.incomplete_deadline, date(2026, 12, 13))      # 2 weeks later

    def test_week_of(self):
        t = self.term
        self.assertEqual(t.week_of(date(2026, 9, 7)), 1)
        self.assertEqual(t.week_of(date(2026, 9, 14)), 2)
        self.assertEqual(t.week_of(date(2026, 11, 29)), 12)
        self.assertIsNone(t.week_of(date(2026, 9, 6)))

    def test_no_dates_until_dean_enters_first_class(self):
        term = Term(season=Term.Season.WINTER, year=2026)
        self.assertIsNone(term.end_date)
        self.assertIsNone(term.incomplete_deadline)

    def test_str(self):
        self.assertEqual(str(self.term), "Fall 2026")

    def test_registration_night_must_be_before_first_class(self):
        self.term.registration_night = date(2026, 9, 10)
        with self.assertRaises(ValidationError):
            self.term.full_clean()
