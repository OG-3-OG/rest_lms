from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from academics.models import Program
from students.models import ProgramEnrollment, Student


def make_program(code="BTH-AA"):
    return Program.objects.create(
        code=code, name=code, level="associate",
        credits_required=72, cumulative_credits_required=72, min_rlst_credits=30,
    )


class StudentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("stu", password="x-long-password", first_name="Ruth", last_name="Moab")
        self.student = Student.objects.create(user=self.user)

    def test_student_number_is_assigned(self):
        self.assertEqual(self.student.student_number, f"RLST{self.student.pk:05d}")

    def test_one_active_enrollment_per_program(self):
        program = make_program()
        ProgramEnrollment.objects.create(student=self.student, program=program)
        with self.assertRaises(IntegrityError):
            ProgramEnrollment.objects.create(student=self.student, program=program)

    def test_can_reenroll_after_withdrawing(self):
        program = make_program()
        ProgramEnrollment.objects.create(student=self.student, program=program, status=ProgramEnrollment.Status.WITHDRAWN)
        ProgramEnrollment.objects.create(student=self.student, program=program)
        self.assertEqual(self.student.active_enrollments.count(), 1)

    def test_student_sees_own_record_on_home_page(self):
        ProgramEnrollment.objects.create(student=self.student, program=make_program("RE-AA"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("home"))
        self.assertContains(response, self.student.student_number)
        self.assertContains(response, "RE-AA")
