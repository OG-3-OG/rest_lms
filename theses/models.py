"""
Master's thesis and Doctor of Ministry dissertation tracking.

Each program with a final project (Program.final_project) gets one FinalProject per
student enrollment. The project moves through Stages (title, draft, final...), which
staff edit on screen. The student hands in work for the current stage; the Administrator
approves it or returns it with comments. Approving the last stage records the approval
date on the enrollment, which the graduation check (records/services.py) waits for.

Catalog: the Master's thesis is due February 1; the Administrator approves the title,
the draft and the final copy; there is no committee.
"""

import os
import uuid
from datetime import date

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models


class Kind(models.TextChoices):
    THESIS = "thesis", "Master's thesis"
    DISSERTATION = "dissertation", "Doctor of Ministry dissertation"


class ThesisSettings(models.Model):
    """One row of thesis and dissertation rules, edited in the staff screens. Use ThesisSettings.load()."""

    due_month = models.PositiveSmallIntegerField(default=2, help_text="Month the final copy is due (catalog: February).")
    due_day = models.PositiveSmallIntegerField(default=1, help_text="Day of that month (catalog: the 1st).")
    thesis_months = models.PositiveSmallIntegerField(
        default=12, help_text="A new Master's thesis is due on the first due date at least this many months after the "
                              "student starts the program. Staff can change any student's due date.",
    )
    dissertation_months = models.PositiveSmallIntegerField(
        default=24, help_text="The same for a Doctor of Ministry dissertation.",
    )
    max_upload_mb = models.PositiveIntegerField(default=25, help_text="Largest file a student may hand in.")

    class Meta:
        verbose_name = verbose_name_plural = "thesis settings"

    def __str__(self):
        return "Thesis and dissertation settings"

    def clean(self):
        if not 1 <= self.due_month <= 12:
            raise ValidationError({"due_month": "Enter a month from 1 to 12."})
        try:
            date(2027, self.due_month, self.due_day)
        except ValueError:
            raise ValidationError({"due_day": "That day doesn't exist in that month."})

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Stage(models.Model):
    """One step of a thesis or dissertation. The last active stage is the final approval."""

    kind = models.CharField(max_length=20, choices=Kind.choices)
    order = models.PositiveSmallIntegerField(help_text="Stages run in this order (1, 2, 3...).")
    name = models.CharField(max_length=100)
    instructions = models.TextField(blank=True, help_text="Shown to the student for this stage.")
    days_before_due = models.PositiveIntegerField(
        default=0, help_text="This stage is due this many days before the final due date (0 = on the final due date).",
    )
    asks_for_title = models.BooleanField(
        default=False, help_text="The student proposes the title at this stage; approving it sets the title.",
    )
    needs_file = models.BooleanField(default=True, help_text="The student must upload a file at this stage.")
    is_active = models.BooleanField(default=True, help_text="Untick to drop this stage for projects not yet past it.")

    class Meta:
        ordering = ["kind", "order"]
        constraints = [models.UniqueConstraint(fields=["kind", "order"], name="unique_stage_order")]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.order}. {self.name}"


class FinalProject(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        APPROVED = "approved", "Approved"
        WITHDRAWN = "withdrawn", "Withdrawn"

    enrollment = models.OneToOneField("students.ProgramEnrollment", on_delete=models.CASCADE, related_name="thesis")
    kind = models.CharField(max_length=20, choices=Kind.choices, editable=False)
    title = models.CharField(max_length=300, blank=True, help_text="Set when the title is approved; staff may edit it.")
    due_date = models.DateField(help_text="When the final copy is due. Each stage's due date counts back from it.")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    approved_on = models.DateField(null=True, blank=True, editable=False)
    notes = models.TextField(blank=True, help_text="Staff-only notes.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date", "enrollment__student__user__last_name"]
        permissions = [
            ("approve_final_project", "Can approve or return thesis and dissertation work"),
            ("view_any_final_project", "Can see every thesis and dissertation"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.enrollment.student}"

    @property
    def student(self):
        return self.enrollment.student

    def stages(self):
        return list(Stage.objects.filter(kind=self.kind, is_active=True).order_by("order"))


def upload_thesis(instance, filename):
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"theses/{instance.project_id}/{uuid.uuid4().hex}{ext}"


THESIS_FILE_TYPES = ["pdf", "doc", "docx", "odt", "rtf", "txt"]


class Submission(models.Model):
    """Work handed in for one stage. Kept forever, approved or not."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for review"
        APPROVED = "approved", "Approved"
        RETURNED = "returned", "Returned for changes"

    project = models.ForeignKey(FinalProject, on_delete=models.CASCADE, related_name="submissions")
    stage = models.ForeignKey(Stage, on_delete=models.PROTECT, related_name="submissions")
    proposed_title = models.CharField(max_length=300, blank=True)
    file = models.FileField(upload_to=upload_thesis, blank=True, validators=[FileExtensionValidator(THESIS_FILE_TYPES)])
    file_name = models.CharField(max_length=255, blank=True)
    note = models.TextField(blank=True, help_text="Note from the student.")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    feedback = models.TextField(blank=True, help_text="Comments for the student.")

    class Meta:
        ordering = ["-submitted_at", "-id"]

    def __str__(self):
        return f"{self.project} - {self.stage.name} ({self.get_status_display()})"
