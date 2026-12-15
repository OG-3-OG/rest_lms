"""
Academic records: GPA, academic standing (probation, Dean review), the degree audit,
graduation and conferral, and transcript requests.

The rules live in records/services.py. The numbers they use (probation GPAs, honors
GPAs, whether a transcript needs a zero balance...) are in RecordsSettings, which staff
edit on screen.
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


def gpa_field(**kwargs):
    return models.DecimalField(max_digits=3, decimal_places=2, **kwargs)


class RecordsSettings(models.Model):
    """One row of records rules, edited in the staff screens. Use RecordsSettings.load()."""

    # Academic probation (catalog): cumulative GPA of at least 1.8 up to 47 credits attempted, 2.0 from 48.
    probation_credit_threshold = models.PositiveIntegerField(
        default=48, help_text="Credits attempted at which the higher probation GPA starts.",
    )
    probation_gpa_below_threshold = gpa_field(
        default=Decimal("1.80"), help_text="Minimum cumulative GPA before that many credits attempted.",
    )
    probation_gpa = gpa_field(default=Decimal("2.00"), help_text="Minimum cumulative GPA from then on.")
    # Dismissal (catalog): referred to the Academic Dean for review, never automatic.
    dismissal_review_credits = models.PositiveIntegerField(
        default=72, help_text="A student still under the dismissal-review GPA after attempting this many credits "
                              "is referred to the Academic Dean.",
    )
    dismissal_review_gpa = gpa_field(default=Decimal("2.00"))
    probation_min_improvement = gpa_field(
        default=Decimal("0.10"),
        help_text="A student on probation whose cumulative GPA rises by less than this in a term (and is still "
                  "below the minimum) is referred to the Dean. The catalog says \"a substantial reduction\".",
    )
    graduation_min_gpa = gpa_field(default=Decimal("2.00"), help_text="Minimum cumulative GPA to graduate.")
    cum_laude_gpa = gpa_field(default=Decimal("3.50"), verbose_name="Cum Laude GPA")
    magna_cum_laude_gpa = gpa_field(default=Decimal("3.65"), verbose_name="Magna Cum Laude GPA")
    summa_cum_laude_gpa = gpa_field(default=Decimal("3.90"), verbose_name="Summa Cum Laude GPA")
    honors_for_certificates = models.BooleanField(
        default=False, help_text="Give graduation honors for certificates too (not only degrees).",
    )
    transcripts_need_zero_balance = models.BooleanField(
        default=True,
        help_text="Catalog: no transcript is released while the school account is not paid in full. "
                  "If off, only a financial hold or an unpaid amount already due (including the transcript fee) blocks it.",
    )
    show_record_during_hold = models.BooleanField(
        default=False,
        help_text="Let a student with a financial hold see their grades and GPA on the My record page. "
                  "(Grades are held during a financial hold, so this is off by default.)",
    )
    school_address = models.TextField(blank=True, help_text="Printed under the school name on transcripts.")
    registrar_title = models.CharField(max_length=100, default="Registrar", help_text="Printed on the signature line.")

    class Meta:
        verbose_name = verbose_name_plural = "records settings"
        permissions = [
            ("view_any_record", "Can see any student's academic record and degree audit"),
            ("view_advisee_record", "Can see advisees' academic records and degree audits"),
            ("confer_degree", "Can confer degrees and certificates"),
        ]

    def __str__(self):
        return "Records settings"

    def clean(self):
        if not (self.cum_laude_gpa <= self.magna_cum_laude_gpa <= self.summa_cum_laude_gpa):
            raise ValidationError("Honors GPAs must go up: Cum Laude <= Magna <= Summa.")

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class TermStanding(models.Model):
    """
    A student's academic standing at the close of one term. Worked out from grades by
    `python manage.py update_standing` (or the button on the Academic standing page).
    Probation applies to the following term. Dismissal is a Dean decision, never automatic.
    """

    class Standing(models.TextChoices):
        GOOD = "good", "Good standing"
        PROBATION = "probation", "Academic probation"
        DEAN_REVIEW = "dean_review", "Probation: referred to the Dean for review"

    class Decision(models.TextChoices):
        NONE = "", "No decision yet"
        CONTINUE = "continue", "Continue on probation"
        DISMISSED = "dismissed", "Dropped from the degree program"
        REINSTATED = "reinstated", "Reinstated by the Dean"

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="standings")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="+")
    term_gpa = gpa_field(null=True, blank=True)
    cumulative_gpa = gpa_field(null=True, blank=True)
    credits_attempted = models.PositiveIntegerField(default=0, help_text="Cumulative RLST credits attempted.")
    credits_earned = models.PositiveIntegerField(default=0, help_text="Cumulative credits earned, transfer included.")
    standing = models.CharField(max_length=20, choices=Standing.choices, default=Standing.GOOD)
    reason = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    dean_decision = models.CharField(max_length=20, choices=Decision.choices, blank=True)
    dean_note = models.CharField(max_length=255, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-term__first_class_date", "student"]
        constraints = [models.UniqueConstraint(fields=["student", "term"], name="one_standing_per_student_term")]
        permissions = [("review_standing", "Can review academic standing and record Dean decisions")]

    def __str__(self):
        return f"{self.student} - {self.term}: {self.get_standing_display()}"


def transcript_upload(instance, filename):
    return f"transcripts/{instance.student_id}/{uuid.uuid4().hex}.pdf"


class TranscriptRequest(models.Model):
    """
    A written request for a transcript (catalog: $15 each, official or unofficial; not by phone;
    the student signs a release; nothing is released while the account owes money).
    Official copies go in a sealed envelope to a third party; unofficial copies go to the student.
    """

    class Kind(models.TextChoices):
        OFFICIAL = "official", "Official (sealed, sent to a school or employer)"
        UNOFFICIAL = "unofficial", "Unofficial (sent to me)"

    class Delivery(models.TextChoices):
        MAIL = "mail", "Mail"
        EMAIL = "email", "Email (PDF)"
        PICKUP = "pickup", "Pick up at the office"

    class Status(models.TextChoices):
        WAITING = "waiting", "Requested"
        ISSUED = "issued", "Issued"
        CANCELLED = "cancelled", "Cancelled"

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="transcript_requests")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    copies = models.PositiveSmallIntegerField(default=1)
    delivery = models.CharField(max_length=10, choices=Delivery.choices, default=Delivery.MAIL)
    recipient_name = models.CharField(max_length=200, blank=True, help_text="School, employer or person receiving it.")
    recipient_address = models.TextField(blank=True)
    recipient_email = models.EmailField(blank=True)
    signature = models.CharField(
        max_length=200, help_text="The student's full name, typed as their signature on the records release.",
    )
    requested_at = models.DateTimeField(default=timezone.now)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    fee_entry = models.ForeignKey(
        "billing.AccountEntry", on_delete=models.PROTECT, null=True, blank=True, related_name="+", editable=False,
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.WAITING)
    issued_at = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    verification_code = models.CharField(max_length=12, blank=True, editable=False)
    pdf = models.FileField(upload_to=transcript_upload, blank=True, editable=False,
                           help_text="The transcript exactly as issued.")
    staff_note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        permissions = [("issue_transcript", "Can issue transcripts")]

    def __str__(self):
        return f"{self.get_kind_display().split(' (')[0]} transcript for {self.student} ({self.get_status_display()})"

    @property
    def kind_label(self):
        return self.get_kind_display().split(" (")[0]
