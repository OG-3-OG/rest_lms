"""
Student accounts: tuition and fee charges, payments, refunds and payment plans.

Every money movement is one AccountEntry row (a ledger). Charges are positive,
payments and refunds are negative, so a student's balance is the sum of their
entries. Entries are never edited or deleted once posted; mistakes are fixed
with an Adjustment entry, so the history always adds up.

Prices and refund rules are tables the Business Office edits on screen:
TuitionBand, FeeType, RefundTier and BillingSettings.
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

CENTS = Decimal("0.01")


def money(value):
    return Decimal(value).quantize(CENTS)


class BillingSettings(models.Model):
    """One row of billing rules, edited in the staff screens. Use BillingSettings.load()."""

    audit_tuition_percent = models.PositiveIntegerField(default=50, help_text="Audit tuition as a % of regular tuition.")
    school_cancelled_refund_percent = models.PositiveIntegerField(
        default=100, help_text="Refund when the school cancels a course.",
    )
    payment_plan_installments = models.PositiveIntegerField(
        default=3, help_text="Monthly payments in a term's plan (12-week term = 3 monthly payments).",
    )
    payment_plan_interval_days = models.PositiveIntegerField(default=28, help_text="Days between plan payments.")
    financial_hold_threshold = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("0.00"),
        help_text="A past-due balance above this amount puts a financial hold on the student "
                  "(blocks grades, transcripts, final exams and diplomas).",
    )
    online_payments_enabled = models.BooleanField(
        default=True, help_text="Show the Pay online button (also needs the Stripe keys in the server settings).",
    )

    class Meta:
        verbose_name = verbose_name_plural = "billing settings"

    def __str__(self):
        return "Billing settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class TuitionBand(models.Model):
    """
    Price per credit, set at the start of each term by the student's total
    credits earned (including accepted transfer credit).
    """

    name = models.CharField(max_length=50, help_text="e.g. Associate/Certificate rate")
    min_credits_earned = models.PositiveIntegerField(help_text="Band starts at this many credits earned (0 for the first band).")
    rate_per_credit = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        ordering = ["min_credits_earned"]

    def __str__(self):
        return f"{self.name}: ${self.rate_per_credit}/credit from {self.min_credits_earned} credits earned"


class FeeType(models.Model):
    code = models.SlugField(max_length=30, unique=True, help_text="Used by the code; don't change it for the built-in fees.")
    name = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    refundable = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} (${self.amount})"


class RefundTier(models.Model):
    """
    Tuition refund when a course is dropped, by days since the student registered.
    The tier with the smallest 'up to day' that covers the drop date applies; after the
    last tier, nothing is refunded.
    """

    up_to_day = models.PositiveIntegerField(help_text="Drops this many days or fewer after registering...")
    refund_percent = models.PositiveIntegerField(help_text="...get this % of the course's tuition back.")

    class Meta:
        ordering = ["up_to_day"]

    def __str__(self):
        return f"Within {self.up_to_day} days: {self.refund_percent}% refund"


class AccountEntry(models.Model):
    class Kind(models.TextChoices):
        TUITION = "tuition", "Tuition"
        FLAT_TUITION = "flat_tuition", "Program tuition (flat rate)"
        FEE = "fee", "Fee"
        PAYMENT = "payment", "Payment"
        REFUND = "refund", "Tuition refund (credit to account)"
        PAYOUT = "payout", "Money returned to student"
        ADJUSTMENT = "adjustment", "Adjustment"

    CHARGE_KINDS = {Kind.TUITION, Kind.FLAT_TUITION, Kind.FEE, Kind.PAYOUT}
    CREDIT_KINDS = {Kind.PAYMENT, Kind.REFUND}

    class Method(models.TextChoices):
        CARD_ONLINE = "card_online", "Card (online)"
        CASH = "cash", "Cash"
        CHECK = "check", "Check"
        CARD_OFFICE = "card_office", "Card (in office)"
        OTHER = "other", "Other"

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="account_entries")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    description = models.CharField(max_length=255)
    amount = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="Enter a positive number. Payments and refunds are recorded as credits automatically. "
                  "For an adjustment, positive adds to what the student owes and negative takes away.",
    )
    posted_on = models.DateField(default=timezone.localdate)
    registration = models.ForeignKey(
        "registration.Registration", on_delete=models.PROTECT, null=True, blank=True, related_name="account_entries",
    )
    program_enrollment = models.ForeignKey(
        "students.ProgramEnrollment", on_delete=models.PROTECT, null=True, blank=True, related_name="account_entries",
    )
    fee_type = models.ForeignKey(FeeType, on_delete=models.PROTECT, null=True, blank=True)
    method = models.CharField(max_length=20, choices=Method.choices, blank=True, help_text="Payments and payouts only.")
    reference = models.CharField(max_length=100, blank=True, help_text="Check number, receipt or Stripe id.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "account entry"
        verbose_name_plural = "account entries"
        ordering = ["posted_on", "id"]

    def __str__(self):
        return f"{self.posted_on} {self.student.student_number} {self.description} {self.amount}"

    def clean(self):
        if self.amount is None:
            return
        if self.kind != self.Kind.ADJUSTMENT and self.amount == 0:
            raise ValidationError({"amount": "Enter an amount."})
        if self.kind == self.Kind.FEE and not self.fee_type_id and not self.description:
            raise ValidationError({"fee_type": "Choose the fee."})

    def save(self, *args, **kwargs):
        # Charges are positive and credits negative, whatever sign was typed.
        if self.kind in self.CHARGE_KINDS:
            self.amount = abs(self.amount)
        elif self.kind in self.CREDIT_KINDS:
            self.amount = -abs(self.amount)
        self.amount = money(self.amount)
        if self.kind == self.Kind.FEE and self.fee_type_id and not self.description:
            self.description = self.fee_type.name
        super().save(*args, **kwargs)


class PaymentPlan(models.Model):
    """Monthly payments for one term: the term's charges split equally across the 12 weeks."""

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="payment_plans")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="+")
    installments = models.PositiveIntegerField()
    first_due_on = models.DateField()
    interval_days = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "term"], name="one_plan_per_student_term")]

    def __str__(self):
        return f"{self.student} - {self.term} ({self.installments} payments)"

    def due_dates(self):
        from datetime import timedelta
        return [self.first_due_on + timedelta(days=i * self.interval_days) for i in range(self.installments)]


class OnlinePayment(models.Model):
    """A card payment through Stripe Checkout. The ledger payment entry is posted when Stripe confirms it."""

    class Status(models.TextChoices):
        STARTED = "started", "Started"
        PAID = "paid", "Paid"
        EXPIRED = "expired", "Expired / abandoned"

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="online_payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STARTED)
    stripe_session_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True)
    entry = models.OneToOneField(AccountEntry, on_delete=models.PROTECT, null=True, blank=True, related_name="online_payment")
    refunded_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.student.student_number} ${self.amount} ({self.get_status_display()})"

    @property
    def refundable_amount(self):
        return self.amount - self.refunded_amount if self.status == self.Status.PAID else Decimal("0.00")


class Payout(models.Model):
    """
    Money sent back to a student who has a credit balance (after a refund).
    Card payments are refunded through Stripe; cash and check payouts are recorded here.
    """

    class Method(models.TextChoices):
        STRIPE = "stripe", "Refund to the card through Stripe"
        CHECK = "check", "Check"
        CASH = "cash", "Cash"

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="payouts")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=10, choices=Method.choices)
    online_payment = models.ForeignKey(
        OnlinePayment, on_delete=models.PROTECT, null=True, blank=True,
        help_text="For a Stripe refund: the card payment to refund.",
    )
    reference = models.CharField(max_length=100, blank=True, help_text="Check number. Filled in for Stripe.")
    note = models.CharField(max_length=255, blank=True)
    entry = models.OneToOneField(AccountEntry, on_delete=models.PROTECT, null=True, blank=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"${self.amount} to {self.student} ({self.get_method_display()})"
