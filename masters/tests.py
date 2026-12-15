import io
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academics.models import Course, Term
from accounts import roles
from accounts.models import User
from registration.models import Section
from teaching.models import Assignment, CoursePage, GradeCategory, Material

from . import services, syllabus_import
from .models import MasterAssignment, MasterCourse, MasterGradeCategory, MasterMaterial

MEDIA = tempfile.mkdtemp(prefix="rlst-test-media-")


def make_user(username, role=None, **extra):
    user = User.objects.create_user(username, password="a-long-test-password", **extra)
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


def next_monday(days_ahead):
    day = timezone.localdate() + timedelta(days=days_ahead)
    return day + timedelta(days=(0 - day.weekday()) % 7)


def docx_bytes(paragraphs):
    import docx
    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def pptx_bytes(titles):
    from pptx import Presentation
    deck = Presentation()
    for title in titles:
        slide = deck.slides.add_slide(deck.slide_layouts[0])
        slide.shapes.title.text = title
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class MasterTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = make_user("registrar", roles.ADMINISTRATOR)
        self.dean = make_user("dean", roles.DEAN)
        self.instructor = make_user("teacher", roles.INSTRUCTOR, first_name="Paul", last_name="Teacher")
        self.other_instructor = make_user("other", roles.INSTRUCTOR)
        self.course = Course.objects.get(code="BTH 1200")
        self.next_term = Term.objects.create(season="spring", year=2030, first_class_date=next_monday(60))
        self.running_term = Term.objects.create(season="fall", year=2026, first_class_date=next_monday(-30))
        self.master = MasterCourse.objects.create(
            course=self.course, objectives="Know the doctrine of God\nKnow the doctrine of Scripture",
            required_texts="Systematic Theology, Wayne Grudem", policies="Late work loses 10% a day.",
            syllabus="Week 1: Scripture", is_ready=True,
        )
        papers = MasterGradeCategory.objects.create(master=self.master, name="Papers", weight=Decimal("60"))
        MasterGradeCategory.objects.create(master=self.master, name="Exams", weight=Decimal("40"))
        self.master_paper = MasterAssignment.objects.create(
            master=self.master, category=papers, title="Doctrine paper", points=Decimal("50"), due_week=3, is_locked=True,
        )
        MasterAssignment.objects.create(master=self.master, title="Reflection", points=Decimal("10"), is_locked=False)
        MasterMaterial.objects.create(master=self.master, title="Reading guide", description="Read ch. 1-4", week=1, is_locked=True)
        MasterMaterial.objects.create(master=self.master, title="Optional video", link="https://example.com/v", is_locked=False)

    def section(self, term=None, code="A", instructor=None, **kwargs):
        return Section.objects.create(course=self.course, term=term or self.next_term, section_code=code,
                                      instructor=instructor or self.instructor, meeting_days="Tuesday", **kwargs)


class CopyTests(MasterTestBase):
    def test_new_section_gets_a_copy_of_a_ready_master(self):
        section = self.section()
        page = CoursePage.objects.get(section=section)
        self.assertEqual(page.master, self.master)
        self.assertIsNotNone(page.copied_from_master_at)
        self.assertIn("doctrine of God", page.objectives)
        self.assertEqual(page.description, self.course.description)   # catalog description when the master has none
        self.assertEqual(sorted(page.locked_fields), sorted(["description", "objectives", "required_texts", "policies", "grading"]))
        self.assertEqual({(c.name, c.weight) for c in section.grade_categories.all()},
                         {("Papers", Decimal("60")), ("Exams", Decimal("40"))})
        paper = section.assignments.get(title="Doctrine paper")
        self.assertTrue(paper.is_locked)
        self.assertEqual(paper.category.name, "Papers")
        self.assertEqual(paper.points, Decimal("50"))
        self.assertFalse(section.assignments.get(title="Reflection").is_locked)
        self.assertEqual(section.materials.count(), 2)
        self.assertTrue(section.materials.get(title="Reading guide").is_locked)

    def test_due_week_becomes_class_day_at_midnight(self):
        section = self.section()
        due = timezone.localtime(section.assignments.get(title="Doctrine paper").due_at)
        first = self.next_term.first_class_date                # a Monday; class meets Tuesdays
        self.assertEqual(due.date(), first + timedelta(days=1, weeks=2))
        self.assertEqual((due.hour, due.minute), (23, 59))
        self.assertIsNone(section.assignments.get(title="Reflection").due_at)

    def test_master_not_ready_is_not_copied(self):
        self.master.is_ready = False
        self.master.save()
        section = self.section()
        self.assertFalse(services.has_copy(section))
        self.assertEqual(section.assignments.count(), 0)

    def test_running_term_is_not_copied_automatically(self):
        section = self.section(term=self.running_term)
        self.assertFalse(services.has_copy(section))

    def test_copied_once_even_when_saved_again(self):
        section = self.section()
        section.room = "Room 2"
        section.save()
        self.assertEqual(section.assignments.count(), 2)
        with self.assertRaises(services.MasterError):
            services.copy_master_to_section(self.master, section)

    def test_master_changes_reach_future_sections_only(self):
        section = self.section()
        self.master.objectives = "A brand new objective"
        self.master.save()
        self.master_paper.points = Decimal("80")
        self.master_paper.save()
        MasterMaterial.objects.create(master=self.master, title="New handout", description="x")
        section.refresh_from_db()
        self.assertIn("doctrine of God", section.page.objectives)
        self.assertEqual(section.assignments.get(title="Doctrine paper").points, Decimal("50"))
        self.assertFalse(section.materials.filter(title="New handout").exists())
        later = self.section(code="B")
        self.assertEqual(later.page.objectives, "A brand new objective")
        self.assertEqual(later.assignments.get(title="Doctrine paper").points, Decimal("80"))

    def test_instructor_edits_never_change_the_master(self):
        section = self.section()
        reflection = section.assignments.get(title="Reflection")
        reflection.title = "My reflection"
        reflection.save()
        self.assertTrue(MasterAssignment.objects.filter(title="Reflection").exists())

    def test_files_are_copied_not_shared(self):
        self.master.syllabus_file.save("syllabus.txt", SimpleUploadedFile("syllabus.txt", b"hello"))
        self.master.syllabus_file_name = "syllabus.txt"
        self.master.save()
        section = self.section()
        self.assertNotEqual(section.page.syllabus_file.name, self.master.syllabus_file.name)
        self.assertEqual(section.page.syllabus_file.read(), b"hello")

    def test_copy_to_upcoming_sections_fills_sections_set_up_earlier(self):
        self.master.is_ready = False
        self.master.save()
        upcoming = self.section()
        running = self.section(term=self.running_term)
        self.master.is_ready = True
        self.master.save()
        copied = services.copy_to_upcoming_sections(self.master)
        self.assertEqual(copied, [upcoming])
        self.assertTrue(services.has_copy(upcoming))
        self.assertFalse(services.has_copy(running))

    def test_instructor_can_take_the_master_into_a_running_section(self):
        section = self.section(term=self.running_term)
        self.client.force_login(self.instructor)
        self.client.post(reverse("masters:copy_into_section", args=[section.pk]))
        self.assertTrue(services.has_copy(section))
        self.client.force_login(self.other_instructor)
        other = self.section(term=self.running_term, code="B")
        self.assertEqual(self.client.post(reverse("masters:copy_into_section", args=[other.pk])).status_code, 403)


class CopyForwardTests(MasterTestBase):
    def test_copies_sections_with_instructors_and_master(self):
        old = self.section(term=self.running_term, meeting_time="7 PM", zoom_url="https://zoom.us/j/1")
        Section.objects.create(course=Course.objects.get(code="SOM 1100"), term=self.running_term, instructor=self.other_instructor)
        created, skipped = services.copy_sections_forward(self.running_term, self.next_term)
        self.assertEqual(len(created), 2)
        new = self.next_term.sections.get(course=self.course)
        self.assertEqual((new.instructor, new.meeting_time, new.zoom_url), (self.instructor, "7 PM", ""))
        self.assertTrue(services.has_copy(new))
        self.assertFalse(services.has_copy(old))
        again, skipped = services.copy_sections_forward(self.running_term, self.next_term)
        self.assertEqual((len(again), len(skipped)), (0, 2))

    def test_refuses_a_term_that_has_started(self):
        with self.assertRaises(services.MasterError):
            services.copy_sections_forward(self.next_term, self.running_term)

    def test_page_needs_section_permission(self):
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(reverse("masters:copy_term")).status_code, 403)
        self.client.force_login(self.dean)
        response = self.client.post(reverse("masters:copy_term"), {
            "from_term": self.running_term.pk, "to_term": self.next_term.pk, "keep_instructors": "",
        })
        self.assertEqual(response.status_code, 200)


class LockTests(MasterTestBase):
    def setUp(self):
        super().setUp()
        self.sec = self.section()

    def test_instructor_cannot_change_locked_page_parts(self):
        self.client.force_login(self.instructor)
        self.client.post(reverse("teaching:edit_page", args=[self.sec.pk]), {
            "welcome": "Hello class", "objectives": "Changed", "required_texts": "Changed", "syllabus": "My schedule",
            "description": "Changed", "policies": "Changed",
        })
        page = CoursePage.objects.get(section=self.sec)
        self.assertEqual(page.welcome, "Hello class")
        self.assertEqual(page.syllabus, "My schedule")       # syllabus is not locked by default
        self.assertIn("doctrine of God", page.objectives)
        self.assertEqual(page.policies, "Late work loses 10% a day.")

    def test_dean_can_change_locked_parts(self):
        self.client.force_login(self.dean)
        self.client.post(reverse("teaching:edit_page", args=[self.sec.pk]), {"objectives": "Dean's change"})
        self.assertEqual(CoursePage.objects.get(section=self.sec).objectives, "Dean's change")

    def test_locked_assignment_keeps_work_and_points_but_due_date_can_move(self):
        paper = self.sec.assignments.get(title="Doctrine paper")
        self.client.force_login(self.instructor)
        self.client.post(reverse("teaching:assignment_edit", args=[self.sec.pk, paper.pk]), {
            "title": "Easier paper", "points": "5", "due_at": "2030-05-01T20:00", "is_published": "on",
            "category": GradeCategory.objects.get(section=self.sec, name="Exams").pk,
        })
        paper.refresh_from_db()
        self.assertEqual((paper.title, paper.points, paper.category.name), ("Doctrine paper", Decimal("50"), "Papers"))
        self.assertEqual(timezone.localtime(paper.due_at).date().isoformat(), "2030-05-01")
        response = self.client.post(reverse("teaching:assignment_delete", args=[self.sec.pk, paper.pk]))
        self.assertTrue(Assignment.objects.filter(pk=paper.pk).exists())
        self.assertEqual(response.status_code, 302)

    def test_unlocked_master_items_are_fully_editable(self):
        reflection = self.sec.assignments.get(title="Reflection")
        self.client.force_login(self.instructor)
        self.client.post(reverse("teaching:assignment_delete", args=[self.sec.pk, reflection.pk]))
        self.assertFalse(Assignment.objects.filter(pk=reflection.pk).exists())

    def test_locked_material_can_be_hidden_not_removed(self):
        guide = self.sec.materials.get(title="Reading guide")
        self.client.force_login(self.instructor)
        self.client.post(reverse("teaching:material_edit", args=[self.sec.pk, guide.pk]),
                         {"title": "Changed", "description": "gone"})
        guide.refresh_from_db()
        self.assertEqual(guide.title, "Reading guide")
        self.assertFalse(guide.is_visible)
        self.client.post(reverse("teaching:material_delete", args=[self.sec.pk, guide.pk]))
        self.assertTrue(Material.objects.filter(pk=guide.pk).exists())

    def test_locked_grade_weights(self):
        self.client.force_login(self.instructor)
        papers = GradeCategory.objects.get(section=self.sec, name="Papers")
        self.client.post(reverse("teaching:categories", args=[self.sec.pk]), {"delete": papers.pk})
        self.client.post(reverse("teaching:categories", args=[self.sec.pk]), {"name": "Quizzes", "weight": "10"})
        self.assertEqual(self.sec.grade_categories.count(), 2)
        self.client.force_login(self.dean)
        self.client.post(reverse("teaching:categories", args=[self.sec.pk]), {"name": "Quizzes", "weight": "10"})
        self.assertEqual(self.sec.grade_categories.count(), 3)

    def test_unlocking_in_master_frees_future_sections(self):
        self.master.lock_objectives = False
        self.master.save()
        later = self.section(code="B")
        self.assertNotIn("objectives", later.page.locked_fields)
        self.assertIn("objectives", CoursePage.objects.get(section=self.sec).locked_fields)


class PageTests(MasterTestBase):
    def test_administrator_builds_and_edits(self):
        course = Course.objects.get(code="SOM 1100")
        self.client.force_login(self.admin)
        self.client.post(reverse("masters:detail", args=[course.pk]))
        master = MasterCourse.objects.get(course=course)
        self.assertFalse(master.is_ready)
        response = self.client.post(reverse("masters:edit", args=[course.pk]), {
            "is_ready": "on", "objectives": "Survey the Old Testament", "lock_objectives": "on",
        })
        self.assertEqual(response.status_code, 302)
        master.refresh_from_db()
        self.assertTrue(master.is_ready)
        self.assertEqual(master.locked_parts, ["objectives"])
        self.client.post(reverse("masters:assignment_new", args=[course.pk]), {"title": "Quiz", "points": "20", "due_week": "2", "is_locked": "on"})
        self.client.post(reverse("masters:material_new", args=[course.pk]), {"title": "Notes", "description": "x"})
        self.client.post(reverse("masters:categories", args=[course.pk]), {"name": "Quizzes", "weight": "100"})
        self.assertEqual((master.assignments.count(), master.materials.count(), master.grade_categories.count()), (1, 1, 1))
        for name in ("list", "import", "copy_term"):
            self.assertEqual(self.client.get(reverse(f"masters:{name}")).status_code, 200)
        self.assertEqual(self.client.get(reverse("masters:detail", args=[course.pk])).status_code, 200)

    def test_who_sees_masters(self):
        self.section()
        detail = reverse("masters:detail", args=[self.course.pk])
        other = reverse("masters:detail", args=[Course.objects.get(code="SOM 1100").pk])
        self.client.force_login(self.instructor)
        self.assertEqual(self.client.get(detail).status_code, 200)
        self.assertEqual(self.client.get(other).status_code, 403)
        self.assertEqual(self.client.post(reverse("masters:edit", args=[self.course.pk]), {}).status_code, 403)
        self.client.force_login(self.other_instructor)
        self.assertEqual(self.client.get(detail).status_code, 403)
        self.client.force_login(self.dean)
        self.assertEqual(self.client.get(other).status_code, 200)
        self.assertEqual(self.client.get(reverse("masters:edit", args=[self.course.pk])).status_code, 403)
        student = make_user("ruth", roles.STUDENT)
        self.client.force_login(student)
        self.assertEqual(self.client.get(reverse("masters:list")).status_code, 403)

    def test_courses_pages_link_to_the_master(self):
        section = self.section()
        self.client.force_login(self.instructor)
        url = reverse("masters:detail", args=[self.course.pk])
        self.assertContains(self.client.get(reverse("teaching:my_courses")), url)
        self.assertContains(self.client.get(reverse("teaching:course", args=[section.pk])), url)
        self.assertContains(self.client.get(reverse("teaching:course", args=[section.pk])), "Set by the school")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("teaching:my_courses") + f"?term={self.next_term.pk}"), url)
        self.assertContains(self.client.get(reverse("home")), reverse("masters:list"))


class SyllabusImportTests(MasterTestBase):
    def known(self):
        return {code.replace(" ", ""): code for code in Course.objects.values_list("code", flat=True)}

    def titles(self):
        return dict(Course.objects.values_list("code", "title"))

    def test_reads_a_syllabus_with_headings(self):
        data = docx_bytes([
            "BTH 2200 Foundations of Christian Doctrine II", "Course Description", "A study of the doctrines.",
            "Course Objectives", "• Explain the Trinity", "• Defend the resurrection",
            "Required Texts", "1. Grudem, Systematic Theology", "Grading", "Papers ........ 40%", "Midterm exam - 25%",
            "Final exam: 35%", "A 90-100%", "Attendance Policy", "Attend every class.", "Late Work", "10% a day.",
        ])
        parsed = syllabus_import.parse("syllabus.docx", data, self.known(), self.titles())
        self.assertEqual(parsed.course_code, "BTH 2200")
        self.assertEqual(parsed.parts["objectives"], "Explain the Trinity\nDefend the resurrection")
        self.assertEqual(parsed.parts["required_texts"], "Grudem, Systematic Theology")
        self.assertEqual(parsed.grade_weights, [("Papers", Decimal("40")), ("Midterm exam", Decimal("25")), ("Final exam", Decimal("35"))])
        self.assertIn("Late Work", parsed.parts["policies"])
        self.assertFalse(parsed.is_outline)

    def test_reads_an_rlst_course_outline(self):
        data = docx_bytes([" SSO 3300 – Church History I", "Course Outline",
                           "Book: Christianity Through the Centuries by Earle E. Cairns", "Introduction", "What is Church History? (p. 17)"])
        parsed = syllabus_import.parse("Christianity_Through_the_Centuries_Outline.docx", data, self.known(), self.titles())
        self.assertEqual(parsed.course_code, "SSO 3300")
        self.assertEqual(parsed.parts["required_texts"], "Christianity Through the Centuries by Earle E. Cairns")
        self.assertTrue(parsed.is_outline)

    def test_finds_course_by_title(self):
        self.assertEqual(syllabus_import.find_course_by_title("Church_History_1.pptx", "", self.titles())[0], "SSO 3300")
        self.assertEqual(syllabus_import.find_course_by_title("Introduction to Praise and Worship.pptx", "", self.titles())[0], "BTH 1400")
        code, note = syllabus_import.find_course_by_title("Foundations of Christian Doctrine.pptx", "", self.titles())
        self.assertEqual(code, "BTH 1200")
        self.assertIn("Check this", note)
        self.assertEqual(syllabus_import.find_course_by_title("Adobe Scan Apr 05.pdf", "", self.titles())[0], "")

    def test_reads_slides(self):
        text = syllabus_import.extract_text("deck.pptx", pptx_bytes(["Church History 1", "What is Church History?"]))
        self.assertIn("What is Church History?", text)

    def test_unsupported_files(self):
        for name in ("old.doc", "old.ppt", "sheet.xlsx"):
            with self.assertRaises(syllabus_import.SyllabusError):
                syllabus_import.extract_text(name, b"x")

    def test_upload_preview_and_save(self):
        self.client.force_login(self.admin)
        data = docx_bytes(["SOM 1100 Old Testament Survey", "Course Outline", "Book: Encountering the Old Testament",
                           "Chapter 1: What Is the Old Testament? (p. 1)"])
        response = self.client.post(reverse("masters:import"), {
            "kind": "syllabus", "file": SimpleUploadedFile("Old Testament Survey.docx", data)})
        self.assertContains(response, "Encountering the Old Testament")
        token = response.context["token"]
        course = Course.objects.get(code="SOM 1100")
        response = self.client.post(reverse("masters:import"), {
            "step": "save", "token": token, "filename": "Old Testament Survey.docx", "course": course.pk,
            "use_required_texts": "1", "required_texts": "Encountering the Old Testament", "use_syllabus": "1",
            "weights": "",
        })
        self.assertRedirects(response, reverse("masters:detail", args=[course.pk]))
        master = MasterCourse.objects.get(course=course)
        self.assertEqual(master.required_texts, "Encountering the Old Testament")
        self.assertIn("Chapter 1", master.syllabus)
        self.assertEqual(master.syllabus_file_name, "Old Testament Survey.docx")
        self.assertFalse(master.is_ready)

    def test_upload_material(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("masters:import"), {
            "kind": "material", "week": "2", "required": "on",
            "file": SimpleUploadedFile("History_of_Cults.pptx", pptx_bytes(["History of Cults"]))})
        course = Course.objects.get(code="MIS 4800")
        self.assertRedirects(response, reverse("masters:detail", args=[course.pk]) + "#materials", fetch_redirect_response=False)
        material = MasterMaterial.objects.get(master__course=course)
        self.assertEqual((material.title, material.week, material.is_locked), ("History of Cults", 2, True))

    def test_bad_token_is_refused(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("masters:import"), {"step": "save", "token": "../../settings.py"})
        self.assertEqual(response.status_code, 404)

    def test_folder_command(self):
        folder = tempfile.mkdtemp(prefix="rlst-syllabi-")
        try:
            with open(f"{folder}/Handbook.docx", "wb") as f:
                f.write(docx_bytes(["SSO 3200 – Survey of Bible Customs", "Course Outline", "Book: Handbook of Life in Bible Times"]))
            with open(f"{folder}/Church_History_1.pptx", "wb") as f:
                f.write(pptx_bytes(["Church History 1"]))
            with open(f"{folder}/scan.pdf", "wb") as f:
                f.write(b"not really a pdf")
            out = StringIO()
            call_command("import_syllabi", folder, stdout=out)
            self.assertIn("2 of 3 file(s) can be imported", out.getvalue())
            self.assertFalse(MasterCourse.objects.filter(course__code="SSO 3200").exists())
            with open(f"{folder}/map.csv", "w") as f:
                f.write("file,course,kind\nscan.pdf,BTH 3800,material\nmap.csv,,skip\n")
            call_command("import_syllabi", folder, "--commit", "--map", f"{folder}/map.csv", stdout=StringIO())
            self.assertEqual(MasterCourse.objects.get(course__code="SSO 3200").required_texts, "Handbook of Life in Bible Times")
            self.assertTrue(MasterMaterial.objects.filter(master__course__code="SSO 3300", title="Church History 1").exists())
            self.assertTrue(MasterMaterial.objects.filter(master__course__code="BTH 3800", file_name="scan.pdf").exists())
        finally:
            shutil.rmtree(folder, ignore_errors=True)
