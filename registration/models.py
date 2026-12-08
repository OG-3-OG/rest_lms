"""
Course sections, registrations, holds and Dean overrides.

The rules that decide whether a student may register live in
registration/services.py. The numbers those rules use (maximum load,
whether the advisor must approve, retake limits...) are in
RegistrationSettings, which staff edit on screen.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from academics import grades
from accounts.roles import INSTRUCTOR


class RegistrationSettings(models.Model):
    """One row of registration rules, edited in the staff screens. Use RegistrationSettings.load()."""

    max_credits_per_term = models.PositiveIntegerField(
        default=15,
        help_text="Most credits a student may take in one term without a Dean override. "
                  "(The catalog does not set a maximum; 9 credits is full time.)",
    )
    require_advisor_approval = models.BooleanField(
        default=True, help_text="Every registration waits for the student's advisor to approve it.",
    )
    dean_approves_drops = models.BooleanField(
        default=True,
        help_text="Every drop or withdrawal waits for the Academic Dean. If off, drops in week 1 go through at once "
                  "(withdrawals after week 1 always need the Dean, who records WP or WF).",
    )
    allow_in_progress_prerequisites = models.BooleanField(
        default=True,
        help_text="A prerequisite the student is taking in an earlier term (not yet graded) counts as met, "
                  "so they can register for the next term before grades are in.",
    )
    max_retake_courses = models.PositiveIntegerField(default=3, help_text="Most different courses a student may retake.")
    max_retakes_per_course = models.PositiveIntegerField(default=1, help_text="How many times each course may be retaken.")
    block_registration_when_past_due = models.BooleanField(
        default=True, help_text="A student with a past-due balance cannot register until it is paid (Dean can override).",
    )

    class Meta:
        verbose_name = verbose_name_plural = "registration settings"

    def __str__(self):
        return "Registration settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Section(models.Model):
    """One offering of a course in a term, taught in person, on Zoom, or both."""

    class Delivery(models.TextChoices):
        IN_PERSON = "in_person", "In person"
        ZOOM = "zoom", "Zoom"
        BOTH = "both", "In person and Zoom"

    course = models.ForeignKey("academics.Course", on_delete=models.PROTECT, related_name="sections")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="sections")
    section_code = models.CharField(max_length=5, default="A", help_text="A, B, ... when a course runs more than once a term.")
    instructor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sections_taught", limit_choices_to={"groups__name": INSTRUCTOR},
    )
    delivery = models.CharField(max_length=10, choices=Delivery.choices, default=Delivery.BOTH)
    meeting_days = models.CharField(max_length=50, blank=True, help_text="e.g. Tuesday")
    meeting_time = models.CharField(max_length=50, blank=True, help_text="e.g. 7:00-9:30 PM")
    room = models.CharField(max_length=50, blank=True)
    zoom_url = models.URLField(blank=True, verbose_name="Zoom link", help_text="Shown only to registered students and staff.")
    zoom_meeting_id = models.CharField(max_length=30, blank=True)
    zoom_passcode = models.CharField(max_length=30, blank=True)
    capacity = models.PositiveIntegerField(null=True, blank=True, help_text="Leave blank for no limit.")
    allow_audit = models.BooleanField(default=True, help_text="Untick for labs and courses that may not be audited.")
    is_cancelled = models.BooleanField(default=False, editable=False)
    cancelled_on = models.DateField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["term", "course__subject", "course__number", "section_code"]
        constraints = [
            models.UniqueConstraint(fields=["course", "term", "section_code"], name="unique_section_per_term"),
        ]

    def __str__(self):
        return f"{self.course.code}-{self.section_code} {self.course.title} ({self.term})"

    @property
    def seats_taken(self):
        return self.registrations.filter(status__in=Registration.HOLDS_A_SEAT).count()

    @property
    def seats_left(self):
        if self.capacity is None:
            return None
        return max(self.capacity - self.seats_taken, 0)


class Registration(models.Model):
    """A student's place in one section."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for advisor approval"
        REGISTERED = "registered", "Registered"
        DENIED = "denied", "Not approved by advisor"
        DROPPED = "dropped", "Dropped (no record)"
        WITHDRAWN = "withdrawn", "Withdrawn (WP/WF/F on record)"
        CANCELLED = "cancelled", "Cancelled"

    HOLDS_A_SEAT = (Status.PENDING, Status.REGISTERED)
    # Kept on the permanent record (a later phase builds transcripts from these).
    ON_RECORD = (Status.REGISTERED, Status.WITHDRAWN)

    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="registrations")
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="registrations")
    credits = models.PositiveIntegerField()
    is_audit = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    grade = models.CharField(max_length=2, choices=grades.CHOICES, blank=True)
    is_retake = models.BooleanField(default=False, editable=False)

    requested_on = models.DateField(
        default=timezone.localdate,
        help_text="Date the student registered. The refund clock and the late fee are counted from this date.",
    )
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    advisor_note = models.CharField(max_length=255, blank=True)

    drop_requested_on = models.DateField(null=True, blank=True)
    drop_reason = models.CharField(max_length=255, blank=True)
    drop_decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    drop_decided_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["section__term", "section__course__subject", "section__course__number"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "section"], condition=models.Q(status__in=["pending", "registered"]),
                name="one_live_registration_per_section",
                violation_error_message="This student is already registered in this section.",
            )
        ]
        permissions = [
            ("approve_registration", "Can approve advisees' registrations"),
            ("approve_any_registration", "Can approve any student's registration"),
            ("decide_drop", "Can approve drops and withdrawals"),
        ]

    def __str__(self):
        return f"{self.student} in {self.section}"

    def clean(self):
        course = self.section.course if self.section_id else None
        if course and not (course.min_credits <= self.credits <= course.max_credits):
            raise ValidationError({"credits": f"{course.code} is {course.credits_display} credits."})

    @property
    def term(self):
        return self.section.term

    @property
    def course(self):
        return self.section.course

    @property
    def drop_pending(self):
        return self.status == self.Status.REGISTERED and self.drop_requested_on is not None


class Hold(models.Model):
    """A hold on a student's account. Past-due balances are checked automatically and need no hold here."""

    class Kind(models.TextChoices):
        FINANCIAL = "financial", "Financial"
        ACADEMIC = "academic", "Academic (probation, dismissal review...)"
        ADMINISTRATIVE = "administrative", "Administrative (missing documents...)"

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="holds")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    reason = models.CharField(max_length=255)
    blocks_registration = models.BooleanField(default=True)
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    placed_on = models.DateField(default=timezone.localdate)
    released_on = models.DateField(null=True, blank=True, help_text="Fill in to release the hold.")

    class Meta:
        ordering = ["-placed_on"]

    def __str__(self):
        return f"{self.get_kind_display()} hold on {self.student}: {self.reason}"

    @property
    def is_active(self):
        return self.released_on is None


class Override(models.Model):
    """The Dean's permission to skip one registration rule for one student."""

    class Kind(models.TextChoices):
        PREREQUISITE = "prerequisite", "Prerequisite not met"
        LOAD = "load", "More credits than the term maximum"
        RETAKE = "retake", "Retake limit"
        LATE_REGISTRATION = "late_registration", "Registration after week 1"
        HOLD = "hold", "Register despite a hold or past-due balance"
        CAPACITY = "capacity", "Section is full"

    student = models.ForeignKey("students.Student", on_delete=models.CASCADE, related_name="overrides")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    course = models.ForeignKey(
        "academics.Course", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
        help_text="Blank = any course (for load, late registration and hold overrides).",
    )
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
                             help_text="Blank = any term.")
    reason = models.CharField(max_length=255)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    granted_on = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ["-granted_on"]

    def __str__(self):
        what = f" for {self.course.code}" if self.course else ""
        return f"{self.get_kind_display()}{what}: {self.student}"
