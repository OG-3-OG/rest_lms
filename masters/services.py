"""
Rules for master courses.

- copy_master_to_section(): puts a copy of the master into one section's course page.
- Sections get their copy automatically when they are saved (created, or given an instructor)
  for a term that hasn't started yet, as long as the master is marked ready (see masters/signals.py).
- A section is copied once. Changing the master later never touches sections that already have
  their copy: the change reaches sections set up afterwards ("future terms only").
- copy_to_upcoming_sections(): fills in upcoming sections that were set up before the master was ready.
- copy_sections_forward(): sets up next term's sections from a past term's (same courses,
  instructors, days and times). Each new section then gets its master copy.
"""

import datetime as dt
import os

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from registration.models import Section
from teaching import services as teaching
from teaching.models import Assignment, CoursePage, GradeCategory, Material

from .models import MasterCourse

DUE_TIME = dt.time(23, 59)


class MasterError(Exception):
    pass


def can_edit_masters(user):
    return user.is_authenticated and user.has_perm("masters.change_mastercourse")


def can_view_master(user, master_or_course):
    """Master editors and the Dean see every master. Instructors see the masters of courses they teach."""
    if not user.is_authenticated:
        return False
    if user.has_perm("masters.view_mastercourse"):
        return True
    course_id = getattr(master_or_course, "course_id", None) or master_or_course.pk
    return Section.objects.filter(course_id=course_id, instructor=user).exists()


def can_override_locks(user):
    return user.is_authenticated and user.has_perm("masters.override_master_locks")


def _copy_file(field_file, original_name, target_instance, target_field):
    """Give the section its own copy of a master file, so deleting one never removes the other."""
    if not field_file:
        return
    with field_file.open("rb") as handle:
        data = handle.read()
    name = original_name or os.path.basename(field_file.name)
    getattr(target_instance, target_field).save(name, ContentFile(data), save=False)


def due_date_for_week(section, week):
    """11:59 PM (school time) on the section's class day in the given week, or None if the term has no dates yet."""
    term = section.term
    if not week or not term.first_class_date:
        return None
    start = term.first_class_date
    weekday = teaching.meeting_weekday(section)
    if weekday is not None:
        start += dt.timedelta(days=(weekday - start.weekday()) % 7)
    day = start + dt.timedelta(weeks=week - 1)
    if term.end_date and day > term.end_date:
        day = term.end_date
    return timezone.make_aware(dt.datetime.combine(day, DUE_TIME))


def has_started(section, today=None):
    first = section.term.first_class_date
    return first is not None and first <= (today or timezone.localdate())


def has_copy(section):
    return CoursePage.objects.filter(section=section, copied_from_master_at__isnull=False).exists()


@transaction.atomic
def copy_master_to_section(master, section, user=None):
    """Copy the master's text, locks, grade categories, materials and assignments into the section."""
    section = Section.objects.select_for_update().select_related("term").get(pk=section.pk)
    if master.course_id != section.course_id:
        raise MasterError("This master is for a different course.")
    if has_copy(section):
        raise MasterError(f"{section} already has its copy of the master course.")

    page, _ = CoursePage.objects.get_or_create(section=section)
    for part in ("welcome", "objectives", "required_texts", "policies", "syllabus"):
        value = getattr(master, part)
        if value and not getattr(page, part):     # never overwrite something the instructor already wrote
            setattr(page, part, value)
    if not page.description:
        page.description = master.description_or_catalog
    if master.syllabus_file and not page.syllabus_file:
        _copy_file(master.syllabus_file, master.syllabus_file_name, page, "syllabus_file")
        page.syllabus_file_name = master.syllabus_file_name
    page.locked_fields = master.locked_parts
    page.master = master
    page.copied_from_master_at = timezone.now()
    page.save()

    categories = {}
    for mc in master.grade_categories.all():
        category, _ = GradeCategory.objects.get_or_create(section=section, name=mc.name, defaults={"weight": mc.weight})
        if category.weight != mc.weight:
            category.weight = mc.weight
            category.save(update_fields=["weight"])
        categories[mc.pk] = category

    for mm in master.materials.all():
        material = Material(
            section=section, title=mm.title, description=mm.description, week=mm.week, link=mm.link,
            is_locked=mm.is_locked, posted_by=user, file_name=mm.file_name,
        )
        _copy_file(mm.file, mm.file_name, material, "file")
        material.save()

    for ma in master.assignments.select_related("category"):
        assignment = Assignment(
            section=section, category=categories.get(ma.category_id), title=ma.title, instructions=ma.instructions,
            points=ma.points, due_at=due_date_for_week(section, ma.due_week),
            accepts_submissions=ma.accepts_submissions, closes_at_due_date=ma.closes_at_due_date,
            is_final_exam=ma.is_final_exam, is_locked=ma.is_locked, file_name=ma.file_name,
        )
        _copy_file(ma.file, ma.file_name, assignment, "file")
        assignment.save()
    return page


def maybe_copy_on_save(section):
    """Called whenever a section is saved: copy a ready master into an upcoming section that has no copy yet."""
    if section.is_cancelled or has_started(section):
        return None
    master = MasterCourse.objects.filter(course_id=section.course_id, is_ready=True).first()
    if master is None or has_copy(section):
        return None
    return copy_master_to_section(master, section)


def upcoming_sections_without_copy(master):
    today = timezone.localdate()
    sections = (
        Section.objects.filter(course_id=master.course_id, is_cancelled=False)
        .exclude(term__first_class_date__lte=today)
        .exclude(page__copied_from_master_at__isnull=False)
        .select_related("term", "instructor")
    )
    return list(sections)


def copy_to_upcoming_sections(master, user=None):
    if not master.is_ready:
        raise MasterError("Mark the master course ready first.")
    sections = upcoming_sections_without_copy(master)
    for section in sections:
        copy_master_to_section(master, section, user)
    return sections


def sections_using(master):
    return (
        Section.objects.filter(page__master=master)
        .select_related("term", "instructor", "page")
        .order_by("-term__first_class_date", "section_code")
    )


@transaction.atomic
def copy_sections_forward(from_term, to_term, keep_instructors=True):
    """
    Set up to_term's sections from from_term's: same courses, section letters, delivery, days, times,
    rooms and limits (and instructors, unless keep_instructors is False). Cancelled sections and
    sections that already exist in to_term are skipped. Zoom links are not copied (each term gets new meetings).
    Returns (created, skipped) lists.
    """
    if from_term == to_term:
        raise MasterError("Choose two different terms.")
    if to_term.first_class_date and to_term.first_class_date <= timezone.localdate():
        raise MasterError(f"{to_term} has already started. Copy sections only into a term that hasn't begun.")
    created, skipped = [], []
    existing = set(to_term.sections.values_list("course_id", "section_code"))
    for old in from_term.sections.filter(is_cancelled=False).select_related("course"):
        if (old.course_id, old.section_code) in existing:
            skipped.append(old)
            continue
        new = Section.objects.create(
            course=old.course, term=to_term, section_code=old.section_code,
            instructor=old.instructor if keep_instructors else None,
            delivery=old.delivery, meeting_days=old.meeting_days, meeting_time=old.meeting_time, room=old.room,
            capacity=old.capacity, allow_audit=old.allow_audit,
        )
        created.append(new)
    return created, skipped

