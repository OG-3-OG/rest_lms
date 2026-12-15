import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from academics.models import Course, Program, Term
from accounts import roles
from accounts.models import User
from billing import services as billing
from billing.models import AccountEntry
from registration.models import Hold, Registration, Section
from students.models import ProgramEnrollment, Student, TransferCredit

from . import pdf, services
from .models import RecordsSettings, TermStanding, TranscriptRequest

MEDIA = tempfile.mkdtemp(prefix="rlst-records-test-media-")


def make_user(username, role=None, **extra):
    user = User.objects.create_user(username, password="a-long-test-password", **extra)
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


@override_settings(MEDIA_ROOT=MEDIA)
class RecordsTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.fall = Term.objects.create(season="fall", year=2025, first_class_date=date(2025, 9, 8))
        self.winter = Term.objects.create(season="winter", year=2025, first_class_date=date(2025, 12, 8))
        self.spring = Term.objects.create(season="spring", year=2026, first_class_date=date(2026, 3, 30))
        self.student = self.make_student("ruth", "Ruth", "Moab", "BTH-AA")

    def make_student(self, username, first, last, program_code, advisor=None):
        user = make_user(username, roles.STUDENT, first_name=first, last_name=last, email=f"{username}@example.com")
        student = Student.objects.create(user=user, status="active", advisor=advisor, address="1 Main St")
        ProgramEnrollment.objects.create(student=student, program=Program.objects.get(code=program_code),
                                         started_on=date(2025, 9, 1))
        return student

    def take(self, code, term, grade="", credits=None, student=None, is_audit=False, status=Registration.Status.REGISTERED,
             is_retake=False):
        course = Course.objects.get(code=code)
        section, _ = Section.objects.get_or_create(course=course, term=term, section_code="A")
        return Registration.objects.create(
            student=student or self.student, section=section, credits=credits or course.min_credits, grade=grade,
            is_audit=is_audit, status=status, is_retake=is_retake,
        )

    def transfer(self, credits, code=None, grade="B", student=None, **extra):
        return TransferCredit.objects.create(
            student=student or self.student, institution=extra.pop("institution", "Other College"), credits=credits,
            course=Course.objects.get(code=code) if code else None, grade=grade, accepted_on=date(2025, 8, 1), **extra,
        )

    def pay_everything(self, student=None):
        student = student or self.student
        owed = billing.balance(student)
        if owed > 0:
            AccountEntry.objects.create(student=student, kind=AccountEntry.Kind.PAYMENT, description="Paid", amount=owed,
                                        method=AccountEntry.Method.CASH)


class GPATests(RecordsTestBase):
    def test_quality_points_and_grades_not_in_gpa(self):
        self.take("BTH 1200", self.fall, "A")
        self.take("BTH 1300", self.fall, "C")
        self.take("BTH 1400", self.fall, "D")      # 1.0 points, no credit
        self.take("BTH 1500", self.fall, "WP")
        self.take("BTH 1600", self.fall, "S")
        self.take("CCS 2100", self.fall, "I")
        self.take("NTS 1100", self.fall, "AU", is_audit=True)
        s = services.cumulative(self.student)
        self.assertEqual(s.gpa, Decimal("2.33"))   # (12 + 6 + 3) / 9
        self.assertEqual(s.earned, 9)               # A, C, S
        self.assertEqual(s.attempted, 12)           # A, C, D, S (WP, I and audit are not attempted)

    def test_retake_grade_replaces_earlier_grade_in_gpa_only(self):
        first = self.take("BTH 1200", self.fall, "F")
        self.take("BTH 1300", self.fall, "B")
        self.take("BTH 1200", self.winter, "B", is_retake=True)
        self.assertEqual(services.cumulative(self.student).gpa, Decimal("3.00"))
        # Before the retake, the F still counts.
        self.assertEqual(services.cumulative(self.student, through_term=self.fall).gpa, Decimal("1.50"))
        transcript = services.build_transcript(self.student)
        fall_block = transcript.terms[0]
        replaced = [a for a in fall_block.attempts if a.registration == first][0]
        self.assertTrue(replaced.replaced)
        self.assertEqual(fall_block.term_summary.gpa, Decimal("1.50"))  # term GPA as it was
        self.assertEqual(transcript.terms[1].cumulative.gpa, Decimal("3.00"))

    def test_retake_through_equivalent_course(self):
        self.take("MTH 1001", self.fall, "F")
        self.take("SSO 2100", self.winter, "A", is_retake=True)
        self.assertEqual(services.cumulative(self.student).gpa, Decimal("4.00"))

    def test_withdrawn_retake_does_not_replace(self):
        self.take("BTH 1200", self.fall, "D")
        self.take("BTH 1200", self.winter, "WP", status=Registration.Status.WITHDRAWN, is_retake=True)
        self.assertEqual(services.cumulative(self.student).gpa, Decimal("1.00"))

    def test_transfer_credit_counts_toward_credits_not_gpa(self):
        self.take("BTH 1200", self.fall, "B")
        self.transfer(12)
        s = services.cumulative(self.student)
        self.assertEqual(s.gpa, Decimal("3.00"))
        self.assertEqual(s.total_earned, 15)

    def test_dropped_pending_and_in_progress(self):
        self.take("BTH 1200", self.fall, "A")
        self.take("BTH 1300", self.fall, status=Registration.Status.DROPPED)
        self.take("BTH 1400", self.spring)  # in progress
        transcript = services.build_transcript(self.student)
        codes = [a.course.code for b in transcript.terms for a in b.attempts]
        self.assertEqual(codes, ["BTH 1200", "BTH 1400"])
        self.assertEqual(transcript.terms[-1].attempts[0].grade_display, "IP")


class StandingTests(RecordsTestBase):
    def grades(self, term, letters, start=0):
        codes = ["BTH 1200", "BTH 1300", "BTH 1400", "BTH 1500", "BTH 1600", "CCS 2100", "NTS 1100", "NTS 1200",
                 "NTS 1300", "OTS 2100", "OTS 2200", "OTS 2300", "OTS 2400", "OTS 2500", "OTS 2600", "OTS 2700",
                 "SSO 2500", "BTH 2200", "NTS 2300", "NTS 2400", "BTH 3100", "BTH 3200", "BTH 3500", "BTH 3600",
                 "NTS 3100", "NTS 3200", "OTS 3100"]
        for code, letter in zip(codes[start:], letters):
            self.take(code, term, letter)

    def standing(self, term):
        services.update_standing(term)
        return TermStanding.objects.get(student=self.student, term=term)

    def test_good_standing_at_1_8_under_48_credits(self):
        self.grades(self.fall, ["C", "C", "C", "C", "D"])   # (2+2+2+2+1)/5 = 1.80
        self.assertEqual(self.standing(self.fall).standing, TermStanding.Standing.GOOD)

    def test_probation_under_1_8(self):
        self.grades(self.fall, ["C", "D", "D"])   # 1.33
        row = self.standing(self.fall)
        self.assertEqual(row.standing, TermStanding.Standing.PROBATION)
        self.assertEqual(row.cumulative_gpa, Decimal("1.33"))
        self.assertIn("under 1.80", row.reason)

    def test_two_point_zero_needed_from_48_credits(self):
        self.grades(self.fall, ["C"] * 7 + ["D"] * 1)                 # 24 credits
        self.grades(self.winter, ["C"] * 7 + ["B"], start=8)          # 48 credits attempted, GPA 2.00
        self.assertEqual(self.standing(self.fall).standing, TermStanding.Standing.GOOD)
        winter = self.standing(self.winter)
        self.assertEqual(winter.credits_attempted, 48)
        self.assertEqual(winter.standing, TermStanding.Standing.GOOD)
        self.assertEqual(winter.cumulative_gpa, Decimal("2.00"))
        self.take("BTH 3100", self.spring, "D")                       # 1.94 with 51 attempted
        spring = self.standing(self.spring)
        self.assertEqual(spring.standing, TermStanding.Standing.PROBATION)

    def test_dean_review_when_probation_does_not_improve(self):
        self.grades(self.fall, ["C", "D", "D"])
        self.standing(self.fall)
        self.take("NTS 1100", self.winter, "D")
        row = self.standing(self.winter)
        self.assertEqual(row.standing, TermStanding.Standing.DEAN_REVIEW)
        self.assertIn("probation last term", row.reason)

    def test_improving_on_probation_stays_probation(self):
        self.grades(self.fall, ["C", "D", "D"])     # 1.33
        self.standing(self.fall)
        self.take("NTS 1100", self.winter, "B")     # 1.75
        self.assertEqual(self.standing(self.winter).standing, TermStanding.Standing.PROBATION)

    def test_dean_review_after_72_credits(self):
        RecordsSettings.objects.update_or_create(pk=1, defaults={"dismissal_review_credits": 9})
        self.grades(self.fall, ["C", "C", "D"])     # 1.67, 9 attempted
        self.assertEqual(self.standing(self.fall).standing, TermStanding.Standing.DEAN_REVIEW)

    def test_dean_decision_dismisses_and_reinstates(self):
        self.grades(self.fall, ["F", "F"])
        row = self.standing(self.fall)
        dean = make_user("dean", roles.DEAN)
        services.record_dean_decision(row, TermStanding.Decision.DISMISSED, "Met with student", dean)
        self.student.refresh_from_db()
        self.assertEqual(self.student.status, Student.Status.DISMISSED)
        services.record_dean_decision(row, TermStanding.Decision.REINSTATED, "Appeal granted", dean)
        self.student.refresh_from_db()
        self.assertEqual(self.student.status, Student.Status.ACTIVE)
        # Re-running keeps the decision.
        services.update_standing(self.fall)
        row.refresh_from_db()
        self.assertEqual(row.dean_decision, TermStanding.Decision.REINSTATED)

    def test_command_runs_for_ended_terms(self):
        self.grades(self.fall, ["F"])
        out = StringIO()
        call_command("update_standing", "--days", "100000", stdout=out)
        self.assertIn("Fall 2025: 0 good, 1 probation", out.getvalue())


SOM_COURSES = ["BTH 1200", "BTH 1300", "BTH 1400", "BTH 1500", "BTH 1600", "CCS 2100", "NTS 1100", "NTS 1200",
               "SOM 1100", "SOM 1200"]


class DegreeAuditTests(RecordsTestBase):
    def enrollment(self, code, student=None):
        return (student or self.student).enrollments.get(program__code=code)

    def test_certificate_complete_with_rlst_courses(self):
        student = self.make_student("boaz", "Boaz", "Bethlehem", "SOM-CERT")
        for code in SOM_COURSES:
            self.take(code, self.fall, "B", student=student)
        audit = services.degree_audit(self.enrollment("SOM-CERT", student))
        self.assertTrue(audit.curriculum_done)
        self.assertEqual(audit.program_credits, 30)
        checks = services.graduation_checks(self.enrollment("SOM-CERT", student), audit)
        self.assertTrue(services.is_eligible(checks), [c for c in checks if not c.ok])

    def test_transfer_cap_and_residency(self):
        student = self.make_student("boaz", "Boaz", "Bethlehem", "SOM-CERT")
        for code in SOM_COURSES[:8]:
            self.transfer(3, code, student=student)
        for code in SOM_COURSES[8:]:
            self.take(code, self.fall, "A", student=student)
        enrollment = self.enrollment("SOM-CERT", student)
        audit = services.degree_audit(enrollment)
        self.assertEqual(audit.transfer_applied, 21)          # 30 - 9 RLST minimum
        self.assertEqual(audit.rlst_applied, 6)
        self.assertFalse(audit.curriculum_done)
        missing = [line.label for line in audit.lines if line.status == "missing"]
        self.assertEqual(len(missing), 1)
        checks = services.graduation_checks(enrollment, audit)
        self.assertFalse(services.is_eligible(checks))

    def test_chaplaincy_takes_no_transfer(self):
        student = self.make_student("naomi", "Naomi", "Judah", "CHAP-CERT")
        self.transfer(3, "RE 509", student=student)
        audit = services.degree_audit(self.enrollment("CHAP-CERT", student))
        self.assertEqual(audit.transfer_applied, 0)
        self.assertEqual(audit.lines[0].status, "missing")

    def test_elective_pools_skip_required_courses(self):
        student = self.make_student("orpah", "Orpah", "Moab", "RE-AA")
        self.take("NTS 2300", self.fall, "A", student=student)   # not required in RE-AA: NT elective
        self.take("OTS 2100", self.fall, "B", student=student)   # OT elective
        self.take("BTH 1200", self.fall, "B", student=student)   # required, never an elective
        self.take("COM 1200", self.fall, "C", student=student)   # general elective
        self.transfer(6, student=student, description="Intro to Psychology")  # undergraduate elective credit
        self.take("BTH 3100", self.spring, student=student)      # in progress
        audit = services.degree_audit(self.enrollment("RE-AA", student))
        pools = {line.kind: line for line in audit.lines if line.kind != "course"}
        self.assertEqual([a.item.course.code for a in pools["nt_elective"].applied], ["NTS 2300"])
        self.assertEqual([a.item.course.code for a in pools["ot_elective"].applied], ["OTS 2100"])
        general = pools["elective"]
        self.assertEqual(general.completed_credits, 9)            # COM 1200 + 6 transfer
        self.assertEqual(general.planned_credits, 12)             # + BTH 3100 in progress
        self.assertNotIn("BTH 1200", [a.item.course.code for a in general.applied if a.item.course])
        bth1200 = next(line for line in audit.lines if line.course and line.course.code == "BTH 1200")
        self.assertEqual(bth1200.status, "done")

    def test_failed_and_d_grades_do_not_meet_requirements(self):
        self.take("BTH 1200", self.fall, "D")
        self.take("BTH 1300", self.fall, "I")
        audit = services.degree_audit(self.enrollment("BTH-AA"))
        lines = {line.course.code: line for line in audit.lines if line.course}
        self.assertEqual(lines["BTH 1200"].status, "missing")
        self.assertEqual(lines["BTH 1300"].status, "in_progress")


class GraduationTests(RecordsTestBase):
    def setUp(self):
        super().setUp()
        self.mbt_student = self.make_student("lydia", "Lydia", "Thyatira", "MBT")
        self.mbt = self.mbt_student.enrollments.get()
        s = self.mbt_student
        self.transfer(144, student=s, description="Bachelor's degree", institution="Bible College")
        self.take("BTH 5600", self.fall, "A", credits=6, student=s)
        self.take("NTS 5600", self.fall, "A", credits=9, student=s)
        self.take("OTS 5600", self.winter, "A", credits=6, student=s)
        self.take("COM 5100", self.winter, "B", student=s)
        self.take("RE 509", self.spring, "A", student=s)
        self.take("RE 511", self.spring, "A", student=s)
        self.take("RE 513", self.spring, "A", student=s)
        self.dean = make_user("dean", roles.DEAN)

    def test_master_needs_thesis_approval(self):
        audit = services.degree_audit(self.mbt)
        self.assertTrue(audit.curriculum_done, [(line.label, line.status) for line in audit.lines])
        self.assertEqual(audit.cumulative_earned, 180)
        checks = services.graduation_checks(self.mbt, audit)
        failing = [c.label for c in checks if not c.ok]
        self.assertEqual(failing, ["Final thesis approved"])
        with self.assertRaises(services.RecordsError):
            services.confer(self.mbt, self.dean)

    def test_confer_with_honors(self):
        self.mbt.final_project_approved_on = date(2027, 1, 20)
        self.mbt.save()
        self.assertEqual(services.cumulative(self.mbt_student).gpa, Decimal("3.83"))   # (6*4+9*4+6*4+6*3+9*4)/36
        enrollment = services.confer(self.mbt, self.dean, on_date=date(2027, 4, 10))
        self.assertEqual(enrollment.status, ProgramEnrollment.Status.COMPLETED)
        self.assertEqual(enrollment.honors, "Magna Cum Laude")
        self.assertEqual(enrollment.conferred_by, self.dean)
        self.mbt_student.refresh_from_db()
        self.assertEqual(self.mbt_student.status, Student.Status.GRADUATED)

    def test_financial_hold_blocks_conferral(self):
        self.mbt.final_project_approved_on = date(2027, 1, 20)
        self.mbt.save()
        Hold.objects.create(student=self.mbt_student, kind=Hold.Kind.FINANCIAL, reason="Unpaid")
        checks = services.graduation_checks(self.mbt)
        self.assertEqual([c.label for c in checks if not c.ok], ["No financial hold (diplomas are held)"])

    def test_gpa_minimum(self):
        self.mbt.final_project_approved_on = date(2027, 1, 20)
        self.mbt.save()
        RecordsSettings.objects.update_or_create(pk=1, defaults={"graduation_min_gpa": Decimal("3.90")})
        checks = services.graduation_checks(self.mbt)
        self.assertIn("Cumulative GPA of 3.90 or higher", [c.label for c in checks if not c.ok])

    def test_honors_rules(self):
        cert = Program.objects.get(code="SOM-CERT")
        ba = Program.objects.get(code="BTH-BA")
        self.assertEqual(services.honors_for(Decimal("3.90"), ba), "Summa Cum Laude")
        self.assertEqual(services.honors_for(Decimal("3.50"), ba), "Cum Laude")
        self.assertEqual(services.honors_for(Decimal("3.49"), ba), "")
        self.assertEqual(services.honors_for(Decimal("4.00"), cert), "")

    def test_staying_enrolled_in_another_program_keeps_student_active(self):
        ProgramEnrollment.objects.create(student=self.mbt_student, program=Program.objects.get(code="DMIN"))
        self.mbt.final_project_approved_on = date(2027, 1, 20)
        self.mbt.save()
        services.confer(self.mbt, self.dean)
        self.mbt_student.refresh_from_db()
        self.assertEqual(self.mbt_student.status, Student.Status.ACTIVE)


class TranscriptRequestTests(RecordsTestBase):
    def setUp(self):
        super().setUp()
        self.take("BTH 1200", self.fall, "A")
        self.transfer(3, "BTH 1300")
        self.registrar = make_user("registrar", roles.ADMINISTRATOR)

    def request(self, **kwargs):
        values = {"kind": TranscriptRequest.Kind.OFFICIAL, "copies": 2, "delivery": TranscriptRequest.Delivery.MAIL,
                  "signature": "ruth  moab", "recipient_name": "Seminary Admissions", "recipient_address": "9 College Rd",
                  "user": self.student.user}
        values.update(kwargs)
        return services.request_transcript(self.student, **values)

    def test_request_charges_fifteen_dollars_a_copy(self):
        r = self.request()
        self.assertEqual(r.fee_entry.amount, Decimal("30.00"))
        self.assertEqual(billing.balance(self.student), Decimal("30.00"))

    def test_signature_must_match_and_official_needs_recipient(self):
        with self.assertRaisesMessage(services.RecordsError, "full name"):
            self.request(signature="Someone Else")
        with self.assertRaisesMessage(services.RecordsError, "Name the school"):
            self.request(recipient_name="")

    def test_unofficial_defaults_to_student(self):
        r = self.request(kind=TranscriptRequest.Kind.UNOFFICIAL, recipient_name="", recipient_address="", copies=1,
                         delivery=TranscriptRequest.Delivery.EMAIL)
        self.assertEqual(r.recipient_email, "ruth@example.com")
        self.assertEqual(r.recipient_name, "Ruth Moab")

    def test_unpaid_balance_blocks_release_until_paid(self):
        r = self.request()
        self.assertIn("not paid in full", services.release_problems(r)[0])
        with self.assertRaises(services.RecordsError):
            services.issue_transcript(r, self.registrar)
        self.pay_everything()
        self.assertEqual(services.release_problems(r), [])
        issued = services.issue_transcript(r, self.registrar)
        self.assertEqual(issued.status, TranscriptRequest.Status.ISSUED)
        self.assertEqual(len(issued.verification_code), 10)
        with issued.pdf.open("rb") as f:
            self.assertTrue(f.read(5).startswith(b"%PDF"))
        with self.assertRaises(services.RecordsError):
            services.issue_transcript(issued, self.registrar)

    def test_financial_hold_blocks_release(self):
        r = self.request()
        self.pay_everything()
        Hold.objects.create(student=self.student, kind=Hold.Kind.FINANCIAL, reason="Library fine")
        self.assertIn("financial hold", services.release_problems(r)[0])

    def test_balance_rule_can_be_relaxed_to_amount_due(self):
        RecordsSettings.objects.update_or_create(pk=1, defaults={"transcripts_need_zero_balance": False})
        r = self.request()
        later = Term.objects.create(season="fall", year=2099, first_class_date=date(2099, 9, 7))
        AccountEntry.objects.create(student=self.student, term=later, kind=AccountEntry.Kind.TUITION,
                                    description="Tuition not due yet", amount=Decimal("135"))
        self.assertIn("due on the account", services.release_problems(r)[0])   # the fee itself is unpaid
        AccountEntry.objects.create(student=self.student, kind=AccountEntry.Kind.PAYMENT, description="Fee paid",
                                    amount=Decimal("30"), method=AccountEntry.Method.CASH)
        self.assertEqual(services.release_problems(r), [])
        self.assertEqual(billing.balance(self.student), Decimal("135.00"))

    def test_cancel_reverses_the_fee(self):
        r = self.request()
        services.cancel_request(r, self.student.user)
        self.assertEqual(billing.balance(self.student), Decimal("0.00"))
        r.refresh_from_db()
        self.assertEqual(r.status, TranscriptRequest.Status.CANCELLED)

    def test_pdf_modes_render(self):
        services.update_standing(self.fall)
        transcript = services.build_transcript(self.student)
        for mode in (pdf.PREVIEW, pdf.UNOFFICIAL):
            self.assertTrue(pdf.render(transcript, mode=mode).startswith(b"%PDF"))


class RecordViewTests(RecordsTestBase):
    def setUp(self):
        super().setUp()
        self.advisor = make_user("advisor", roles.ADVISOR)
        self.student.advisor = self.advisor
        self.student.save()
        self.other = self.make_student("boaz", "Boaz", "Bethlehem", "BTH-AA")
        self.take("BTH 1200", self.fall, "A")
        self.registrar = make_user("registrar", roles.ADMINISTRATOR)
        self.dean = make_user("dean", roles.DEAN)

    def test_student_sees_own_record(self):
        self.client.force_login(self.student.user)
        response = self.client.get(reverse("records:mine"))
        self.assertContains(response, "Degree audit: Associate of Bible Theology")
        self.assertContains(response, "BTH 1200")
        self.assertContains(response, "4.00")

    def test_financial_hold_hides_grades_from_student_only(self):
        Hold.objects.create(student=self.student, kind=Hold.Kind.FINANCIAL, reason="Unpaid")
        self.client.force_login(self.student.user)
        response = self.client.get(reverse("records:mine"))
        self.assertContains(response, "once the hold is cleared")
        self.assertNotContains(response, "Degree audit")
        self.client.force_login(self.registrar)
        self.assertContains(self.client.get(reverse("records:student", args=[self.student.pk])), "Degree audit")

    def test_access_rules(self):
        self.client.force_login(self.other.user)
        self.assertEqual(self.client.get(reverse("records:student", args=[self.student.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("records:preview_pdf", args=[self.student.pk])).status_code, 403)
        self.client.force_login(self.advisor)
        self.assertEqual(self.client.get(reverse("records:student", args=[self.student.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("records:student", args=[self.other.pk])).status_code, 403)
        search = self.client.get(reverse("records:students"))
        self.assertContains(search, "Ruth")
        self.assertNotContains(search, "Boaz")
        self.client.force_login(self.registrar)
        response = self.client.get(reverse("records:preview_pdf", args=[self.other.pk]))
        self.assertEqual(response["Content-Type"], "application/pdf")

    def test_request_issue_and_download_flow(self):
        self.client.force_login(self.student.user)
        response = self.client.post(reverse("records:request"), {
            "kind": "unofficial", "copies": 1, "delivery": "email", "recipient_name": "", "recipient_address": "",
            "recipient_email": "", "signature": "Ruth Moab", "agree": "on",
        })
        self.assertRedirects(response, reverse("records:mine"))
        r = TranscriptRequest.objects.get()
        self.client.force_login(self.registrar)
        queue = self.client.get(reverse("records:requests"))
        self.assertContains(queue, "not paid in full")
        self.pay_everything()
        self.client.post(reverse("records:issue", args=[r.pk]))
        r.refresh_from_db()
        self.assertEqual(r.status, TranscriptRequest.Status.ISSUED)
        self.client.force_login(self.student.user)
        download = self.client.get(reverse("records:issued_pdf", args=[r.pk]))
        self.assertEqual(download.status_code, 200)
        self.client.force_login(self.other.user)
        self.assertEqual(self.client.get(reverse("records:issued_pdf", args=[r.pk])).status_code, 403)

    def test_student_cannot_issue(self):
        r = services.request_transcript(self.student, kind="official", copies=1, delivery="email", signature="Ruth Moab",
                                        recipient_name="Seminary", recipient_email="adm@example.org", user=self.student.user)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.post(reverse("records:issue", args=[r.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("records:requests")).status_code, 403)

    def test_dean_pages(self):
        self.take("BTH 1300", self.fall, "F")
        self.take("BTH 1400", self.fall, "F")
        self.client.force_login(self.dean)
        response = self.client.post(reverse("records:standing") + f"?term={self.fall.pk}")
        self.assertEqual(response.status_code, 302)
        page = self.client.get(reverse("records:standing") + f"?term={self.fall.pk}")
        self.assertContains(page, "Academic probation")
        row = TermStanding.objects.get(student=self.student)
        self.client.post(reverse("records:decision", args=[row.pk]), {"decision": "continue", "note": "Met"})
        row.refresh_from_db()
        self.assertEqual(row.dean_decision, "continue")
        self.assertEqual(self.client.get(reverse("records:graduation") + "?show=all").status_code, 200)

    def test_confer_from_graduation_page(self):
        student = self.make_student("naomi", "Naomi", "Judah", "SOM-CERT")
        for code in SOM_COURSES:
            self.take(code, self.winter, "A", student=student)
        self.client.force_login(self.registrar)
        page = self.client.get(reverse("records:graduation"))
        self.assertContains(page, "Naomi")
        enrollment = student.enrollments.get()
        self.client.post(reverse("records:confer", args=[enrollment.pk]))
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.status, ProgramEnrollment.Status.COMPLETED)
        self.assertEqual(enrollment.honors, "")   # no honors for certificates by default

    def test_advisor_cannot_confer_or_review(self):
        self.client.force_login(self.advisor)
        self.assertEqual(self.client.get(reverse("records:graduation")).status_code, 403)
        self.assertEqual(self.client.get(reverse("records:standing")).status_code, 403)


class TransferCreditModelTests(RecordsTestBase):
    def test_life_experience_must_be_s(self):
        from django.core.exceptions import ValidationError
        credit = TransferCredit(student=self.student, source=TransferCredit.Source.LIFE_EXPERIENCE,
                                institution="Life experience", credits=3, grade="B", accepted_on=date(2025, 1, 1))
        with self.assertRaises(ValidationError):
            credit.full_clean()

    def test_graduate_course_sets_graduate_level(self):
        credit = TransferCredit(student=self.student, institution="Seminary", credits=3, grade="A",
                                course=Course.objects.get(code="CLE 500"), accepted_on=date(2025, 1, 1))
        credit.full_clean()
        self.assertEqual(credit.level, TransferCredit.Level.GRADUATE)

    def test_life_experience_in_cle_400_fills_undergrad_elective(self):
        student = self.make_student("orpah", "Orpah", "Moab", "RE-AA")
        self.transfer(3, "CLE 400", grade="S", student=student, source=TransferCredit.Source.LIFE_EXPERIENCE,
                      institution="Life experience")
        audit = services.degree_audit(student.enrollments.get())
        general = next(line for line in audit.lines if line.kind == "elective")
        self.assertEqual(general.completed_credits, 3)
        self.assertEqual(general.applied[0].item.source, "Life experience")
