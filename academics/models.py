"""
Programs, courses, prerequisites and terms.

These tables describe what RLST offers. Student records live in the
`students` app.
"""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import models

from . import policy


class Program(models.Model):
    """A degree or certificate. RLST does not currently offer diplomas."""

    class Level(models.TextChoices):
        CERTIFICATE = "certificate", "Certificate"
        ASSOCIATE = "associate", "Associate degree"
        BACHELOR = "bachelor", "Bachelor's degree"
        MASTER = "master", "Master's degree"
        DOCTORATE = "doctorate", "Doctorate"

    class FinalProject(models.TextChoices):
        NONE = "", "None"
        THESIS = "thesis", "Thesis"
        DISSERTATION = "dissertation", "Dissertation"

    code = models.CharField(max_length=20, unique=True, help_text="Short code, e.g. BTH-BA")
    name = models.CharField(max_length=200)
    level = models.CharField(max_length=20, choices=Level.choices)
    description = models.TextField(blank=True)
    credits_required = models.PositiveIntegerField(
        help_text="Credits in this program's own curriculum (e.g. 72 for an associate, 36 for the master's)."
    )
    cumulative_credits_required = models.PositiveIntegerField(
        help_text="Total credits on the student's record when the program is finished (e.g. 180 for the master's)."
    )
    min_rlst_credits = models.PositiveIntegerField(
        help_text="Residency: credits that must be earned at RLST (30 for degrees, 9 for the School of Ministry certificate)."
    )
    accepts_transfer_credit = models.BooleanField(default=True)
    flat_tuition = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        help_text="Only for programs with one flat price (Chaplaincy: $3,000). Leave blank for per-credit tuition.",
    )
    final_project = models.CharField(max_length=20, choices=FinalProject.choices, blank=True)
    is_active = models.BooleanField(default=True, help_text="Untick to stop new enrollments.")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    @property
    def max_transfer_credits(self):
        if not self.accepts_transfer_credit:
            return 0
        return max(self.credits_required - self.min_rlst_credits, 0)


class Course(models.Model):
    subject = models.CharField(max_length=4, help_text="e.g. BTH, NTS, OTS")
    number = models.PositiveIntegerField(help_text="e.g. 1200")
    code = models.CharField(max_length=12, unique=True, editable=False, help_text="Filled in automatically, e.g. BTH 1200")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    min_credits = models.PositiveIntegerField(default=3)
    max_credits = models.PositiveIntegerField(
        default=3, help_text="Same as minimum unless the course has variable credit (e.g. Specialized Study 3-9)."
    )
    equivalent_courses = models.ManyToManyField(
        "self", blank=True, symmetrical=True,
        help_text="Courses that count as the same course; only one may be taken for credit (e.g. MTH 1001 = SSO 2100).",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["subject", "number"]
        constraints = [
            models.UniqueConstraint(fields=["subject", "number"], name="unique_course_subject_number"),
            models.CheckConstraint(condition=models.Q(max_credits__gte=models.F("min_credits")), name="course_credit_range_valid"),
        ]

    def __str__(self):
        return f"{self.code} {self.title}"

    def save(self, *args, **kwargs):
        self.subject = self.subject.strip().upper()
        self.code = f"{self.subject} {self.number}"
        super().save(*args, **kwargs)

    def clean(self):
        if self.min_credits > self.max_credits:
            raise ValidationError("Minimum credits cannot be more than maximum credits.")

    @property
    def is_variable_credit(self):
        return self.min_credits != self.max_credits

    @property
    def credits_display(self):
        return str(self.min_credits) if not self.is_variable_credit else f"{self.min_credits}-{self.max_credits}"

    @property
    def is_graduate(self):
        """5000+ courses, plus 3-digit 500/600 courses (CLE 500/600, chaplaincy RE 5xx/6xx)."""
        return self.number >= 5000 or 500 <= self.number < 1000


class Prerequisite(models.Model):
    """
    One prerequisite for a course. It is met by passing ANY ONE of the
    `satisfied_by` courses with a C or higher (the Dean can override).
    A course with two separate prerequisites has two rows.
    """

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="prerequisites")
    satisfied_by = models.ManyToManyField(Course, related_name="prerequisite_for")
    waived_for_programs = models.ManyToManyField(
        Program, blank=True, help_text="Students in these programs do not need this prerequisite."
    )
    notes = models.CharField(max_length=255, blank=True)

    def __str__(self):
        options = " or ".join(c.code for c in self.satisfied_by.all()) or "(none chosen)"
        return f"{self.course.code} requires {options}"


class ProgramRequirement(models.Model):
    """One line of a program's curriculum: a required course or an elective slot."""

    class Kind(models.TextChoices):
        COURSE = "course", "Required course"
        ELECTIVE = "elective", "Elective (any undergraduate course not already required)"
        NT_ELECTIVE = "nt_elective", "New Testament elective (NTS)"
        OT_ELECTIVE = "ot_elective", "Old Testament elective (OTS)"
        GRADUATE_ELECTIVE = "graduate_elective", "Graduate elective"

    program = models.ForeignKey(Program, on_delete=models.CASCADE, related_name="requirements")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.COURSE)
    course = models.ForeignKey(Course, on_delete=models.PROTECT, null=True, blank=True, related_name="program_requirements")
    year = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Year of study (1-4) for undergraduate programs.")
    min_credits = models.PositiveIntegerField(default=3)
    max_credits = models.PositiveIntegerField(default=3)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["program", "year", "sort_order", "id"]

    def __str__(self):
        what = self.course.code if self.course else self.get_kind_display()
        return f"{self.program.code}: {what}"

    def clean(self):
        if self.kind == self.Kind.COURSE and not self.course:
            raise ValidationError({"course": "Choose the required course."})
        if self.kind != self.Kind.COURSE and self.course:
            raise ValidationError({"course": "Leave the course blank for an elective slot."})
        if self.min_credits > self.max_credits:
            raise ValidationError("Minimum credits cannot be more than maximum credits.")


class Term(models.Model):
    """
    One 12-week term. The Dean enters the first class date; every other
    deadline is worked out from it (see academics/policy.py).
    """

    class Season(models.TextChoices):
        FALL = "fall", "Fall (September)"
        WINTER = "winter", "Winter (December)"
        SPRING = "spring", "Spring (late March)"
        SUMMER = "summer", "Summer (June)"

    season = models.CharField(max_length=10, choices=Season.choices)
    year = models.PositiveIntegerField(help_text="Calendar year the term starts in.")
    first_class_date = models.DateField(null=True, blank=True, help_text="Entered by the Dean each year.")
    registration_night = models.DateField(
        null=True, blank=True, help_text="Late registration fee applies to registrations after this date."
    )

    class Meta:
        ordering = ["-first_class_date", "-year"]
        constraints = [models.UniqueConstraint(fields=["season", "year"], name="unique_term_season_year")]

    def __str__(self):
        return f"{self.season.title()} {self.year}"  # e.g. "Fall 2026"

    def clean(self):
        if self.first_class_date and self.first_class_date.year not in (self.year, self.year + 1):
            raise ValidationError({"first_class_date": "This date doesn't match the term's year."})
        if self.registration_night and self.first_class_date and self.registration_night > self.first_class_date:
            raise ValidationError({"registration_night": "Registration night must be on or before the first class."})

    def _day(self, day_number):
        """Date of day N of the term (day 1 = first class date)."""
        if not self.first_class_date:
            return None
        return self.first_class_date + timedelta(days=day_number - 1)

    @property
    def end_date(self):
        return self._day(policy.TERM_LENGTH_WEEKS * 7)

    @property
    def drop_deadline(self):
        """Last day to drop with no record (end of week 1)."""
        return self._day(policy.DROP_WEEK * 7)

    @property
    def late_registration_deadline(self):
        """Registration closes after this day."""
        return self._day(policy.LATE_REGISTRATION_LAST_DAY)

    @property
    def withdraw_deadline(self):
        """Last day to withdraw with WP/WF (end of week 6). After this, F."""
        return self._day(policy.WITHDRAW_LAST_WEEK * 7)

    @property
    def midterm_week_start(self):
        return self._day((policy.MIDTERM_WEEK - 1) * 7 + 1)

    @property
    def incomplete_deadline(self):
        """An Incomplete turns into the earned grade after this day unless the Dean extends it."""
        return self.end_date + timedelta(days=policy.INCOMPLETE_GRACE_DAYS) if self.end_date else None

    def week_of(self, day):
        """Which week of the term a date falls in (1-12), or None if outside the term."""
        if not self.first_class_date or day < self.first_class_date or day > self.end_date:
            return None
        return (day - self.first_class_date).days // 7 + 1
