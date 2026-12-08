import json
import logging
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from academics.models import Term
from students.models import Student

from . import services, stripe_gateway
from .models import BillingSettings, OnlinePayment, money

log = logging.getLogger(__name__)


def _account_context(student, term=None):
    today = timezone.localdate()
    charged_terms = Term.objects.filter(pk__in=student.account_entries.exclude(term=None).values("term")).order_by("-first_class_date")
    plans = {p.term_id: p for p in student.payment_plans.all()}
    settings = BillingSettings.load()
    return {
        "student": student,
        "lines": services.statement(student, term),
        "term": term,
        "terms": charged_terms,
        "plans": plans,
        "plan_terms": [t for t in charged_terms if t.pk not in plans and t.end_date and t.end_date >= today],
        "balance": services.balance(student),
        "past_due": services.past_due(student),
        "due_now": services.amount_due_by(student, today),
        "next_installment": services.next_installment(student),
        "financial_hold": services.has_financial_hold(student),
        "online_payments": settings.online_payments_enabled and stripe_gateway.is_configured(),
        "installments": settings.payment_plan_installments,
        "today": today,
    }


def _term_from(request):
    return get_object_or_404(Term, pk=request.GET["term"]) if request.GET.get("term") else None


@login_required
def my_account(request):
    student = getattr(request.user, "student", None)
    if student is None:
        raise PermissionDenied("Only students have an account statement.")
    return render(request, "billing/statement.html", _account_context(student, _term_from(request)))


@login_required
def student_account(request, student_number):
    """The same statement, for the Business Office and other staff with billing access."""
    if not request.user.has_perm("billing.view_accountentry"):
        raise PermissionDenied
    student = get_object_or_404(Student, student_number=student_number)
    context = _account_context(student, _term_from(request))
    context["staff_view"] = True
    return render(request, "billing/statement.html", context)


@login_required
@require_POST
def start_payment_plan(request, term_id):
    student = getattr(request.user, "student", None)
    if student is None:
        raise PermissionDenied
    term = get_object_or_404(Term, pk=term_id)
    plan = services.create_payment_plan(student, term)
    dates = ", ".join(d.strftime("%b %-d") for d in plan.due_dates())
    messages.success(request, f"Monthly payment plan set up for {term}: payments due {dates}.")
    return redirect("billing:account")


@login_required
@require_POST
def pay(request):
    """Send the student to Stripe's Checkout page to pay by card."""
    student = getattr(request.user, "student", None)
    if student is None:
        raise PermissionDenied
    if not (BillingSettings.load().online_payments_enabled and stripe_gateway.is_configured()):
        messages.error(request, "Online payments are not available. Please contact the Business Office.")
        return redirect("billing:account")
    try:
        amount = money(Decimal(request.POST.get("amount", "")))
    except (InvalidOperation, ValueError):
        amount = Decimal("0")
    owed = services.balance(student)
    if amount < Decimal("1.00") or amount > owed:
        messages.error(request, f"Enter an amount between $1.00 and your balance (${owed}).")
        return redirect("billing:account")
    payment = OnlinePayment.objects.create(student=student, amount=amount)
    try:
        session_id, url = stripe_gateway.create_checkout_session(
            payment,
            success_url=request.build_absolute_uri(reverse("billing:pay_done")),
            cancel_url=request.build_absolute_uri(reverse("billing:account")),
        )
    except Exception:  # Stripe down, bad key... don't show the student a crash page
        log.exception("Could not start Stripe Checkout")
        payment.status = OnlinePayment.Status.EXPIRED
        payment.save(update_fields=["status"])
        messages.error(request, "We couldn't reach the card processor. Please try again later.")
        return redirect("billing:account")
    payment.stripe_session_id = session_id
    payment.save(update_fields=["stripe_session_id"])
    return redirect(url)


@login_required
def pay_done(request):
    """Stripe sends the student back here. The webhook normally records the payment; this is a backup."""
    session_id = request.GET.get("session_id", "")
    payment = OnlinePayment.objects.filter(stripe_session_id=session_id, student__user=request.user).first()
    if payment and payment.status != OnlinePayment.Status.PAID:
        try:
            session = stripe_gateway.retrieve_session(session_id)
            if session.payment_status == "paid":
                services.record_online_payment(payment.pk, session.payment_intent or "")
        except Exception:
            log.exception("Could not check Stripe session %s", session_id)
    payment = OnlinePayment.objects.filter(pk=payment.pk).first() if payment else None
    if payment and payment.status == OnlinePayment.Status.PAID:
        messages.success(request, f"Thank you. Your payment of ${payment.amount} has been received.")
    else:
        messages.success(request, "Thank you. Your payment will appear on your statement once the card processor confirms it.")
    return redirect("billing:account")


@csrf_exempt
@require_POST
def stripe_webhook(request):
    """Stripe calls this when a payment completes. Signed by Stripe, so it can't be faked."""
    try:
        stripe_gateway.parse_webhook(request.body, request.headers.get("Stripe-Signature", ""))
    except stripe_gateway.StripeNotConfigured:
        return HttpResponse(status=503)
    except Exception:
        return HttpResponseBadRequest("Invalid signature")
    event = json.loads(request.body)  # verified above; plain dicts are simpler to read than Stripe objects
    if event["type"] in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        session = event["data"]["object"]
        payment_id = (session.get("metadata") or {}).get("online_payment_id")
        if session.get("payment_status") == "paid" and payment_id and OnlinePayment.objects.filter(pk=payment_id).exists():
            services.record_online_payment(int(payment_id), session.get("payment_intent") or "")
    elif event["type"] == "checkout.session.expired":
        session = event["data"]["object"]
        OnlinePayment.objects.filter(stripe_session_id=session.get("id"), status=OnlinePayment.Status.STARTED).update(
            status=OnlinePayment.Status.EXPIRED
        )
    return HttpResponse(status=200)
