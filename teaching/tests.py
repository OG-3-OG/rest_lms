import shutil
import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academics import grades
from academics.models import Course, Program, Term
from accounts import roles
from accounts.models import User
from registration.models import Hold, Registration, Section
from students.models import ProgramEnrollment, Student

from . import services
from .models import (
    Assignment, Attendance, AttendanceFlag, ClassSession, CoursePage, GradeCategory, GradeChange, Incomplete, Material,
    Submission, TeachingSettings,
)

FIRST_CLASS = date(2027, 3, 29)    # a Monday
MEDIA = tempfile.mkdtemp(prefix="rlst-test-media-")


def make_user(username, role=None, **extra):
    user = User.objects.create_user(username, password="a-long-test-password", **extra)
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


@override_settings(MEDIA_ROOT=MEDIA)
class TeachingTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.instructor = make_user("teacher", roles.INSTRUCTOR, first_name="Paul", last_name="Teacher")
        self.other_instructor = make_user("other.teacher", roles.INSTRUCTOR)
        self.dean = make_user("dean", roles.DEAN)
        self.term = Term.objects.create(season="spring", year=2027, first_class_date=FIRST_CLASS)
        self.section = Section.objects.create(
            course=Course.objects.get(code="BTH 1200"), term=self.term, instructor=self.instructor,
            meeting_days="Tuesday", meeting_time="7:00-9:30 PM", zoom_url="https://zoom.us/j/123",
        )
        self.ruth = self.enroll("ruth", "Ruth", "Moab")
        self.boaz = self.enroll("boaz", "Boaz", "Bethlehem")

    def enroll(self, username, first, last, is_audit=False, section=None):
        user = make_user(username, roles.STUDENT, first_name=first, last_name=last)
        student = Student.objects.create(user=user, status="active")
        ProgramEnrollment.objects.create(student=student, program=Program.objects.get(code="BTH-AA"))
        return Registration.objects.create(
            student=student, section=section or self.section, credits=3, is_audit=is_audit,
            status=Registration.Status.REGISTERED,
        )

    def assignment(self, title="Paper", points=100, category=None, **kwargs):
        return Assignment.objects.create(section=self.section, title=title, points=Decimal(points), category=category, **kwargs)

    def score(self, assignment, registration, value, **kwargs):
        return services.record_score(assignment, registration, self.instructor,
                                     score=None if value is None else Decimal(str(value)), **kwargs)


class GradeMathTests(TeachingTestBase):
    def test_rounds_half_up_to_whole_percent(self):
        self.assertEqual(services.round_percent(Decimal("89.5")), 90)
        self.assertEqual(services.round_percent(Decimal("89.49")), 89)
        self.assertEqual(services.round_percent(Decimal("64.5")), 65)

    def test_catalog_scale(self):
        self.assertEqual(services.letter_for(90), "A")
        self.assertEqual(services.letter_for(89), "B")
        self.assertEqual(services.letter_for(70), "C")
        self.assertEqual(services.letter_for(69), "D")
        self.assertEqual(services.letter_for(65), "D")
        self.assertEqual(services.letter_for(64), "F")

    def test_scale_is_editable(self):
        settings = TeachingSettings.load()
        settings.a_min = 93
        settings.save()
        self.assertEqual(services.letter_for(92), "B")

    def test_total_points_with_rounding(self):
        a1, a2 = self.assignment("Quiz", 20), self.assignment("Paper", 180)
        self.score(a1, self.ruth, 19)
        self.score(a2, self.ruth, 160)        # 179 / 200 = 89.5% -> 90 A
        grade = services.course_grade(self.ruth)
        self.assertEqual(grade.percent, 90)
        self.assertEqual(grade.letter, "A")

    def test_ungraded_and_excused_work_left_out(self):
        a1, a2, a3 = self.assignment("One"), self.assignment("Two"), self.assignment("Three")
        self.score(a1, self.ruth, 80)
        self.score(a2, self.ruth, None, excused=True)
        grade = services.course_grade(self.ruth)
        self.assertEqual(grade.percent, 80)
        self.assertEqual(grade.ungraded, 1)
        self.score(a3, self.ruth, 0)          # missing work entered as 0
        self.assertEqual(services.course_grade(self.ruth).percent, 40)

    def test_unpublished_work_does_not_count(self):
        hidden = self.assignment("Draft", is_published=False)
        self.score(hidden, self.ruth, 0)
        self.score(self.assignment("Real"), self.ruth, 95)
        self.assertEqual(services.course_grade(self.ruth).percent, 95)

    def test_weighted_categories(self):
        papers = GradeCategory.objects.create(section=self.section, name="Papers", weight=60)
        exams = GradeCategory.objects.create(section=self.section, name="Exams", weight=40)
        self.score(self.assignment("P1", 50, papers), self.ruth, 50)     # papers 100%
        self.score(self.assignment("E1", 200, exams), self.ruth, 100)    # exams 50%
        self.assertEqual(services.course_grade(self.ruth).percent, 80)   # 60 + 20

    def test_weights_rescaled_until_every_category_has_work(self):
        papers = GradeCategory.objects.create(section=self.section, name="Papers", weight=60)
        GradeCategory.objects.create(section=self.section, name="Exams", weight=40)
        self.score(self.assignment("P1", 10, papers), self.ruth, 7)
        self.assertEqual(services.course_grade(self.ruth).percent, 70)

    def test_audit_suggests_au(self):
        audit = self.enroll("naomi", "Naomi", "Moab", is_audit=True)
        self.assertEqual(services.suggested_final_grade(audit), grades.AU)


class AccessTests(TeachingTestBase):
    def test_registered_student_sees_page_others_do_not(self):
        self.client.force_login(self.ruth.student.user)
        self.assertEqual(self.client.get(reverse("teaching:course", args=[self.section.pk])).status_code, 200)
        outsider = make_user("outsider", roles.STUDENT)
        Student.objects.create(user=outsider)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(reverse("teaching:course", args=[self.section.pk])).status_code, 403)

    def test_dropped_student_loses_access(self):
        self.ruth.status = Registration.Status.DROPPED
        self.ruth.save()
        self.client.force_login(self.ruth.student.user)
        self.assertEqual(self.client.get(reverse("teaching:course", args=[self.section.pk])).status_code, 403)

    def test_only_own_instructor_or_dean_runs_the_section(self):
        url = reverse("teaching:gradebook", args=[self.section.pk])
        self.client.force_login(self.other_instructor)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.ruth.student.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.dean)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_other_instructor_cannot_score(self):
        with self.assertRaises(services.TeachingError):
            services.record_score(self.assignment(), self.ruth, self.other_instructor, score=Decimal(90))

    def test_role_permissions(self):
        self.assertTrue(self.dean.has_perm("teaching.change_final_grade"))
        self.assertTrue(self.dean.has_perm("teaching.view_attendance_flags"))
        self.assertFalse(self.instructor.has_perm("teaching.manage_any_section"))
        admin_user = make_user("admin.office", roles.ADMINISTRATOR)
        self.assertTrue(admin_user.has_perm("teaching.manage_any_section"))


class PagesTests(TeachingTestBase):
    """Every page loads for the people who use it."""

    def test_instructor_pages(self):
        a = self.assignment()
        session = ClassSession.objects.create(section=self.section, date=FIRST_CLASS)
        self.client.force_login(self.instructor)
        pk = self.section.pk
        for url in [
            reverse("teaching:my_courses"), reverse("teaching:course", args=[pk]), reverse("teaching:edit_page", args=[pk]),
            reverse("teaching:announcement_new", args=[pk]), reverse("teaching:material_new", args=[pk]),
            reverse("teaching:assignment_new", args=[pk]), reverse("teaching:assignment", args=[pk, a.pk]),
            reverse("teaching:assignment_edit", args=[pk, a.pk]), reverse("teaching:categories", args=[pk]),
            reverse("teaching:gradebook", args=[pk]), reverse("teaching:final_grades", args=[pk]),
            reverse("teaching:attendance", args=[pk]), reverse("teaching:take_attendance", args=[pk, session.pk]),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        csv = self.client.get(reverse("teaching:gradebook", args=[pk]) + "?format=csv")
        self.assertIn(b"Ruth Moab", csv.content)

    def test_dean_pages(self):
        self.client.force_login(self.dean)
        for name in ["teaching:my_courses", "teaching:flags", "teaching:incompletes"]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.get(reverse("teaching:change_grade", args=[self.ruth.pk])).status_code, 200)

    def test_instructor_cannot_open_dean_pages(self):
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(reverse("teaching:flags")).status_code, 403)
        self.assertEqual(self.client.get(reverse("teaching:incompletes")).status_code, 403)

    def test_student_sees_zoom_link_and_course_list(self):
        self.client.force_login(self.ruth.student.user)
        page = self.client.get(reverse("teaching:my_courses"))
        self.assertContains(page, "https://zoom.us/j/123")
        self.assertContains(self.client.get(reverse("teaching:course", args=[self.section.pk])), "Join on Zoom")

    def test_instructor_edits_page_and_zoom(self):
        self.client.force_login(self.instructor)
        response = self.client.post(reverse("teaching:edit_page", args=[self.section.pk]), {
            "welcome": "Welcome!", "syllabus": "Week 1: Genesis", "office_hours": "Tue 6pm", "contact": "",
            "zoom_url": "https://zoom.us/j/999", "zoom_meeting_id": "999", "zoom_passcode": "abc",
        })
        self.assertEqual(response.status_code, 302)
        self.section.refresh_from_db()
        self.assertEqual(self.section.zoom_url, "https://zoom.us/j/999")
        self.assertEqual(CoursePage.objects.get(section=self.section).syllabus, "Week 1: Genesis")

    def test_announcement_and_hidden_material(self):
        self.client.force_login(self.instructor)
        self.client.post(reverse("teaching:announcement_new", args=[self.section.pk]), {"title": "No class", "body": "Snow day"})
        self.client.post(reverse("teaching:material_new", args=[self.section.pk]),
                         {"title": "Secret notes", "description": "later", "is_visible": ""})
        self.client.force_login(self.ruth.student.user)
        page = self.client.get(reverse("teaching:course", args=[self.section.pk]))
        self.assertContains(page, "Snow day")
        self.assertContains(page, "No materials yet.")      # the hidden one isn't listed


class FileTests(TeachingTestBase):
    def test_material_upload_and_protected_download(self):
        self.client.force_login(self.instructor)
        upload = SimpleUploadedFile("Genesis notes.pdf", b"%PDF-1.4 test", content_type="application/pdf")
        self.client.post(reverse("teaching:material_new", args=[self.section.pk]),
                         {"title": "Notes", "week": 1, "file": upload, "is_visible": "on"})
        material = Material.objects.get()
        self.assertEqual(material.file_name, "Genesis notes.pdf")
        self.assertNotIn("Genesis", material.file.name)     # stored under a random name
        url = reverse("teaching:download", args=["material", material.pk])
        self.client.force_login(self.ruth.student.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Genesis notes.pdf", response["Content-Disposition"])
        outsider = make_user("outsider", roles.STUDENT)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_disallowed_file_type_rejected(self):
        a = self.assignment()
        self.client.force_login(self.ruth.student.user)
        bad = SimpleUploadedFile("virus.exe", b"MZ", content_type="application/octet-stream")
        self.client.post(reverse("teaching:assignment", args=[self.section.pk, a.pk]), {"file": bad})
        self.assertFalse(Submission.objects.filter(file__endswith=".exe").exists())

    def test_students_cannot_download_each_others_work(self):
        a = self.assignment()
        sub = services.submit_work(self.ruth, a, self.ruth.student.user,
                                   upload=SimpleUploadedFile("ruth.docx", b"my essay"))
        url = reverse("teaching:download", args=["submission", sub.pk])
        self.client.force_login(self.boaz.student.user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(url).status_code, 200)


class SubmissionTests(TeachingTestBase):
    def test_hand_in_and_replace_before_grading(self):
        a = self.assignment(due_at=timezone.now() + timedelta(days=3))
        services.submit_work(self.ruth, a, self.ruth.student.user, text="First try")
        sub = services.submit_work(self.ruth, a, self.ruth.student.user, text="Second try")
        self.assertEqual(Submission.objects.count(), 1)
        self.assertEqual(sub.text, "Second try")
        self.assertFalse(sub.is_late)

    def test_late_work_marked_or_refused(self):
        a = self.assignment(due_at=timezone.now() - timedelta(hours=1))
        self.assertTrue(services.submit_work(self.ruth, a, self.ruth.student.user, text="Sorry").is_late)
        closed = self.assignment("Closed", due_at=timezone.now() - timedelta(hours=1), closes_at_due_date=True)
        with self.assertRaisesMessage(services.TeachingError, "due date has passed"):
            services.submit_work(self.ruth, closed, self.ruth.student.user, text="Too late")

    def test_cannot_hand_in_for_someone_else(self):
        with self.assertRaises(services.TeachingError):
            services.submit_work(self.ruth, self.assignment(), self.boaz.student.user, text="Hi")

    def test_cannot_replace_graded_work(self):
        a = self.assignment()
        services.submit_work(self.ruth, a, self.ruth.student.user, text="Essay")
        self.score(a, self.ruth, 88)
        with self.assertRaisesMessage(services.TeachingError, "already been graded"):
            services.submit_work(self.ruth, a, self.ruth.student.user, text="Better essay")

    def test_financial_hold_blocks_final_exam(self):
        exam = self.assignment("Final exam", is_final_exam=True)
        Hold.objects.create(student=self.ruth.student, kind="financial", reason="Unpaid")
        with self.assertRaisesMessage(services.TeachingError, "financial hold"):
            services.submit_work(self.ruth, exam, self.ruth.student.user, text="Answers")
        self.client.force_login(self.ruth.student.user)
        page = self.client.get(reverse("teaching:assignment", args=[self.section.pk, exam.pk]))
        self.assertContains(page, "financial hold")
        # Regular work is not blocked.
        services.submit_work(self.ruth, self.assignment("Paper"), self.ruth.student.user, text="Essay")

    def test_scores_saved_from_assignment_page(self):
        a = self.assignment()
        self.client.force_login(self.instructor)
        self.client.post(reverse("teaching:assignment", args=[self.section.pk, a.pk]), {
            f"r{self.ruth.id}-score": "91.5", f"r{self.ruth.id}-feedback": "Good work",
            f"r{self.boaz.id}-score": "", f"r{self.boaz.id}-excused": "1",
        })
        ruth = Submission.objects.get(registration=self.ruth)
        self.assertEqual(ruth.score, Decimal("91.5"))
        self.assertEqual(ruth.graded_by, self.instructor)
        self.assertTrue(Submission.objects.get(registration=self.boaz).is_excused)


class AttendanceTests(TeachingTestBase):
    def sessions(self, n):
        return [ClassSession.objects.create(section=self.section, date=FIRST_CLASS + timedelta(weeks=i)) for i in range(n)]

    def mark(self, session, status, registration=None):
        registration = registration or self.ruth
        with mock.patch("django.utils.timezone.localdate", return_value=date(2027, 7, 1)):
            return services.record_attendance(session, {registration.id: status}, self.instructor)

    def test_weekly_sessions_on_meeting_day(self):
        self.assertEqual(services.create_weekly_sessions(self.section), 12)
        dates = list(self.section.class_sessions.values_list("date", flat=True))
        self.assertEqual(dates[0], date(2027, 3, 30))                 # first Tuesday on or after Mar 29
        self.assertTrue(all(d.weekday() == 1 for d in dates))
        self.assertEqual(services.create_weekly_sessions(self.section), 0)   # safe to run again

    def test_flag_raised_at_fourth_absence(self):
        s = self.sessions(5)
        for session in s[:3]:
            self.assertEqual(self.mark(session, "absent"), [])
        self.assertFalse(AttendanceFlag.objects.exists())
        flags = self.mark(s[3], "absent")
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0].absences, 4)
        self.assertEqual(flags[0].outcome, AttendanceFlag.Outcome.OPEN)
        self.mark(s[4], "absent")
        self.assertEqual(AttendanceFlag.objects.get().absences, 5)  # one flag, kept up to date

    def test_zoom_late_and_excused_do_not_count_by_default(self):
        s = self.sessions(4)
        for session, status in zip(s, ["zoom", "late", "excused", "absent"]):
            self.mark(session, status)
        self.assertEqual(services.absence_count(self.ruth), 1)
        settings = TeachingSettings.load()
        settings.excused_absences_count = True
        settings.save()
        self.assertEqual(services.absence_count(self.ruth), 2)

    def test_cannot_take_attendance_for_a_future_class(self):
        future = ClassSession.objects.create(section=self.section, date=timezone.localdate() + timedelta(days=3))
        with self.assertRaises(services.TeachingError):
            services.record_attendance(future, {self.ruth.id: "absent"}, self.instructor)

    def test_dean_reviews_flag(self):
        s = self.sessions(4)
        for session in s:
            self.mark(session, "absent")
        flag = AttendanceFlag.objects.get()
        self.client.force_login(self.dean)
        self.assertContains(self.client.get(reverse("teaching:flags")), "Ruth")
        self.client.post(reverse("teaching:review_flag", args=[flag.pk]), {"outcome": "warned", "note": "Spoke with her"})
        flag.refresh_from_db()
        self.assertEqual(flag.outcome, "warned")
        self.assertEqual(flag.reviewed_by, self.dean)


class FinalGradeTests(TeachingTestBase):
    def test_submit_final_grades(self):
        audit = self.enroll("naomi", "Naomi", "Moab", is_audit=True)
        entries = {self.ruth.id: ("B", ""), self.boaz.id: ("I", "C")}
        self.assertEqual(services.submit_final_grades(self.section, entries, self.instructor), 3)
        for reg in (self.ruth, self.boaz, audit):
            reg.refresh_from_db()
        self.assertEqual((self.ruth.grade, self.boaz.grade, audit.grade), ("B", "I", "AU"))
        inc = Incomplete.objects.get(registration=self.boaz)
        self.assertEqual(inc.earned_grade, "C")
        self.assertEqual(inc.deadline, self.term.incomplete_deadline)
        self.assertEqual(GradeChange.objects.filter(changed_by=self.instructor).count(), 3)

    def test_every_student_needs_a_grade(self):
        with self.assertRaisesMessage(services.TeachingError, "Boaz"):
            services.submit_final_grades(self.section, {self.ruth.id: ("A", "")}, self.instructor)
        self.ruth.refresh_from_db()
        self.assertEqual(self.ruth.grade, "")      # nothing saved

    def test_incomplete_needs_earned_grade(self):
        with self.assertRaises(services.TeachingError):
            services.submit_final_grades(self.section, {self.ruth.id: ("I", ""), self.boaz.id: ("A", "")}, self.instructor)

    def test_only_dean_changes_submitted_grade_with_reason(self):
        services.submit_final_grades(self.section, {self.ruth.id: ("C", ""), self.boaz.id: ("A", "")}, self.instructor)
        with self.assertRaisesMessage(services.TeachingError, "already submitted"):
            services.submit_final_grades(self.section, {self.ruth.id: ("B", ""), self.boaz.id: ("A", "")}, self.instructor)
        with self.assertRaises(services.TeachingError):
            services.change_final_grade(self.ruth, "B", self.instructor, "Regraded paper")
        with self.assertRaisesMessage(services.TeachingError, "reason"):
            services.change_final_grade(self.ruth, "B", self.dean, "")
        services.change_final_grade(self.ruth, "B", self.dean, "Regraded paper")
        self.ruth.refresh_from_db()
        self.assertEqual(self.ruth.grade, "B")
        log = GradeChange.objects.filter(registration=self.ruth).first()
        self.assertEqual((log.old_grade, log.new_grade, log.changed_by, log.reason), ("C", "B", self.dean, "Regraded paper"))

    def test_final_grade_page_submits(self):
        self.client.force_login(self.instructor)
        url = reverse("teaching:final_grades", args=[self.section.pk])
        self.client.post(url, {f"r{self.ruth.id}-grade": "A", f"r{self.boaz.id}-grade": "D"})
        self.ruth.refresh_from_db()
        self.assertEqual(self.ruth.grade, "A")
        self.assertContains(self.client.get(url), "Submitted")

    def test_financial_hold_hides_final_grade(self):
        services.submit_final_grades(self.section, {self.ruth.id: ("A", ""), self.boaz.id: ("A", "")}, self.instructor)
        Hold.objects.create(student=self.ruth.student, kind="financial", reason="Unpaid")
        self.client.force_login(self.ruth.student.user)
        page = self.client.get(reverse("teaching:course", args=[self.section.pk]))
        self.assertContains(page, "held because of a financial hold")
        self.assertNotContains(page, "Final grade: A")

    def test_withdrawn_students_skipped(self):
        self.boaz.status = Registration.Status.WITHDRAWN
        self.boaz.grade = "WP"
        self.boaz.save()
        services.submit_final_grades(self.section, {self.ruth.id: ("A", "")}, self.instructor)
        self.boaz.refresh_from_db()
        self.assertEqual(self.boaz.grade, "WP")

    def test_no_submissions_after_final_grades(self):
        a = self.assignment()
        services.submit_final_grades(self.section, {self.ruth.id: ("A", ""), self.boaz.id: ("A", "")}, self.instructor)
        with self.assertRaises(services.TeachingError):
            services.submit_work(self.ruth, a, self.ruth.student.user, text="Late essay")


class IncompleteTests(TeachingTestBase):
    def setUp(self):
        super().setUp()
        services.submit_final_grades(self.section, {self.ruth.id: ("I", "B"), self.boaz.id: ("A", "")}, self.instructor)
        self.inc = Incomplete.objects.get()

    def test_becomes_earned_grade_after_two_weeks(self):
        deadline = self.term.end_date + timedelta(days=14)
        self.assertEqual(self.inc.deadline, deadline)
        self.assertEqual(services.process_incompletes(today=deadline), (0, 0))
        self.assertEqual(services.process_incompletes(today=deadline + timedelta(days=1)), (1, 0))
        self.ruth.refresh_from_db()
        self.assertEqual(self.ruth.grade, "B")
        self.inc.refresh_from_db()
        self.assertIsNotNone(self.inc.resolved_on)

    def test_dean_extends_up_to_one_year_then_stays_i(self):
        with self.assertRaisesMessage(services.TeachingError, "at the latest"):
            services.extend_incomplete(self.inc, self.term.end_date + timedelta(days=400), "Illness", self.dean)
        with self.assertRaises(services.TeachingError):
            services.extend_incomplete(self.inc, self.term.end_date + timedelta(days=60), "Illness", self.instructor)
        until = self.term.end_date + timedelta(days=60)
        services.extend_incomplete(self.inc, until, "Illness (letter on file)", self.dean)
        self.assertEqual(services.process_incompletes(today=self.inc.deadline + timedelta(days=5)), (0, 0))
        self.assertEqual(services.process_incompletes(today=until + timedelta(days=1)), (0, 1))
        self.ruth.refresh_from_db()
        self.assertEqual(self.ruth.grade, "I")

    def test_grade_change_closes_incomplete(self):
        services.change_final_grade(self.ruth, "A", self.dean, "Work finished")
        self.inc.refresh_from_db()
        self.assertIsNotNone(self.inc.resolved_on)

    def test_command_runs(self):
        out = StringIO()
        call_command("process_incompletes", stdout=out)
        self.assertIn("Incomplete", out.getvalue())


class LocalEnvFileTests(TestCase):
    def test_creates_env_with_random_secret_key(self):
        from config import local_env
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / ".env.example").write_text("DJANGO_DEBUG=True\nDJANGO_SECRET_KEY=\n")
            with mock.patch.object(local_env, "ENV_FILE", folder / ".env"), \
                    mock.patch.object(local_env, "EXAMPLE_FILE", folder / ".env.example"), \
                    mock.patch("sys.stderr", StringIO()):
                local_env.ensure_env_file()
                text = (folder / ".env").read_text()
                self.assertIn("DJANGO_DEBUG=True", text)
                key = [line for line in text.splitlines() if line.startswith("DJANGO_SECRET_KEY=")][0].split("=", 1)[1]
                self.assertGreater(len(key), 40)
                (folder / ".env").write_text("KEEP=1\n")
                local_env.ensure_env_file()          # never overwrites an existing .env
                self.assertEqual((folder / ".env").read_text(), "KEEP=1\n")
