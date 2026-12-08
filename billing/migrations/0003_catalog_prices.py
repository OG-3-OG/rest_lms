"""Load the catalog's tuition rates, fees and refund rules. Edit them later in the staff screens."""

from decimal import Decimal

from django.db import migrations

TUITION_BANDS = [
    # (name, credits earned at start of term, rate per credit)
    ("Associate/Certificate rate, 1-72 credits", 0, "45.00"),
    ("Bachelor's rate, 73-144 credits", 73, "50.00"),
    ("Master's rate, 145-180 credits", 145, "55.00"),
    ("Doctorate rate, 181+ credits", 181, "60.00"),
]

FEES = [
    # (code, name, amount, refundable)
    ("application", "Application fee", "35.00", False),
    ("transfer-evaluation", "Transfer credit evaluation fee", "150.00", False),
    ("late-registration", "Late registration fee", "25.00", True),
    ("transcript", "Transcript fee", "15.00", True),
    ("makeup-test", "Make-up quiz or test fee", "5.00", True),
    ("makeup-exam", "Make-up mid-semester or final exam fee", "10.00", True),
]

REFUND_TIERS = [(7, 100), (30, 50)]  # after 30 days: no refund


def load(apps, schema_editor):
    TuitionBand = apps.get_model("billing", "TuitionBand")
    FeeType = apps.get_model("billing", "FeeType")
    RefundTier = apps.get_model("billing", "RefundTier")
    for name, minimum, rate in TUITION_BANDS:
        TuitionBand.objects.get_or_create(min_credits_earned=minimum, defaults={"name": name, "rate_per_credit": Decimal(rate)})
    for code, name, amount, refundable in FEES:
        FeeType.objects.get_or_create(code=code, defaults={"name": name, "amount": Decimal(amount), "refundable": refundable})
    for days, pct in REFUND_TIERS:
        RefundTier.objects.get_or_create(up_to_day=days, defaults={"refund_percent": pct})


class Migration(migrations.Migration):
    dependencies = [("billing", "0002_initial")]
    operations = [migrations.RunPython(load, migrations.RunPython.noop)]
