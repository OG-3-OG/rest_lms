"""
Billing rules: tuition, fees, refunds, balances, payment plans and holds.

Registration calls these when a student is registered, drops or withdraws.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from academics import grades

from .models import (
    AccountEntry, BillingSettings, FeeType, OnlinePayment, PaymentPlan, Payout, RefundTier, TuitionBand, money,
)

ZERO = Decimal("0.00")

# Built-in fee codes (rows in FeeType; amounts are edited on screen).
APPLICATION_FEE = "application"
TRANSFER_EVALUATION_FEE = "transfer-evaluation"
LATE_REGISTRATION_FEE = "late-registration"
TRANSCRIPT_FEE = "transcript"
MAKEUP_TEST_FEE = "makeup-test"
MAKEUP_EXAM_FEE = "makeup-exam"


# ---------------------------------------------------------------- tuition

def credits_earned_before(student, term):
    """
    Credits the student had earned when `term` started: accepted transfer credit plus
    RLST courses passed (C or better, or S) in earlier terms. This sets the tuition rate.
    """
    transfer = student.transfer_credits.aggregate(total=Sum("credits"))["total"] or 0
    earlier = student.registrations.filter(
        is_audit=False, grade__in=grades.EARNS_CREDIT, section__term__first_class_date__lt=term.first_class_date,
    ) if term.first_class_date else student.registrations.none()
    rlst = earlier.aggregate(total=Sum("credits"))["total"] or 0
    return transfer + rlst


def tuition_band(credits_earned):
    return TuitionBand.objects.filter(min_credits_earned__lte=credits_earned).order_by("-min_credits_earned").first()


def covered_by_flat_tuition(student, course):
    """
    Chaplaincy students pay one flat price for the program. A course is covered when
    it is part of a flat-price program the student is in and they are in no other
    program (degree students taking chaplaincy courses pay the per-credit rate).
    """
    active = list(student.active_enrollments.select_related("program"))
    if not active or any(e.program.flat_tuition is None for e in active):
        return False
    return any(e.program.requirements.filter(course=course).exists() for e in active)


def tuition_for(registration):
    """(amount, description) for one registration's tuition."""
    course = registration.course
    if covered_by_flat_tuition(registration.student, course):
        return ZERO, f"{course.code}: covered by program tuition"
    earned = credits_earned_before(registration.student, registration.term)
    band = tuition_band(earned)
    if band is None:
        raise ValueError("No tuition bands are set up. Add them under Billing > Tuition bands.")
    amount = band.rate_per_credit * registration.credits
    description = f"{course.code}-{registration.section.section_code}: {registration.credits} cr x ${band.rate_per_credit} ({band.name})"
    if registration.is_audit:
        pct = BillingSettings.load().audit_tuition_percent
        amount = amount * pct / 100
        description += f", audit {pct}%"
    return money(amount), description


def charge_tuition(registration, user=None):
    amount, description = tuition_for(registration)
    if amount == ZERO:
        return None
    return AccountEntry.objects.create(
        student=registration.student, term=registration.term, kind=AccountEntry.Kind.TUITION,
        description=description, amount=amount, registration=registration, created_by=user,
    )


def tuition_net(registration):
    """Tuition still charged for a registration after earlier refunds and audit changes."""
    return registration.account_entries.filter(
        kind__in=[AccountEntry.Kind.TUITION, AccountEntry.Kind.REFUND, AccountEntry.Kind.ADJUSTMENT]
    ).aggregate(total=Sum("amount"))["total"] or ZERO


def change_tuition_for_audit_switch(registration, user=None):
    """After switching credit <-> audit in the drop/add period, bring the tuition in line with the new price."""
    target, _ = tuition_for(registration)
    difference = money(target - tuition_net(registration))
    if difference == ZERO:
        return None
    label = "audit" if registration.is_audit else "credit"
    return AccountEntry.objects.create(
        student=registration.student, term=registration.term, kind=AccountEntry.Kind.ADJUSTMENT,
        description=f"{registration.course.code}: changed to {label}", amount=difference,
        registration=registration, created_by=user,
    )


# ---------------------------------------------------------------- fees

def charge_fee(student, code, term=None, user=None, description=""):
    fee = FeeType.objects.get(code=code)
    return AccountEntry.objects.create(
        student=student, term=term, kind=AccountEntry.Kind.FEE, fee_type=fee,
        description=description or fee.name, amount=fee.amount, created_by=user,
    )


def charge_late_fee_if_due(registration, user=None):
    """$25 once per term when the student registered after registration night."""
    term = registration.term
    if not term.registration_night or registration.requested_on <= term.registration_night:
        return None
    fee = FeeType.objects.filter(code=LATE_REGISTRATION_FEE, is_active=True).first()
    if fee is None:
        return None
    already = AccountEntry.objects.filter(student=registration.student, term=term, fee_type=fee).exists()
    if already:
        return None
    return charge_fee(registration.student, LATE_REGISTRATION_FEE, term=term, user=user,
                      description=f"Late registration fee ({term})")


# ---------------------------------------------------------------- refunds

def refund_percent(days_since_registering):
    tier = RefundTier.objects.filter(up_to_day__gte=days_since_registering).order_by("up_to_day").first()
    return tier.refund_percent if tier else 0


def refund_tuition(registration, on_date, user=None, school_cancelled=False):
    """
    Refund a dropped course's tuition. The clock runs from the day the student registered
    for the term (100% within 7 days, 50% within 30, then nothing, by default). A course
    the school cancels is refunded in full.
    """
    charged = tuition_net(registration)
    if charged <= ZERO:
        return None
    if school_cancelled:
        pct = BillingSettings.load().school_cancelled_refund_percent
        why = "course cancelled by the school"
    else:
        days = (on_date - registration.requested_on).days
        pct = refund_percent(days)
        why = f"dropped {days} days after registering"
    amount = money(charged * pct / 100)
    if amount == ZERO:
        return None
    return AccountEntry.objects.create(
        student=registration.student, term=registration.term, kind=AccountEntry.Kind.REFUND,
        description=f"{registration.course.code}: {pct}% tuition refund ({why})", amount=amount,
        registration=registration, posted_on=on_date, created_by=user,
    )


def charge_flat_tuition(enrollment, user=None):
    program = enrollment.program
    if program.flat_tuition is None or enrollment.account_entries.filter(kind=AccountEntry.Kind.FLAT_TUITION).exists():
        return None
    return AccountEntry.objects.create(
        student=enrollment.student, term=enrollment.start_term, kind=AccountEntry.Kind.FLAT_TUITION,
        description=f"{program.name} program tuition", amount=program.flat_tuition,
        program_enrollment=enrollment, posted_on=enrollment.started_on or timezone.localdate(), created_by=user,
    )


def refund_flat_tuition(enrollment, on_date, user=None):
    """Same refund tiers as courses, counted from the day the program was billed."""
    charge = enrollment.account_entries.filter(kind=AccountEntry.Kind.FLAT_TUITION).first()
    if charge is None or enrollment.account_entries.filter(kind=AccountEntry.Kind.REFUND).exists():
        return None
    days = (on_date - charge.posted_on).days
    pct = refund_percent(days)
    amount = money(charge.amount * pct / 100)
    if amount == ZERO:
        return None
    return AccountEntry.objects.create(
        student=enrollment.student, term=enrollment.start_term, kind=AccountEntry.Kind.REFUND,
        description=f"{enrollment.program.name}: {pct}% refund (withdrew {days} days after enrolling)",
        amount=amount, program_enrollment=enrollment, posted_on=on_date, created_by=user,
    )


# ---------------------------------------------------------------- balances

def balance(student):
    """What the student owes now (negative = the school owes the student)."""
    return student.account_entries.aggregate(total=Sum("amount"))["total"] or ZERO


def _scheduled_charges(student):
    """
    (due date, amount) for everything the student has been charged, net of refunds.
    Term charges are due by the first class (payment is expected at registration), or
    split across the term's monthly payment plan.
    """
    plans = {p.term_id: p for p in student.payment_plans.all()}
    plan_totals = {}
    schedule = []
    entries = student.account_entries.exclude(kind__in=[AccountEntry.Kind.PAYMENT, AccountEntry.Kind.PAYOUT]).select_related("term")
    for entry in entries:
        if entry.term_id in plans:
            plan_totals[entry.term_id] = plan_totals.get(entry.term_id, ZERO) + entry.amount
            continue
        due = entry.posted_on
        if entry.term and entry.term.first_class_date and entry.term.first_class_date > due:
            due = entry.term.first_class_date
        schedule.append((due, entry.amount))
    for term_id, total in plan_totals.items():
        plan = plans[term_id]
        share = money(total / plan.installments)
        dates = plan.due_dates()
        for i, due in enumerate(dates):
            amount = total - share * (plan.installments - 1) if i == len(dates) - 1 else share
            schedule.append((due, amount))
    return sorted(schedule)


def _paid(student):
    """Payments received, less money returned to the student."""
    total = student.account_entries.filter(
        kind__in=[AccountEntry.Kind.PAYMENT, AccountEntry.Kind.PAYOUT]
    ).aggregate(total=Sum("amount"))["total"] or ZERO
    return -total


def amount_due_by(student, day):
    """What must have been paid by `day` (inclusive), less what has been paid."""
    due = sum((amount for when, amount in _scheduled_charges(student) if when <= day), ZERO)
    return max(money(due - _paid(student)), ZERO)


def past_due(student, today=None):
    today = today or timezone.localdate()
    return amount_due_by(student, today - timedelta(days=1))


def next_installment(student, today=None):
    """(date, amount) of the next scheduled amount after today, or None."""
    today = today or timezone.localdate()
    upcoming = [(when, amount) for when, amount in _scheduled_charges(student) if when > today]
    if not upcoming or balance(student) <= ZERO:
        return None
    return upcoming[0]


def has_financial_hold(student, today=None):
    """
    True if the student's account blocks grades, transcripts, final exams and diplomas:
    a past-due balance over the threshold, or a financial hold placed by staff.
    Later phases (grades, transcripts) call this.
    """
    if past_due(student, today) > BillingSettings.load().financial_hold_threshold:
        return True
    return student.holds.filter(kind="financial", released_on__isnull=True).exists()


@dataclass
class StatementLine:
    entry: AccountEntry
    running_balance: Decimal


def statement(student, term=None):
    entries = student.account_entries.select_related("term", "registration__section__course")
    if term is not None:
        entries = entries.filter(Q(term=term))
    lines, running = [], ZERO
    for entry in entries.order_by("posted_on", "id"):
        running += entry.amount
        lines.append(StatementLine(entry, running))
    return lines


# ---------------------------------------------------------------- payment plans

def create_payment_plan(student, term):
    settings = BillingSettings.load()
    first = max(term.first_class_date or timezone.localdate(), timezone.localdate())
    plan, _ = PaymentPlan.objects.get_or_create(
        student=student, term=term,
        defaults={"installments": settings.payment_plan_installments, "first_due_on": first,
                  "interval_days": settings.payment_plan_interval_days},
    )
    return plan


# ---------------------------------------------------------------- payments

@transaction.atomic
def record_online_payment(online_payment_id, payment_intent=""):
    """Post the ledger entry for a Stripe payment once. Safe to call twice (webhook + return page)."""
    payment = OnlinePayment.objects.select_for_update().get(pk=online_payment_id)
    if payment.status == OnlinePayment.Status.PAID:
        return payment
    payment.entry = AccountEntry.objects.create(
        student=payment.student, kind=AccountEntry.Kind.PAYMENT, description="Online card payment",
        amount=payment.amount, method=AccountEntry.Method.CARD_ONLINE, reference=payment_intent or payment.stripe_session_id or "",
    )
    payment.status = OnlinePayment.Status.PAID
    payment.stripe_payment_intent = payment_intent or ""
    payment.paid_at = timezone.now()
    payment.save()
    return payment


class PayoutError(Exception):
    pass


def validate_payout(payout):
    credit = -balance(payout.student)
    if payout.amount is None or payout.amount <= ZERO:
        raise PayoutError("Enter an amount above zero.")
    if payout.amount > credit:
        raise PayoutError(f"The student's credit balance is only ${max(credit, ZERO)}.")
    if payout.method == Payout.Method.STRIPE:
        online = payout.online_payment
        if online is None or online.student_id != payout.student_id:
            raise PayoutError("Choose one of this student's card payments to refund.")
        if payout.amount > online.refundable_amount:
            raise PayoutError(f"Only ${online.refundable_amount} of that card payment can be refunded.")


@transaction.atomic
def issue_payout(payout, user=None):
    """Send money back to a student with a credit balance, then record it on their account."""
    from . import stripe_gateway

    validate_payout(payout)
    if payout.method == Payout.Method.STRIPE:
        online = payout.online_payment
        payout.reference = stripe_gateway.refund(online.stripe_payment_intent, payout.amount)
        online.refunded_amount += payout.amount
        online.save(update_fields=["refunded_amount"])
    method = {Payout.Method.STRIPE: AccountEntry.Method.CARD_ONLINE, Payout.Method.CHECK: AccountEntry.Method.CHECK,
              Payout.Method.CASH: AccountEntry.Method.CASH}[payout.method]
    payout.created_by = user
    payout.entry = AccountEntry.objects.create(
        student=payout.student, kind=AccountEntry.Kind.PAYOUT, description=f"Refund paid to student ({payout.get_method_display()})",
        amount=payout.amount, method=method, reference=payout.reference, created_by=user,
    )
    payout.save()
    return payout

