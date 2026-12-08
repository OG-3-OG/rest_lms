"""
The only file that talks to Stripe. Card details never touch our server:
students pay on Stripe's own Checkout page and Stripe tells us when it's done.

Settings (in .env):
    STRIPE_SECRET_KEY       sk_test_... while testing, sk_live_... when live
    STRIPE_WEBHOOK_SECRET   whsec_... from the webhook you add in the Stripe dashboard

Docs: https://docs.stripe.com/payments/checkout
"""

from decimal import Decimal

import stripe
from django.conf import settings


class StripeNotConfigured(Exception):
    pass


def is_configured():
    return bool(settings.STRIPE_SECRET_KEY)


def _client():
    if not is_configured():
        raise StripeNotConfigured("Online payments are not set up (STRIPE_SECRET_KEY is empty).")
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY)


def _cents(amount):
    return int((Decimal(amount) * 100).quantize(Decimal("1")))


def create_checkout_session(online_payment, success_url, cancel_url):
    """Start a Stripe Checkout page for one payment. Returns (session id, URL to send the student to)."""
    student = online_payment.student
    session = _client().v1.checkout.sessions.create(params={
        "mode": "payment",
        "line_items": [{
            "quantity": 1,
            "price_data": {
                "currency": settings.STRIPE_CURRENCY,
                "unit_amount": _cents(online_payment.amount),
                "product_data": {"name": f"Payment on student account {student.student_number}"},
            },
        }],
        "customer_email": student.user.email or None,
        "client_reference_id": str(online_payment.pk),
        "metadata": {"online_payment_id": str(online_payment.pk), "student_number": student.student_number},
        "success_url": success_url + "?session_id={CHECKOUT_SESSION_ID}",
        "cancel_url": cancel_url,
    })
    return session.id, session.url


def retrieve_session(session_id):
    return _client().v1.checkout.sessions.retrieve(session_id)


def parse_webhook(payload, signature):
    """Check the webhook really came from Stripe. Raises ValueError or SignatureVerificationError if not."""
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise StripeNotConfigured("STRIPE_WEBHOOK_SECRET is empty.")
    return stripe.Webhook.construct_event(payload, signature, settings.STRIPE_WEBHOOK_SECRET)


def refund(payment_intent, amount):
    """Refund part or all of a card payment. Returns the Stripe refund id."""
    result = _client().v1.refunds.create(params={"payment_intent": payment_intent, "amount": _cents(amount)})
    return result.id
