"""
Student records. One record follows a student for life, from certificate
or associate through the Doctor of Ministry.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from accounts.roles import ADVISOR


class Student(models.Model):
    class Status(models.TextChoices):
        APPLICANT = "applicant", "Applicant"
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive (not enrolled this term)"
        GRADUATED = "graduated", "Graduated"
        WITHDRAWN = "withdrawn", "Withdrawn"
        DISMISSED = "dismissed", "Dismissed"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="student")
    student_number = models.CharField(
        max_length=20, unique=True, blank=True, help_text="Filled in automatically when the record is saved."
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.APPLICANT)
    advisor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="advisees", limit_choices_to={"groups__name": ADVISOR},
    )
    date_of_birth = models.DateField(null=True, blank=True)
    address = models.TextField(blank=True)
    applied_on = models.DateField(null=True, blank=True)
    admitted_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Staff-only notes.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__last_name", "user__first_name"]

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} ({self.student_number})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.student_number:
            # e.g. RLST00042. Based on the database id, so it never repeats.
            self.student_number = f"RLST{self.pk:05d}"
            super().save(update_fields=["student_number"])

    @property
    def has_final_project(self):
        """True if any of the student's programs has a thesis or dissertation (shows the Thesis link)."""
        return self.enrollments.exclude(program__final_project="").exclude(status="withdrawn").exists()

    @property
    def active_enrollments(self):
        return self.enrollments.filter(status=ProgramEnrollment.Status.ACTIVE)


class ProgramEnrollment(models.Model):
    """A student's enrollment in one program. Students may hold several over time (AA, then BA, then MA...)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        WITHDRAWN = "withdrawn", "Withdrawn"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="enrollments")
    program = models.ForeignKey("academics.Program", on_delete=models.PROTECT, related_name="enrollments")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    start_term = models.ForeignKey(
        "academics.Term", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    started_on = models.DateField(null=True, blank=True)
    completed_on = models.DateField(null=True, blank=True, help_text="Date the degree or certificate was conferred.")
    final_project_approved_on = models.DateField(
        null=True, blank=True, verbose_name="thesis/dissertation approved on",
        help_text="Master's and doctoral programs: the date the Administrator approved the final thesis or dissertation. "
                  "Graduation waits for it.",
    )
    honors = models.CharField(max_length=40, blank=True, help_text="Graduation honors, filled in when the degree is conferred.")
    conferred_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", editable=False,
    )

    class Meta:
        ordering = ["student", "started_on"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "program"],
                condition=models.Q(status="active"),
                name="one_active_enrollment_per_program",
                violation_error_message="This student is already actively enrolled in this program.",
            )
        ]

    def __str__(self):
        return f"{self.student} - {self.program} ({self.get_status_display()})"


class TransferCredit(models.Model):
    """
    Credit accepted from another school, or life-experience credit (grade S).
    Counts toward the student's total credits (which sets the tuition rate)
    and can meet prerequisites. Never counted in the RLST GPA.
    """

    class Source(models.TextChoices):
        TRANSFER = "transfer", "Transfer from another school"
        LIFE_EXPERIENCE = "life_experience", "Life experience (ministry)"

    class Level(models.TextChoices):
        UNDERGRADUATE = "undergraduate", "Undergraduate"
        GRADUATE = "graduate", "Graduate"

    class Grade(models.TextChoices):
        A = "A", "A"
        B = "B", "B"
        C = "C", "C"
        S = "S", "S (life experience / pass)"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="transfer_credits")
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.TRANSFER)
    institution = models.CharField(max_length=200, help_text='School name, or "Life experience".')
    description = models.CharField(max_length=200, blank=True, help_text="Course title at the other school.")
    course = models.ForeignKey(
        "academics.Course", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="The RLST course it counts as (blank = general elective credit; CLE 400/500/600 for life experience).",
    )
    level = models.CharField(
        max_length=20, choices=Level.choices, default=Level.UNDERGRADUATE,
        help_text="For credit with no matching RLST course: which elective pool it can fill in the degree audit.",
    )
    credits = models.PositiveIntegerField()
    grade = models.CharField(
        max_length=1, choices=Grade.choices, help_text="Only C or better transfers. Life-experience credit is always S.",
    )
    accepted_on = models.DateField()
    evaluated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    notes = models.CharField(max_length=255, blank=True, help_text="e.g. which transcript or ministry resume it came from.")

    class Meta:
        ordering = ["student", "accepted_on"]

    def clean(self):
        if self.source == self.Source.LIFE_EXPERIENCE and self.grade and self.grade != self.Grade.S:
            raise ValidationError({"grade": "Life-experience credit is recorded with grade S."})
        if self.course_id and self.course.is_graduate and self.level != self.Level.GRADUATE:
            self.level = self.Level.GRADUATE

    @property
    def is_life_experience(self):
        return self.source == self.Source.LIFE_EXPERIENCE

    def __str__(self):
        what = self.course.code if self.course else self.description or "credit"
        return f"{self.student}: {self.credits} cr {what} from {self.institution}"
