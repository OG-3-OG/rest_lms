import hashlib
import hmac
import json
import time
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import roles
from accounts.models import User
from academics.models import Course, Program, Term
from registration import services as registration_services
from registration.models import Hold, Registration, Section
from students.models import ProgramEnrollment, Student, TransferCredit

from . import services
from .models import AccountEntry, BillingSettings, OnlinePayment, Payout

WEBHOOK_SECRET = "whsec_test_secret"


def make_user(username, role=None):
    user = User.objects.create_user(username, password="a-long-test-password", first_name=username.title())
    if role:
        user.groups.add(Group.objects.get(name=role))
    return user


class BillingTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_catalog", stdout=StringIO())

    def setUp(self):
        self.advisor = make_user("advisor", roles.ADVISOR)
        self.term = Term.objects.create(season="spring", year=2027, first_class_date=date(2027, 3, 29),
                                        registration_night=date(2027, 3, 25))
        self.student = self.make_student("ruth")

    def make_student(self, username, program="BTH-AA"):
        student = Student.objects.create(user=make_user(username, roles.STUDENT), status="active")
        student.advisor = getattr(self, "advisor", None)
        student.save()
        ProgramEnrollment.objects.create(student=student, program=Program.objects.get(code=program),
                                         start_term=getattr(self, "term", None), started_on=date(2027, 3, 1))
        return student

    def register(self, code, term=None, student=None, on_date=date(2027, 3, 20)):
        section, _ = Section.objects.get_or_create(course=Course.objects.get(code=code), term=term or self.term)
        registration, _ = registration_services.register(student or self.student, section, on_date=on_date)
        registration_services.approve(registration, self.advisor)
        registration.refresh_from_db()
        return registration


class TuitionTests(BillingTestBase):
    def test_band_set_by_credits_earned_including_transfer(self):
        TransferCredit.objects.create(student=self.student, institution="Other", credits=69, grade="B", accepted_on=date(2026, 1, 1))
        winter = Term.objects.create(season="winter", year=2026, first_class_date=date(2026, 12, 7))
        passed = self.register("BTH 1200", term=winter, on_date=date(2026, 12, 1))
        self.assertEqual(passed.account_entries.get().amount, Decimal("135.00"))  # 69 earned: $45
        passed.grade = "B"
        passed.save()
        AccountEntry.objects.create(student=self.student, kind="payment", description="Paid", amount=Decimal("135"), method="cash")
        later = self.register("BTH 1300")  # 72 earned: still $45
        self.assertEqual(later.account_entries.get().amount, Decimal("135.00"))

        TransferCredit.objects.create(student=self.student, institution="Other", credits=1, grade="S", accepted_on=date(2026, 1, 1))
        self.assertEqual(services.credits_earned_before(self.student, self.term), 73)
        self.assertEqual(self.register("BTH 1400").account_entries.get().amount, Decimal("150.00"))  # $50 band

    def test_grade_d_and_audits_earn_no_credit(self):
        winter = Term.objects.create(season="winter", year=2026, first_class_date=date(2026, 12, 7))
        r = self.register("BTH 1200", term=winter, on_date=date(2026, 12, 1))
        r.grade = "D"
        r.save()
        self.assertEqual(services.credits_earned_before(self.student, self.term), 0)

    def test_rates_are_editable(self):
        from .models import TuitionBand
        TuitionBand.objects.filter(min_credits_earned=0).update(rate_per_credit=Decimal("47.00"))
        self.assertEqual(self.register("BTH 1200").account_entries.get().amount, Decimal("141.00"))


class ChaplaincyTests(BillingTestBase):
    def test_flat_tuition_billed_at_enrollment_and_courses_covered(self):
        chaplain = self.make_student("joseph", program="CHAP-CERT")
        self.assertEqual(services.balance(chaplain), Decimal("3000.00"))
        self.register("RE 509", student=chaplain)
        self.assertEqual(services.balance(chaplain), Decimal("3000.00"))

    def test_degree_student_pays_per_credit_for_chaplaincy_course(self):
        self.register("RE 509")
        self.assertEqual(services.balance(self.student), Decimal("135.00"))

    def test_withdrawal_refund_uses_tiers(self):
        chaplain = self.make_student("joseph", program="CHAP-CERT")
        enrollment = chaplain.enrollments.get()
        enrollment.account_entries.update(posted_on=timezone.localdate() - timedelta(days=10))
        enrollment.status = ProgramEnrollment.Status.WITHDRAWN
        enrollment.save()
        self.assertEqual(services.balance(chaplain), Decimal("1500.00"))
        enrollment.save()  # saving again doesn't refund twice
        self.assertEqual(services.balance(chaplain), Decimal("1500.00"))


class BalanceAndPlanTests(BillingTestBase):
    def test_term_charges_due_at_first_class(self):
        self.register("BTH 1200")
        self.assertEqual(services.amount_due_by(self.student, date(2027, 3, 28)), 0)
        self.assertEqual(services.amount_due_by(self.student, date(2027, 3, 29)), Decimal("135.00"))
        self.assertEqual(services.past_due(self.student, date(2027, 3, 29)), 0)
        self.assertEqual(services.past_due(self.student, date(2027, 3, 30)), Decimal("135.00"))

    def test_payment_plan_splits_into_three(self):
        self.register("BTH 1200")
        self.register("BTH 1300")
        with mock.patch("django.utils.timezone.localdate", return_value=date(2027, 3, 20)):
            plan = services.create_payment_plan(self.student, self.term)
        self.assertEqual(plan.due_dates(), [date(2027, 3, 29), date(2027, 4, 26), date(2027, 5, 24)])
        self.assertEqual(services.past_due(self.student, date(2027, 4, 1)), Decimal("90.00"))
        AccountEntry.objects.create(student=self.student, kind="payment", description="Cash", amount=Decimal("90"), method="cash")
        self.assertEqual(services.past_due(self.student, date(2027, 4, 20)), 0)
        self.assertEqual(services.past_due(self.student, date(2027, 4, 27)), Decimal("90.00"))
        self.assertTrue(services.has_financial_hold(self.student, date(2027, 4, 27)))

    def test_ledger_signs_and_statement(self):
        self.register("BTH 1200")
        AccountEntry.objects.create(student=self.student, kind="payment", description="Check", amount=Decimal("100"), method="check")
        lines = services.statement(self.student)
        self.assertEqual([line.running_balance for line in lines], [Decimal("135.00"), Decimal("35.00")])

    def test_staff_financial_hold(self):
        self.assertFalse(services.has_financial_hold(self.student))
        Hold.objects.create(student=self.student, kind=Hold.Kind.FINANCIAL, reason="Returned check")
        self.assertTrue(services.has_financial_hold(self.student))


class PayoutTests(BillingTestBase):
    def setUp(self):
        super().setUp()
        AccountEntry.objects.create(student=self.student, kind="payment", description="Overpaid", amount=Decimal("50"), method="cash")

    def test_check_payout(self):
        payout = Payout(student=self.student, amount=Decimal("50"), method=Payout.Method.CHECK, reference="1001")
        services.issue_payout(payout)
        self.assertEqual(services.balance(self.student), 0)

    def test_cannot_pay_out_more_than_credit(self):
        with self.assertRaises(services.PayoutError):
            services.issue_payout(Payout(student=self.student, amount=Decimal("60"), method=Payout.Method.CASH))

    @override_settings(STRIPE_SECRET_KEY="sk_test_x")
    def test_stripe_refund(self):
        online = OnlinePayment.objects.create(student=self.student, amount=Decimal("40"), status="paid", stripe_payment_intent="pi_1")
        with mock.patch("billing.stripe_gateway.refund", return_value="re_1") as refund:
            services.issue_payout(Payout(student=self.student, amount=Decimal("40"), method=Payout.Method.STRIPE, online_payment=online))
        refund.assert_called_once_with("pi_1", Decimal("40"))
        online.refresh_from_db()
        self.assertEqual(online.refundable_amount, 0)


def signed(payload, secret=WEBHOOK_SECRET):
    timestamp = int(time.time())
    signature = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={signature}"


@override_settings(STRIPE_SECRET_KEY="sk_test_x", STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET)
class StripeTests(BillingTestBase):
    def setUp(self):
        super().setUp()
        self.register("BTH 1200")

    def test_pay_redirects_to_stripe_checkout(self):
        self.client.force_login(self.student.user)
        with mock.patch("billing.stripe_gateway.create_checkout_session", return_value=("cs_1", "https://checkout.stripe.com/c/cs_1")):
            response = self.client.post(reverse("billing:pay"), {"amount": "100.00"})
        self.assertRedirects(response, "https://checkout.stripe.com/c/cs_1", fetch_redirect_response=False)
        payment = OnlinePayment.objects.get()
        self.assertEqual((payment.amount, payment.stripe_session_id, payment.status), (Decimal("100.00"), "cs_1", "started"))

    def test_cannot_pay_more_than_balance(self):
        self.client.force_login(self.student.user)
        self.client.post(reverse("billing:pay"), {"amount": "500"})
        self.assertFalse(OnlinePayment.objects.exists())

    def webhook(self, payment, signature=None):
        payload = json.dumps({"type": "checkout.session.completed", "data": {"object": {
            "id": "cs_1", "payment_status": "paid", "payment_intent": "pi_1",
            "metadata": {"online_payment_id": str(payment.pk)},
        }}})
        return self.client.post(reverse("billing:stripe_webhook"), payload, content_type="application/json",
                                HTTP_STRIPE_SIGNATURE=signature or signed(payload))

    def test_webhook_records_payment_once(self):
        payment = OnlinePayment.objects.create(student=self.student, amount=Decimal("135.00"), stripe_session_id="cs_1")
        self.assertEqual(self.webhook(payment).status_code, 200)
        self.assertEqual(self.webhook(payment).status_code, 200)
        self.assertEqual(services.balance(self.student), 0)
        self.assertEqual(AccountEntry.objects.filter(kind="payment").count(), 1)

    def test_webhook_rejects_bad_signature(self):
        payment = OnlinePayment.objects.create(student=self.student, amount=Decimal("135.00"), stripe_session_id="cs_1")
        self.assertEqual(self.webhook(payment, signature="t=1,v1=forged").status_code, 400)
        self.assertEqual(services.balance(self.student), Decimal("135.00"))

    def test_return_page_records_payment_if_webhook_is_late(self):
        payment = OnlinePayment.objects.create(student=self.student, amount=Decimal("35.00"), stripe_session_id="cs_9")
        session = mock.Mock(payment_status="paid", payment_intent="pi_9")
        self.client.force_login(self.student.user)
        with mock.patch("billing.stripe_gateway.retrieve_session", return_value=session):
            response = self.client.get(reverse("billing:pay_done") + "?session_id=cs_9", follow=True)
        self.assertContains(response, "has been received")
        self.assertEqual(services.balance(self.student), Decimal("100.00"))


class StatementPageTests(BillingTestBase):
    def test_student_sees_own_statement(self):
        self.register("BTH 1200")
        self.client.force_login(self.student.user)
        response = self.client.get(reverse("billing:account"))
        self.assertContains(response, "BTH 1200-A: 3 cr x $45.00")
        self.assertContains(response, "To pay, contact the Business Office")  # Stripe not set up

    def test_staff_statement_needs_billing_access(self):
        url = reverse("billing:student_account", args=[self.student.student_number])
        self.client.force_login(self.advisor)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(make_user("bursar", roles.BUSINESS_OFFICE))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_student_starts_payment_plan(self):
        today = timezone.localdate()
        term = Term.objects.create(season="summer", year=today.year + 1, first_class_date=today + timedelta(days=5))
        self.register("BTH 1200", term=term, on_date=today)
        self.client.force_login(self.student.user)
        self.assertContains(self.client.get(reverse("billing:account")), "monthly payments")
        self.client.post(reverse("billing:plan", args=[term.pk]))
        self.assertTrue(self.student.payment_plans.filter(term=term).exists())


class SettingsTests(TestCase):
    def test_defaults_match_catalog(self):
        settings = BillingSettings.load()
        self.assertEqual((settings.audit_tuition_percent, settings.payment_plan_installments), (50, 3))
        self.assertEqual(services.refund_percent(7), 100)
        self.assertEqual(services.refund_percent(8), 50)
        self.assertEqual(services.refund_percent(30), 50)
        self.assertEqual(services.refund_percent(31), 0)
