import shutil
import tempfile
from datetime import date
from io import StringIO

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from academics.models import Program
from accounts import roles
from accounts.models import User
from records import services as records
from students.models import ProgramEnrollment, Student

from . import services
from .models import FinalProject, Stage, Submission, ThesisSettings

MEDIA = tempfile.mkdtemp(prefix="rlst-theses-test-media-")


def make_user(username, role=None, **extra):
    user = User.objects.create_user(username, password="a-long-test-password", **extra)
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


def pdf(name="draft.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 test", content_type="application/pdf")


@override_settings(MEDIA_ROOT=MEDIA)
class ThesisTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = make_user("admin", roles.ADMINISTRATOR)
        self.dean = make_user("dean", roles.DEAN)
        self.advisor = make_user("adv", roles.ADVISOR)
        user = make_user("tim", roles.STUDENT, first_name="Tim", last_name="Othy", email="tim@example.com")
        self.student = Student.objects.create(user=user, status="active", advisor=self.advisor)
        self.enrollment = ProgramEnrollment.objects.create(
            student=self.student, program=Program.objects.get(code="MBT"), started_on=date(2026, 3, 1))
        self.project = services.project_for(self.enrollment)

    def approve_current(self, file=True, title=""):
        s = services.submit(self.project, self.student.user, file=pdf() if file else None, proposed_title=title)
        return services.decide(s, self.admin, approve=True)

    def test_default_stages_and_due_date(self):
        self.assertEqual([s.name for s in self.project.stages()], ["Title approval", "Draft approval", "Final approval"])
        self.assertEqual(len(Stage.objects.filter(kind="dissertation")), 4)
        # Started March 2026, 12 months -> March 2027 -> next Feb 1 is 2028.
        self.assertEqual(self.project.due_date, date(2028, 2, 1))
        self.assertEqual(services.default_due_date("thesis", date(2026, 1, 15)), date(2027, 2, 1))
        self.assertEqual(services.default_due_date("dissertation", date(2026, 9, 1)), date(2029, 2, 1))
        self.assertIsNone(services.project_for(ProgramEnrollment.objects.create(
            student=self.student, program=Program.objects.get(code="BTH-AA"))))

    def test_full_thesis_approval_unblocks_graduation_check(self):
        self.approve_current(file=False, title="Grace in Romans")
        self.project.refresh_from_db()
        self.assertEqual(self.project.title, "Grace in Romans")
        self.assertEqual(services.current_stage(self.project).stage.name, "Draft approval")
        self.approve_current()
        self.approve_current()
        self.project.refresh_from_db()
        self.enrollment.refresh_from_db()
        self.assertEqual(self.project.status, FinalProject.Status.APPROVED)
        self.assertIsNotNone(self.enrollment.final_project_approved_on)
        check = [c for c in records.graduation_checks(self.enrollment) if "thesis" in c.label][0]
        self.assertTrue(check.ok)
        with self.assertRaises(services.ThesisError):
            services.submit(self.project, self.student.user, file=pdf())

    def test_return_needs_comments_and_allows_resubmission(self):
        self.approve_current(file=False, title="T")
        s = services.submit(self.project, self.student.user, file=pdf())
        with self.assertRaises(services.ThesisError):
            services.submit(self.project, self.student.user, file=pdf())  # already waiting
        with self.assertRaises(services.ThesisError):
            services.decide(s, self.admin, approve=False)
        services.decide(s, self.admin, approve=False, feedback="Fix chapter 2")
        row = services.current_stage(self.project)
        self.assertEqual((row.stage.name, row.state), ("Draft approval", "returned"))
        services.submit(self.project, self.student.user, file=pdf())
        with self.assertRaises(services.ThesisError):
            services.decide(s, self.admin, approve=True)  # already decided

    def test_rules_for_files_and_titles(self):
        with self.assertRaises(services.ThesisError):
            services.submit(self.project, self.student.user)  # title stage needs a title
        self.approve_current(file=False, title="T")
        with self.assertRaises(services.ThesisError):
            services.submit(self.project, self.student.user)  # draft needs a file
        ThesisSettings.objects.update_or_create(pk=1, defaults={"max_upload_mb": 0})
        with self.assertRaises(services.ThesisError):
            services.submit(self.project, self.student.user, file=pdf())

    def test_overdue(self):
        self.assertFalse(services.is_overdue(self.project, today=date(2027, 1, 1)))
        # Title stage due 150 days before Feb 1 2028 = Sep 4 2027.
        self.assertTrue(services.is_overdue(self.project, today=date(2027, 9, 10)))
        services.submit(self.project, self.student.user, proposed_title="T")
        self.assertFalse(services.is_overdue(self.project, today=date(2027, 9, 10)))  # waiting on us, not them

    def test_stage_edits_apply(self):
        Stage.objects.filter(kind="thesis", name="Draft approval").update(is_active=False)
        self.approve_current(file=False, title="T")
        self.approve_current()
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, FinalProject.Status.APPROVED)

    def test_preapproved_enrollment(self):
        e = ProgramEnrollment.objects.create(student=self.student, program=Program.objects.get(code="DMIN"),
                                             final_project_approved_on=date(2025, 1, 20))
        p = services.project_for(e)
        self.assertEqual((p.status, p.approved_on, p.kind), (FinalProject.Status.APPROVED, date(2025, 1, 20), "dissertation"))

    def test_ensure_projects(self):
        other = Student.objects.create(user=make_user("ann", roles.STUDENT), status="active")
        ProgramEnrollment.objects.create(student=other, program=Program.objects.get(code="DMIN"))
        ProgramEnrollment.objects.create(student=other, program=Program.objects.get(code="BTH-BA"))
        self.assertEqual(services.ensure_projects(), 1)
        self.assertEqual(services.ensure_projects(), 0)

    # ---------------------------------------------------------------- pages

    def test_student_pages_and_permissions(self):
        self.client.force_login(self.student.user)
        r = self.client.get(reverse("theses:mine"))
        self.assertRedirects(r, reverse("theses:project", args=[self.project.pk]))
        r = self.client.get(reverse("theses:project", args=[self.project.pk]))
        self.assertContains(r, "Title approval")
        self.assertContains(r, "Proposed title")
        self.assertContains(r, ">Thesis</a>")  # nav link
        r = self.client.post(reverse("theses:submit", args=[self.project.pk]), {"proposed_title": "Hope", "note": "n"})
        self.assertEqual(Submission.objects.count(), 1)
        s = Submission.objects.get()
        # Students can't approve their own work.
        r = self.client.post(reverse("theses:decide", args=[s.pk]), {"action": "approve"})
        self.assertEqual(r.status_code, 403)
        # Another student can't see it.
        other = Student.objects.create(user=make_user("eve", roles.STUDENT), status="active")
        self.client.force_login(other.user)
        self.assertEqual(self.client.get(reverse("theses:project", args=[self.project.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("theses:review")).status_code, 403)

    def test_admin_reviews_and_file_download(self):
        services.submit(self.project, self.student.user, proposed_title="Hope")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("theses:review"))
        self.assertContains(r, "Waiting for review (1)")
        s = Submission.objects.get()
        self.client.post(reverse("theses:decide", args=[s.pk]), {"action": "approve", "feedback": "Good"})
        s.refresh_from_db()
        self.assertEqual(s.status, Submission.Status.APPROVED)
        # Staff hands in a paper draft for the student.
        self.client.post(reverse("theses:submit", args=[self.project.pk]), {"file": pdf("paper.pdf")})
        draft = Submission.objects.filter(stage__name="Draft approval").get()
        self.assertEqual(draft.submitted_by, self.admin)
        # Bad file type is refused.
        self.client.post(reverse("theses:decide", args=[draft.pk]), {"action": "return", "feedback": "More"})
        self.client.post(reverse("theses:submit", args=[self.project.pk]), {"file": SimpleUploadedFile("x.exe", b"MZ")})
        self.assertEqual(Submission.objects.filter(stage__name="Draft approval").count(), 1)
        # The advisor and the student can download; the Dean can see; another advisor can't.
        for user, code in ((self.advisor, 200), (self.student.user, 200), (self.dean, 200), (make_user("adv2", roles.ADVISOR), 404)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("theses:download", args=[draft.pk])).status_code, code, user)
        self.client.force_login(self.dean)
        r = self.client.get(reverse("theses:project", args=[self.project.pk]))
        self.assertNotContains(r, "Return for changes")
