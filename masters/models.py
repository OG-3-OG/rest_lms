"""
Master courses: the school's official version of each catalog course.

The Administrator builds one master per course (syllabus, objectives, texts,
materials, grade weights, assignments). Students never see a master. When a
section is set up for a term that hasn't started, the master is copied into
that section's course page; the instructor then edits the copy, and nothing
they do changes the master. Changes to a master reach sections set up later,
never sections already running (see masters/services.py).

Each master says which parts are locked: a locked part is copied into the
section and the instructor can't change it. The Dean and Administrator can.
"""

import os
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from academics import policy
from teaching.models import file_types, validate_file_size


def _stored_name(master_id, folder, filename):
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"masters/{master_id}/{folder}/{uuid.uuid4().hex}{ext}"


def upload_master_syllabus(instance, filename):
    return _stored_name(f"course-{instance.course_id}", "syllabus", filename)


def upload_master_material(instance, filename):
    return _stored_name(instance.master_id, "materials", filename)


def upload_master_assignment(instance, filename):
    return _stored_name(instance.master_id, "assignments", filename)


WEEK = [MinValueValidator(1), MaxValueValidator(policy.TERM_LENGTH_WEEKS)]

# Course page parts a master can lock, with the label shown on screen.
LOCKABLE_PARTS = {
    "description": "Course description",
    "objectives": "Course objectives",
    "required_texts": "Required texts",
    "policies": "Course policies",
    "syllabus": "Syllabus text and file",
    "grading": "Grade categories and weights",
}


class MasterCourse(models.Model):
    course = models.OneToOneField("academics.Course", on_delete=models.PROTECT, related_name="master")

    welcome = models.TextField(blank=True, help_text="Starting welcome text for the course page. Instructors usually rewrite it.")
    description = models.TextField(blank=True, verbose_name="course description",
                                   help_text="Leave blank to use the catalog description.")
    objectives = models.TextField(blank=True, verbose_name="course objectives", help_text="One per line.")
    required_texts = models.TextField(blank=True, verbose_name="required texts", help_text="One book per line.")
    policies = models.TextField(blank=True, verbose_name="course policies",
                                help_text="Attendance, late work, academic honesty, and so on.")
    syllabus = models.TextField(blank=True, verbose_name="syllabus text",
                                help_text="The full syllabus. Imported syllabi land here.")
    syllabus_file = models.FileField(upload_to=upload_master_syllabus, blank=True,
                                     validators=[file_types, validate_file_size])
    syllabus_file_name = models.CharField(max_length=255, blank=True, editable=False)

    # What instructors may not change in their copy. Defaults: the school's standards are locked,
    # the syllabus text (schedule, dates) is the instructor's to adjust.
    lock_description = models.BooleanField(default=True, verbose_name="lock the course description")
    lock_objectives = models.BooleanField(default=True, verbose_name="lock the course objectives")
    lock_required_texts = models.BooleanField(default=True, verbose_name="lock the required texts")
    lock_policies = models.BooleanField(default=True, verbose_name="lock the course policies")
    lock_syllabus = models.BooleanField(default=False, verbose_name="lock the syllabus text and file")
    lock_grading = models.BooleanField(default=True, verbose_name="lock the grade categories and weights")

    is_ready = models.BooleanField(
        default=False, verbose_name="ready to use",
        help_text="Only a ready master is copied into new sections. Leave unticked while you build it.",
    )
    imported_from = models.CharField(max_length=255, blank=True, editable=False,
                                     help_text="The syllabus file this master was imported from, if any.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="+", editable=False)

    class Meta:
        ordering = ["course__subject", "course__number"]
        permissions = [
            ("override_master_locks", "Can change parts of a section that its master course locked"),
        ]

    def __str__(self):
        return f"Master: {self.course.code} {self.course.title}"

    @property
    def locked_parts(self):
        return [part for part in LOCKABLE_PARTS if getattr(self, f"lock_{part}")]

    @property
    def description_or_catalog(self):
        return self.description or self.course.description


class MasterGradeCategory(models.Model):
    master = models.ForeignKey(MasterCourse, on_delete=models.CASCADE, related_name="grade_categories")
    name = models.CharField(max_length=100)
    weight = models.DecimalField(
        max_digits=5, decimal_places=2, validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Percent of the course grade. The weights should add up to 100.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "master grade categories"
        constraints = [models.UniqueConstraint(fields=["master", "name"], name="unique_master_category_name")]

    def __str__(self):
        return f"{self.name} ({self.weight:g}%)"


class MasterMaterial(models.Model):
    master = models.ForeignKey(MasterCourse, on_delete=models.CASCADE, related_name="materials")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    week = models.PositiveSmallIntegerField(null=True, blank=True, validators=WEEK,
                                            help_text="Week of the term (1-12). Leave blank for the whole course.")
    file = models.FileField(upload_to=upload_master_material, blank=True, validators=[file_types, validate_file_size])
    file_name = models.CharField(max_length=255, blank=True, editable=False)
    link = models.URLField(blank=True)
    is_locked = models.BooleanField(
        default=False, verbose_name="required (locked)",
        help_text="Instructors can't change or remove it in their copy.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [models.F("week").asc(nulls_first=True), "created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        if not self.file and not self.link and not self.description:
            raise ValidationError("Add a file, a link or a description.")


class MasterAssignment(models.Model):
    master = models.ForeignKey(MasterCourse, on_delete=models.CASCADE, related_name="assignments")
    category = models.ForeignKey(MasterGradeCategory, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="assignments")
    title = models.CharField(max_length=200)
    instructions = models.TextField(blank=True)
    file = models.FileField(upload_to=upload_master_assignment, blank=True, validators=[file_types, validate_file_size],
                            help_text="Optional handout.")
    file_name = models.CharField(max_length=255, blank=True, editable=False)
    points = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("100"),
                                 validators=[MinValueValidator(Decimal("0.01"))])
    due_week = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=WEEK,
        help_text="Week of the term it is due (1-12). In each section it becomes 11:59 PM on that week's class day. "
                  "Leave blank to let the instructor set it.",
    )
    accepts_submissions = models.BooleanField(default=True, help_text="Students upload or type their work.")
    closes_at_due_date = models.BooleanField(default=False, help_text="Refuse submissions after the due date.")
    is_final_exam = models.BooleanField(default=False, help_text="Closed to students with a financial hold.")
    is_locked = models.BooleanField(
        default=True, verbose_name="required (locked)",
        help_text="Instructors can set the due date and when students see it, but can't change the work, "
                  "points or category, or remove it.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [models.F("due_week").asc(nulls_last=True), "created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        if self.category_id and self.master_id and self.category.master_id != self.master_id:
            raise ValidationError({"category": "Choose a category from this master course."})
