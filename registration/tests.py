from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts import roles
from accounts.models import User
from academics.models import Course, Program, Term
from billing import services as billing
from billing.models import AccountEntry
from students.models import ProgramEnrollment, Student, TransferCredit

from . import services
from .models import Hold, Override, Registration, RegistrationSettings, Section

FIRST_CLASS = date(2027, 3, 29)        # Spring 2027, day 1
REG_NIGHT = date(2027, 3, 25)


def make_user(username, role=None, **extra):
    user = User.objects.create_user(username, password="a-long-test-password", **extra)
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


class RegistrationTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    def setUp(self):
        self.advisor = make_user("advisor", roles.ADVISOR)
        self.dean = make_user("dean", roles.DEAN)
        self.term = Term.objects.create(season="spring", year=2027, first_class_date=FIRST_CLASS, registration_night=REG_NIGHT)
        self.student = self.make_student("ruth")

    def make_student(self, username, program="BTH-AA", advisor=None):
        user = make_user(username, roles.STUDENT, first_name=username.title())
        student = Student.objects.create(user=user, status="active", advisor=advisor or self.advisor)
        ProgramEnrollment.objects.create(student=student, program=Program.objects.get(code=program))
        return student

    def section(self, code, term=None, **kwargs):
        course = Course.objects.get(code=code)
        section, _ = Section.objects.get_or_create(course=course, term=term or self.term, section_code="A", defaults=kwargs)
        return section

    def register(self, code, on_date=REG_NIGHT, student=None, approve=True, **kwargs):
        registration, _ = services.register(student or self.student, self.section(code), on_date=on_date, **kwargs)
        if approve:
            services.approve(registration, self.advisor)
            registration.refresh_from_db()
        return registration

    def entries(self, kind, student=None):
        return AccountEntry.objects.filter(student=student or self.student, kind=kind)


class RegisterAndApproveTests(RegistrationTestBase):
    def test_waits_for_advisor_then_charges_tuition(self):
        registration = self.register("BTH 1200", approve=False)
        self.assertEqual(registration.status, Registration.Status.PENDING)
        self.assertFalse(AccountEntry.objects.exists())
        services.approve(registration, self.advisor)
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.REGISTERED)
        self.assertEqual(billing.balance(self.student), Decimal("135.00"))  # 3 cr x $45

    def test_no_advisor_step_when_turned_off(self):
        settings = RegistrationSettings.load()
        settings.require_advisor_approval = False
        settings.save()
        registration = self.register("BTH 1200", approve=False)
        self.assertEqual(registration.status, Registration.Status.REGISTERED)

    def test_advisor_can_only_approve_own_advisees(self):
        other_advisor = make_user("other", roles.ADVISOR)
        registration = self.register("BTH 1200", approve=False)
        with self.assertRaises(services.RegistrationError):
            services.approve(registration, other_advisor)
        services.approve(registration, self.dean)  # the Dean can approve anyone
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.REGISTERED)

    def test_denied_registration_is_not_charged(self):
        registration = self.register("BTH 1200", approve=False)
        services.deny(registration, self.advisor, note="Take BTH 1100 first")
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.DENIED)
        self.assertEqual(billing.balance(self.student), 0)

    def test_advisor_sets_variable_credits(self):
        registration = self.register("BTH 5600", approve=False)  # Specialized Study 3-9
        services.approve(registration, self.advisor, credits=6)
        registration.refresh_from_db()
        self.assertEqual(registration.credits, 6)
        self.assertEqual(billing.balance(self.student), Decimal("270.00"))
        with self.assertRaises(services.RegistrationError):
            services.approve(self.register("NTS 5600", approve=False), self.advisor, credits=12)

    def test_late_fee_once_per_term(self):
        self.register("BTH 1200", on_date=REG_NIGHT + timedelta(days=2))
        self.register("BTH 1600", on_date=REG_NIGHT + timedelta(days=3))
        self.assertEqual(self.entries(AccountEntry.Kind.FEE).count(), 1)
        self.assertEqual(self.entries(AccountEntry.Kind.FEE).get().amount, Decimal("25.00"))

    def test_no_late_fee_on_registration_night(self):
        self.register("BTH 1200", on_date=REG_NIGHT)
        self.assertFalse(self.entries(AccountEntry.Kind.FEE).exists())

    def test_registration_closes_after_day_7_unless_dean_overrides(self):
        too_late = FIRST_CLASS + timedelta(days=7)
        with self.assertRaisesMessage(services.RegistrationError, "closed"):
            self.register("BTH 1200", on_date=too_late)
        Override.objects.create(student=self.student, kind=Override.Kind.LATE_REGISTRATION, term=self.term, reason="Illness")
        self.assertEqual(self.register("BTH 1200", on_date=too_late).status, Registration.Status.REGISTERED)

    def test_must_be_in_a_program(self):
        user = make_user("nobody", roles.STUDENT)
        student = Student.objects.create(user=user)
        with self.assertRaisesMessage(services.RegistrationError, "not enrolled"):
            services.register(student, self.section("BTH 1200"), on_date=REG_NIGHT)

    def test_full_section(self):
        self.section("BTH 1200", capacity=1)
        self.register("BTH 1200")
        other = self.make_student("naomi")
        with self.assertRaisesMessage(services.RegistrationError, "full"):
            self.register("BTH 1200", student=other)

    def test_no_double_registration(self):
        self.register("BTH 1200")
        with self.assertRaisesMessage(services.RegistrationError, "Already registered"):
            self.register("BTH 1200")


class PrerequisiteTests(RegistrationTestBase):
    def setUp(self):
        super().setUp()
        self.earlier = Term.objects.create(season="winter", year=2026, first_class_date=date(2026, 12, 7))

    def take(self, code, grade, term=None):
        section = self.section(code, term=term or self.earlier)
        return Registration.objects.create(
            student=self.student, section=section, credits=3, status=Registration.Status.REGISTERED, grade=grade,
        )

    def test_missing_prerequisite_blocks(self):
        with self.assertRaisesMessage(services.RegistrationError, "Prerequisite not met"):
            self.register("BTH 2200")

    def test_d_does_not_meet_prerequisite(self):
        self.take("BTH 1200", "D")
        with self.assertRaises(services.RegistrationError):
            self.register("BTH 2200")

    def test_c_meets_prerequisite(self):
        self.take("BTH 1200", "C")
        self.assertEqual(self.register("BTH 2200").status, Registration.Status.REGISTERED)

    def test_course_in_progress_in_earlier_term_counts(self):
        self.take("BTH 1200", "")
        self.register("BTH 2200")
        settings = RegistrationSettings.load()
        settings.allow_in_progress_prerequisites = False
        settings.save()
        self.take("NTS 1300", "")
        with self.assertRaises(services.RegistrationError):
            self.register("NTS 2300")

    def test_any_one_option_and_transfer_credit(self):
        TransferCredit.objects.create(
            student=self.student, institution="Other College", course=Course.objects.get(code="OTS 2100"),
            credits=3, grade="B", accepted_on=date(2026, 1, 1),
        )
        self.register("OTS 4100")

    def test_waived_for_religious_education(self):
        re_student = self.make_student("lydia", program="RE-AA")
        self.register("COM 3200", student=re_student)
        with self.assertRaises(services.RegistrationError):
            self.register("COM 3200")

    def test_dean_override(self):
        Override.objects.create(student=self.student, kind=Override.Kind.PREREQUISITE,
                                course=Course.objects.get(code="BTH 2200"), reason="Equivalent study")
        self.register("BTH 2200")

    def test_retakes(self):
        self.take("BTH 1200", "A")
        with self.assertRaisesMessage(services.RegistrationError, "already been passed"):
            self.register("BTH 1200")

        self.take("BTH 1600", "F")
        retake = self.register("BTH 1600")
        self.assertTrue(retake.is_retake)
        retake.grade = "D"
        retake.save()
        later = Term.objects.create(season="summer", year=2027, first_class_date=date(2027, 6, 21))
        with self.assertRaisesMessage(services.RegistrationError, "already been retaken"):
            services.register(self.student, self.section("BTH 1600", term=later), on_date=date(2027, 6, 17))


class LoadAndHoldTests(RegistrationTestBase):
    def test_load_limit(self):
        for code in ["BTH 1600", "BTH 1200", "BTH 1300", "BTH 1400", "BTH 1500"]:
            self.register(code)
        with self.assertRaisesMessage(services.RegistrationError, "maximum is 15"):
            self.register("NTS 1300")
        Override.objects.create(student=self.student, kind=Override.Kind.LOAD, term=self.term, reason="Final term")
        self.register("NTS 1300")

    def test_full_time_warning(self):
        for code in ["BTH 1600", "BTH 1200", "BTH 1300"]:
            self.register(code)
        _, warnings = services.register(self.student, self.section("BTH 1400"), on_date=REG_NIGHT)
        self.assertTrue(any("full-time" in w for w in warnings))

    def test_hold_blocks_registration(self):
        hold = Hold.objects.create(student=self.student, kind=Hold.Kind.ADMINISTRATIVE, reason="Missing transcript")
        with self.assertRaisesMessage(services.RegistrationError, "Missing transcript"):
            self.register("BTH 1200")
        hold.released_on = REG_NIGHT
        hold.save()
        self.register("BTH 1200")

    def test_past_due_balance_blocks_registration(self):
        billing.charge_fee(self.student, billing.TRANSCRIPT_FEE)
        AccountEntry.objects.filter(student=self.student).update(posted_on=date(2027, 1, 5))
        with self.assertRaisesMessage(services.RegistrationError, "past-due balance of $15.00"):
            self.register("BTH 1200")


class DropAndWithdrawTests(RegistrationTestBase):
    def test_cancel_pending_request(self):
        registration = self.register("BTH 1200", approve=False)
        services.request_drop(registration, self.student.user, on_date=REG_NIGHT)
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.CANCELLED)

    def test_week_one_drop_full_refund(self):
        registration = self.register("BTH 1200")
        services.request_drop(registration, self.student.user, on_date=FIRST_CLASS + timedelta(days=2))
        registration.refresh_from_db()
        self.assertTrue(registration.drop_pending)  # waits for the Dean
        services.decide_drop(registration, self.dean)
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.DROPPED)
        self.assertEqual(registration.grade, "")
        self.assertEqual(billing.balance(self.student), 0)

    def test_week_one_drop_without_dean_when_turned_off(self):
        settings = RegistrationSettings.load()
        settings.dean_approves_drops = False
        settings.save()
        registration = self.register("BTH 1200")
        services.request_drop(registration, self.student.user, on_date=FIRST_CLASS)
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.DROPPED)

    def test_only_dean_decides(self):
        registration = self.register("BTH 1200")
        services.request_drop(registration, self.student.user, on_date=FIRST_CLASS)
        with self.assertRaises(services.RegistrationError):
            services.decide_drop(registration, self.advisor)

    def test_withdraw_in_week_3_half_refund_with_wp(self):
        registration = self.register("BTH 1200", on_date=REG_NIGHT - timedelta(days=1))
        services.request_drop(registration, self.student.user, on_date=FIRST_CLASS + timedelta(days=15))  # 19 days after registering
        with self.assertRaisesMessage(services.RegistrationError, "WP or WF"):
            services.decide_drop(registration, self.dean)
        services.decide_drop(registration, self.dean, grade="WP")
        registration.refresh_from_db()
        self.assertEqual((registration.status, registration.grade), (Registration.Status.WITHDRAWN, "WP"))
        self.assertEqual(billing.balance(self.student), Decimal("67.50"))

    def test_after_week_6_is_f_with_no_refund(self):
        registration = self.register("BTH 1200", on_date=REG_NIGHT - timedelta(days=1))
        services.request_drop(registration, self.student.user, on_date=FIRST_CLASS + timedelta(days=45))
        services.decide_drop(registration, self.dean)
        registration.refresh_from_db()
        self.assertEqual(registration.grade, "F")
        self.assertEqual(billing.balance(self.student), Decimal("135.00"))

    def test_dean_can_turn_down(self):
        registration = self.register("BTH 1200")
        services.request_drop(registration, self.student.user, on_date=FIRST_CLASS)
        services.decide_drop(registration, self.dean, approve=False)
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.REGISTERED)
        self.assertFalse(registration.drop_pending)

    def test_school_cancels_section_full_refund_even_late(self):
        registration = self.register("BTH 1200", on_date=REG_NIGHT - timedelta(days=60))
        services.cancel_section(registration.section, self.dean, on_date=FIRST_CLASS + timedelta(days=20))
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.CANCELLED)
        self.assertEqual(billing.balance(self.student), 0)


class AuditTests(RegistrationTestBase):
    def test_audit_is_half_price(self):
        self.register("BTH 1200", is_audit=True)
        self.assertEqual(billing.balance(self.student), Decimal("67.50"))

    def test_switch_to_audit_in_week_one(self):
        registration = self.register("BTH 1200")
        services.switch_audit(registration, True, on_date=FIRST_CLASS + timedelta(days=3))
        self.assertEqual(billing.balance(self.student), Decimal("67.50"))
        with self.assertRaises(services.RegistrationError):
            services.switch_audit(registration, False, on_date=FIRST_CLASS + timedelta(days=8))

    def test_section_that_may_not_be_audited(self):
        self.section("BTH 1200", allow_audit=False)
        with self.assertRaises(services.RegistrationError):
            self.register("BTH 1200", is_audit=True)


class PageTests(RegistrationTestBase):
    """The pages, with a term that is open today."""

    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.open_term = Term.objects.create(season="fall", year=today.year if today.month < 12 else today.year + 1,
                                             first_class_date=today + timedelta(days=3), registration_night=today + timedelta(days=1))
        self.open_section = self.section("BTH 1200", term=self.open_term, zoom_url="https://zoom.us/j/123")

    def test_student_registers_and_advisor_approves(self):
        self.client.force_login(self.student.user)
        page = self.client.get(reverse("registration:home"))
        self.assertContains(page, "BTH 1200")
        self.assertNotContains(page, "zoom.us/j/123")  # link only after registering
        self.client.post(reverse("registration:home"), {"section": self.open_section.pk})
        registration = Registration.objects.get(student=self.student)
        self.assertEqual(registration.status, Registration.Status.PENDING)

        self.client.force_login(self.advisor)
        self.assertContains(self.client.get(reverse("registration:advising")), "Ruth")
        self.client.post(reverse("registration:advising"), {"registration": registration.pk, "action": "approve"})
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.REGISTERED)

        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(reverse("registration:home") + f"?term={self.open_term.pk}"), "zoom.us/j/123")

    def test_error_is_shown(self):
        self.client.force_login(self.student.user)
        response = self.client.post(reverse("registration:home"), {"section": self.section("BTH 2200", term=self.open_term).pk}, follow=True)
        self.assertContains(response, "Prerequisite not met")

    def test_dean_drop_page(self):
        registration, _ = services.register(self.student, self.open_section)
        services.approve(registration, self.advisor)
        self.client.force_login(self.student.user)
        self.client.post(reverse("registration:drop", args=[registration.pk]), {"reason": "Work schedule"})
        self.client.force_login(self.dean)
        self.assertContains(self.client.get(reverse("registration:drops")), "Work schedule")
        self.client.post(reverse("registration:drops"), {"registration": registration.pk, "action": "approve"})
        registration.refresh_from_db()
        self.assertEqual(registration.status, Registration.Status.DROPPED)

    def test_pages_need_the_right_role(self):
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(reverse("registration:advising")).status_code, 403)
        self.assertEqual(self.client.get(reverse("registration:drops")).status_code, 403)
        self.client.force_login(self.advisor)
        self.assertEqual(self.client.get(reverse("registration:home")).status_code, 403)

    def test_student_cannot_drop_someone_elses_course(self):
        other = self.make_student("naomi")
        registration, _ = services.register(other, self.open_section)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.post(reverse("registration:drop", args=[registration.pk])).status_code, 404)
