"""
Teaching tools: course pages, syllabi, materials, announcements, assignments and
submissions, the gradebook, attendance and final grades.

Every rule (how the course percent is worked out, the letter-grade scale, when
an attendance flag is raised, who may change a grade) lives in teaching/services.py.
The numbers those rules use are in TeachingSettings, which staff edit on screen.
"""

import os
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from academics import grades

ALLOWED_FILE_TYPES = [
    "pdf", "doc", "docx", "odt", "rtf", "txt", "md",
    "ppt", "pptx", "odp", "xls", "xlsx", "ods", "csv",
    "jpg", "jpeg", "png", "gif", "mp3", "m4a", "mp4", "zip",
]
file_types = FileExtensionValidator(ALLOWED_FILE_TYPES)


def validate_file_size(upload):
    limit_mb = TeachingSettings.load().max_upload_mb
    if upload.size > limit_mb * 1024 * 1024:
        raise ValidationError(f"Files can be at most {limit_mb} MB.")


def _stored_name(section_id, folder, filename):
    """Store each file under a random name so web addresses can't be guessed. The original name is kept separately."""
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"sections/{section_id}/{folder}/{uuid.uuid4().hex}{ext}"


def upload_syllabus(instance, filename):
    return _stored_name(instance.section_id, "syllabus", filename)


def upload_material(instance, filename):
    return _stored_name(instance.section_id, "materials", filename)


def upload_assignment(instance, filename):
    return _stored_name(instance.section_id, "assignments", filename)


def upload_submission(instance, filename):
    return _stored_name(instance.assignment.section_id, "submissions", filename)


class TeachingSettings(models.Model):
    """One row of teaching rules, edited in the staff screens. Use TeachingSettings.load()."""

    # Letter-grade scale from the catalog: A 90, B 80, C 70, D 65, F below. Percents round to the nearest whole number.
    a_min = models.PositiveSmallIntegerField(default=90, verbose_name="lowest A (%)")
    b_min = models.PositiveSmallIntegerField(default=80, verbose_name="lowest B (%)")
    c_min = models.PositiveSmallIntegerField(default=70, verbose_name="lowest C (%)")
    d_min = models.PositiveSmallIntegerField(default=65, verbose_name="lowest D (%)")

    absence_flag_at = models.PositiveSmallIntegerField(
        default=4,
        help_text="Raise a flag for the instructor and the Dean when a student reaches this many absences. "
                  "(Catalog: more than 3 absences may cost the credit. Losing credit is decided by a person.)",
    )
    excused_absences_count = models.BooleanField(
        default=False, help_text="Count excused absences toward the flag.",
    )
    late_counts_as_present = models.BooleanField(
        default=True, help_text="A student marked late counts as present (not absent).",
    )
    accept_late_submissions = models.BooleanField(
        default=True,
        help_text="Students may still hand in work after the due date (it is marked late). "
                  "Each assignment can also close submissions on its own.",
    )
    instructors_can_change_submitted_grades = models.BooleanField(
        default=False,
        help_text="If off, once final grades are submitted only the Dean or Administrator can change one (with a reason).",
    )
    max_upload_mb = models.PositiveSmallIntegerField(default=25, help_text="Largest file anyone can upload.")

    class Meta:
        verbose_name = verbose_name_plural = "teaching settings"
        permissions = [
            ("manage_any_section", "Can manage every section's course page, gradebook and attendance"),
            ("change_final_grade", "Can change a final grade after it is submitted"),
            ("view_attendance_flags", "Can see attendance flags for every section"),
        ]

    def __str__(self):
        return "Teaching settings"

    def clean(self):
        if not (100 >= self.a_min > self.b_min > self.c_min > self.d_min > 0):
            raise ValidationError("The grade scale must go down: A > B > C > D > 0.")

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class CoursePage(models.Model):
    """The instructor's welcome text and syllabus for one section."""

    section = models.OneToOneField("registration.Section", on_delete=models.CASCADE, related_name="page")
    welcome = models.TextField(blank=True, help_text="Shown at the top of the course page.")
    syllabus = models.TextField(blank=True, help_text="Type or paste the syllabus here, or upload a file below (or both).")
    syllabus_file = models.FileField(upload_to=upload_syllabus, blank=True, validators=[file_types, validate_file_size])
    syllabus_file_name = models.CharField(max_length=255, blank=True, editable=False)
    office_hours = models.CharField(max_length=200, blank=True)
    contact = models.CharField(max_length=200, blank=True, help_text="How students should reach you (email, phone).")

    # Filled in from the master course (masters app). Any of them can be locked by the master.
    description = models.TextField(blank=True, verbose_name="course description")
    objectives = models.TextField(blank=True, verbose_name="course objectives")
    required_texts = models.TextField(blank=True, verbose_name="required texts")
    policies = models.TextField(blank=True, verbose_name="course policies")
    locked_fields = models.JSONField(
        default=list, blank=True,
        help_text="Parts the instructor may not change, copied from the master course "
                  "(any of: description, objectives, required_texts, policies, syllabus, grading).",
    )
    master = models.ForeignKey("masters.MasterCourse", on_delete=models.SET_NULL, null=True, blank=True,
                               related_name="section_pages", editable=False)
    copied_from_master_at = models.DateTimeField(null=True, blank=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Course page for {self.section}"

    def is_locked(self, part):
        return part in (self.locked_fields or [])


class Announcement(models.Model):
    section = models.ForeignKey("registration.Section", on_delete=models.CASCADE, related_name="announcements")
    title = models.CharField(max_length=200)
    body = models.TextField()
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    posted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-posted_at"]

    def __str__(self):
        return self.title


class Material(models.Model):
    """A reading, handout, slide deck, recording or link posted to the course page."""

    section = models.ForeignKey("registration.Section", on_delete=models.CASCADE, related_name="materials")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    week = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(12)],
        help_text="Week of the term (1-12). Leave blank for the whole course.",
    )
    file = models.FileField(upload_to=upload_material, blank=True, validators=[file_types, validate_file_size])
    file_name = models.CharField(max_length=255, blank=True, editable=False)
    link = models.URLField(blank=True, help_text="A web address (e.g. a Zoom recording or an article).")
    is_visible = models.BooleanField(default=True, help_text="Untick to hide it from students for now.")
    is_locked = models.BooleanField(
        default=False, editable=False,
        help_text="Required by the master course: the instructor can hide or show it but not change or remove it.",
    )
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    posted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = [models.F("week").asc(nulls_first=True), "posted_at"]

    def __str__(self):
        return self.title

    def clean(self):
        if not self.file and not self.link and not self.description:
            raise ValidationError("Add a file, a link or a description.")


class GradeCategory(models.Model):
    """
    An optional group of assignments with a weight, e.g. Papers 40%, Exams 40%, Participation 20%.
    A section with no categories grades by total points.
    """

    section = models.ForeignKey("registration.Section", on_delete=models.CASCADE, related_name="grade_categories")
    name = models.CharField(max_length=100)
    weight = models.DecimalField(
        max_digits=5, decimal_places=2, validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Percent of the course grade. The weights of a section should add up to 100.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "grade categories"
        constraints = [models.UniqueConstraint(fields=["section", "name"], name="unique_category_name_per_section")]

    def __str__(self):
        return f"{self.name} ({self.weight:g}%)"


class Assignment(models.Model):
    section = models.ForeignKey("registration.Section", on_delete=models.CASCADE, related_name="assignments")
    category = models.ForeignKey(GradeCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="assignments")
    title = models.CharField(max_length=200)
    instructions = models.TextField(blank=True)
    file = models.FileField(upload_to=upload_assignment, blank=True, validators=[file_types, validate_file_size],
                            help_text="Optional handout for the assignment.")
    file_name = models.CharField(max_length=255, blank=True, editable=False)
    points = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("100"),
                                 validators=[MinValueValidator(Decimal("0.01"))])
    due_at = models.DateTimeField(null=True, blank=True)
    accepts_submissions = models.BooleanField(
        default=True, help_text="Students upload or type their work here. Untick for in-class work you only score.",
    )
    closes_at_due_date = models.BooleanField(default=False, help_text="Refuse submissions after the due date.")
    is_final_exam = models.BooleanField(
        default=False, help_text="A student with a financial hold cannot open or submit a final exam.",
    )
    is_published = models.BooleanField(default=True, help_text="Untick to hide it from students while you prepare it.")
    is_locked = models.BooleanField(
        default=False, editable=False,
        help_text="Required by the master course: the instructor can set the due date and when students see it, "
                  "but not change the work, points or category, or remove it.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [models.F("due_at").asc(nulls_last=True), "created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        if self.category_id and self.section_id and self.category.section_id != self.section_id:
            raise ValidationError({"category": "Choose a category from this section."})

    @property
    def is_past_due(self):
        return self.due_at is not None and timezone.now() > self.due_at


class Submission(models.Model):
    """
    One student's work on one assignment, and the instructor's score.
    A row can hold only a score (for in-class work) or only an upload (not yet graded).
    Resubmitting before the deadline replaces the earlier upload.
    """

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    registration = models.ForeignKey("registration.Registration", on_delete=models.CASCADE, related_name="submissions")
    text = models.TextField(blank=True)
    file = models.FileField(upload_to=upload_submission, blank=True, validators=[file_types, validate_file_size])
    file_name = models.CharField(max_length=255, blank=True, editable=False)
    submitted_at = models.DateTimeField(null=True, blank=True)
    is_late = models.BooleanField(default=False)

    score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                validators=[MinValueValidator(Decimal("0"))])
    is_excused = models.BooleanField(default=False, help_text="Leave this assignment out of the student's grade.")
    feedback = models.TextField(blank=True)
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["assignment", "registration"], name="one_submission_per_student")]

    def __str__(self):
        return f"{self.registration.student} - {self.assignment}"

    @property
    def is_submitted(self):
        return self.submitted_at is not None

    @property
    def is_graded(self):
        return self.score is not None or self.is_excused


class ClassSession(models.Model):
    """One class meeting, for attendance."""

    section = models.ForeignKey("registration.Section", on_delete=models.CASCADE, related_name="class_sessions")
    date = models.DateField()
    topic = models.CharField(max_length=200, blank=True)
    recording_link = models.URLField(blank=True, help_text="Zoom recording, if any.")

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["section", "date"], name="one_session_per_day")]

    def __str__(self):
        return f"{self.section.course.code} {self.date:%b %-d}"

    @property
    def is_taken(self):
        return self.attendance.exists()


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Present"
        ZOOM = "zoom", "Present on Zoom"
        LATE = "late", "Late"
        EXCUSED = "excused", "Excused absence"
        ABSENT = "absent", "Absent"

    session = models.ForeignKey(ClassSession, on_delete=models.CASCADE, related_name="attendance")
    registration = models.ForeignKey("registration.Registration", on_delete=models.CASCADE, related_name="attendance")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PRESENT)
    note = models.CharField(max_length=200, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    recorded_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "attendance"
        constraints = [models.UniqueConstraint(fields=["session", "registration"], name="one_mark_per_session")]

    def __str__(self):
        return f"{self.registration.student} {self.session}: {self.get_status_display()}"


class AttendanceFlag(models.Model):
    """Raised when a student reaches the absence limit. The instructor and the Dean decide what happens."""

    class Outcome(models.TextChoices):
        OPEN = "open", "Open"
        NO_ACTION = "no_action", "Reviewed, no action"
        WARNED = "warned", "Student warned"
        CREDIT_LOST = "credit_lost", "Credit lost (grade or withdrawal handled separately)"

    registration = models.OneToOneField("registration.Registration", on_delete=models.CASCADE, related_name="attendance_flag")
    absences = models.PositiveSmallIntegerField()
    raised_on = models.DateField(default=timezone.localdate)
    outcome = models.CharField(max_length=12, choices=Outcome.choices, default=Outcome.OPEN)
    note = models.CharField(max_length=255, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["outcome", "-raised_on"]

    def __str__(self):
        return f"{self.registration.student}: {self.absences} absences in {self.registration.course.code}"


class FinalGradeSubmission(models.Model):
    """The instructor submitted final grades for a section. After this, changes need the Dean (by default)."""

    section = models.OneToOneField("registration.Section", on_delete=models.CASCADE, related_name="final_grades")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    submitted_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Final grades for {self.section}"


class GradeChange(models.Model):
    """Every final grade given or changed, with who and when. Never edited or deleted."""

    registration = models.ForeignKey("registration.Registration", on_delete=models.CASCADE, related_name="grade_changes")
    old_grade = models.CharField(max_length=2, choices=grades.CHOICES, blank=True)
    new_grade = models.CharField(max_length=2, choices=grades.CHOICES, blank=True)
    percent = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Course percent when the grade was given.")
    reason = models.CharField(max_length=255, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    changed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-changed_at"]

    def __str__(self):
        return f"{self.registration}: {self.old_grade or '-'} -> {self.new_grade or '-'}"


class Incomplete(models.Model):
    """
    An I grade. It turns into the earned grade after the deadline (2 weeks after the term ends)
    unless the Dean extends it in writing, for up to 1 year. If an extension runs out, it stays I
    and the course must be retaken. `python manage.py process_incompletes` applies these rules daily.
    """

    registration = models.OneToOneField("registration.Registration", on_delete=models.CASCADE, related_name="incomplete")
    earned_grade = models.CharField(
        max_length=1, choices=[(g, g) for g in (grades.A, grades.B, grades.C, grades.D, grades.F)],
        help_text="The grade the student has earned so far. It becomes the final grade if the work isn't finished.",
    )
    deadline = models.DateField(help_text="Worked out from the term: 2 weeks after it ends.")
    extended_until = models.DateField(null=True, blank=True, help_text="Set by the Dean, at most 1 year after the term ends.")
    extension_reason = models.CharField(max_length=255, blank=True)
    extended_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    resolved_on = models.DateField(null=True, blank=True)
    resolution = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return f"Incomplete: {self.registration}"

    @property
    def current_deadline(self):
        return self.extended_until or self.deadline
