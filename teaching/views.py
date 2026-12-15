import csv
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from academics import grades
from academics.models import Term
from billing import services as billing
from registration.models import Registration, Section

from . import services
from .forms import (
    AnnouncementForm, AssignmentForm, ClassSessionForm, CoursePageForm, GradeCategoryForm, MaterialForm, SubmissionForm,
    ZoomForm,
)
from .models import (
    Announcement, Assignment, Attendance, AttendanceFlag, ClassSession, CoursePage, GradeCategory, Incomplete, Material,
    Submission, TeachingSettings,
)


# ---------------------------------------------------------------- helpers

def _section_for_teacher(request, pk):
    section = get_object_or_404(Section.objects.select_related("course", "term", "instructor"), pk=pk)
    if not services.can_teach(request.user, section):
        raise PermissionDenied("Only this section's instructor can do that.")
    return section


def _section_for_viewer(request, pk):
    """Returns (section, is_teacher, registration). Registered students and teaching staff only."""
    section = get_object_or_404(Section.objects.select_related("course", "term", "instructor"), pk=pk)
    if services.can_teach(request.user, section):
        return section, True, None
    registration = services.student_registration(request.user, section)
    if registration is None:
        raise PermissionDenied("This course page is for the students registered in it.")
    return section, False, registration


def _keep_file_name(instance, form, field, name_field):
    upload = form.cleaned_data.get(field)
    if upload and hasattr(upload, "name") and field in form.changed_data:
        setattr(instance, name_field, upload.name[:255])
    elif not upload:
        setattr(instance, name_field, "")


def _course_url(section, anchor=""):
    return reverse("teaching:course", args=[section.pk]) + (f"#{anchor}" if anchor else "")


# ---------------------------------------------------------------- course list and home

@login_required
def my_courses(request):
    """Students: courses they are registered in. Instructors: sections they teach. Dean/Administrator: any term."""
    user = request.user
    today = timezone.localdate()
    context = {"student_rows": [], "teaching": [], "all_sections": None}
    student = getattr(user, "student", None)
    if student:
        regs = student.registrations.filter(status=Registration.Status.REGISTERED).select_related(
            "section__course", "section__term", "section__instructor"
        ).order_by("-section__term__first_class_date")
        context["student_rows"] = [r for r in regs if not r.term.end_date or r.term.end_date >= today - timedelta(days=120)]
    context["teaching"] = Section.objects.filter(instructor=user, is_cancelled=False).select_related("course", "term").order_by(
        "-term__first_class_date", "course__code"
    )
    if user.has_perm("teaching.manage_any_section"):
        terms = list(Term.objects.filter(first_class_date__isnull=False).order_by("-first_class_date"))
        term = None
        if request.GET.get("term"):
            term = get_object_or_404(Term, pk=request.GET["term"])
        elif terms:
            term = next((t for t in reversed(terms) if t.end_date >= today), terms[0])
        context["terms"] = terms
        context["term"] = term
        context["all_sections"] = term.sections.filter(is_cancelled=False).select_related("course", "instructor") if term else []
    return render(request, "teaching/my_courses.html", context)


@login_required
def course_home(request, pk):
    section, is_teacher, registration = _section_for_viewer(request, pk)
    page = CoursePage.objects.filter(section=section).first()
    assignments = section.assignments.select_related("category")
    materials = section.materials.all()
    if not is_teacher:
        assignments = assignments.filter(is_published=True)
        materials = materials.filter(is_visible=True)
    context = {
        "section": section,
        "is_teacher": is_teacher,
        "registration": registration,
        "page": page,
        "announcements": section.announcements.select_related("posted_by")[:20],
        "materials": materials,
        "assignments": assignments,
        "today": timezone.localdate(),
        "grades_submitted": services.grades_are_submitted(section),
    }
    if is_teacher:
        from masters.models import MasterCourse
        master = MasterCourse.objects.filter(course_id=section.course_id).first()
        context["master"] = master
        context["can_take_master"] = bool(master and master.is_ready and not (page and page.copied_from_master_at))
        context["locked"] = services.locked_parts(request.user, page)
    if registration:
        subs = {s.assignment_id: s for s in registration.submissions.all()}
        context["assignment_rows"] = [(a, subs.get(a.id)) for a in assignments]
        context["course_grade"] = services.course_grade(registration, list(assignments), subs)
        context["final_grade_visible"] = services.final_grade_visible_to_student(registration)
        context["financial_hold"] = billing.has_financial_hold(registration.student)
        context["absences"] = services.absence_count(registration)
    else:
        context["assignment_rows"] = [(a, None) for a in assignments]
        context["roster_count"] = len(services.roster(section))
        context["open_flags"] = AttendanceFlag.objects.filter(
            registration__section=section, outcome=AttendanceFlag.Outcome.OPEN
        ).count()
    return render(request, "teaching/course_home.html", context)


@login_required
def edit_page(request, pk):
    """The instructor edits the welcome text, syllabus, office hours and Zoom link."""
    section = _section_for_teacher(request, pk)
    page, _ = CoursePage.objects.get_or_create(section=section)
    locked = services.locked_parts(request.user, page)
    if request.method == "POST":
        form = CoursePageForm(request.POST, request.FILES, instance=page, locked=locked)
        zoom = ZoomForm(request.POST, instance=section)
        if form.is_valid() and zoom.is_valid():
            page = form.save(commit=False)
            _keep_file_name(page, form, "syllabus_file", "syllabus_file_name")
            page.save()
            zoom.save()
            messages.success(request, "Course page saved.")
            return redirect(_course_url(section))
    else:
        form = CoursePageForm(instance=page, locked=locked)
        zoom = ZoomForm(instance=section)
    return render(request, "teaching/form.html", {
        "section": section, "forms": [form, zoom], "title": "Edit course page and syllabus", "multipart": True,
    })


# ---------------------------------------------------------------- announcements and materials

@login_required
def announcement_new(request, pk):
    section = _section_for_teacher(request, pk)
    form = AnnouncementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        announcement = form.save(commit=False)
        announcement.section = section
        announcement.posted_by = request.user
        announcement.save()
        messages.success(request, "Announcement posted.")
        return redirect(_course_url(section, "announcements"))
    return render(request, "teaching/form.html", {"section": section, "forms": [form], "title": "New announcement"})


@login_required
@require_POST
def announcement_delete(request, pk, item):
    section = _section_for_teacher(request, pk)
    get_object_or_404(Announcement, pk=item, section=section).delete()
    messages.success(request, "Announcement removed.")
    return redirect(_course_url(section, "announcements"))


@login_required
def material_edit(request, pk, item=None):
    section = _section_for_teacher(request, pk)
    material = get_object_or_404(Material, pk=item, section=section) if item else Material(section=section)
    locked = material.is_locked and not services.can_override_locks(request.user)
    if request.method == "POST":
        form = MaterialForm(request.POST, request.FILES, instance=material, locked=locked)
        if form.is_valid():
            material = form.save(commit=False)
            _keep_file_name(material, form, "file", "file_name")
            material.posted_by = material.posted_by or request.user
            material.save()
            messages.success(request, f"“{material.title}” saved.")
            return redirect(_course_url(section, "materials"))
    else:
        form = MaterialForm(instance=material, locked=locked)
    title = "Edit material" if item else "Add material"
    return render(request, "teaching/form.html", {"section": section, "forms": [form], "title": title, "multipart": True})


@login_required
@require_POST
def material_delete(request, pk, item):
    section = _section_for_teacher(request, pk)
    material = get_object_or_404(Material, pk=item, section=section)
    if material.is_locked and not services.can_override_locks(request.user):
        messages.error(request, "This material is required by the school's master course. You can hide it, but not remove it.")
        return redirect(_course_url(section, "materials"))
    if material.file:
        material.file.delete(save=False)
    material.delete()
    messages.success(request, "Material removed.")
    return redirect(_course_url(section, "materials"))


# ---------------------------------------------------------------- assignments

@login_required
def assignment_edit(request, pk, item=None):
    section = _section_for_teacher(request, pk)
    assignment = get_object_or_404(Assignment, pk=item, section=section) if item else Assignment(section=section)
    locked = assignment.is_locked and not services.can_override_locks(request.user)
    if request.method == "POST":
        form = AssignmentForm(request.POST, request.FILES, instance=assignment, section=section, locked=locked)
        if form.is_valid():
            assignment = form.save(commit=False)
            _keep_file_name(assignment, form, "file", "file_name")
            assignment.save()
            messages.success(request, f"“{assignment.title}” saved.")
            return redirect("teaching:assignment", section.pk, assignment.pk)
    else:
        form = AssignmentForm(instance=assignment, section=section, locked=locked)
    title = "Edit assignment" if item else "New assignment"
    return render(request, "teaching/form.html", {"section": section, "forms": [form], "title": title, "multipart": True})


@login_required
@require_POST
def assignment_delete(request, pk, item):
    section = _section_for_teacher(request, pk)
    assignment = get_object_or_404(Assignment, pk=item, section=section)
    if assignment.is_locked and not services.can_override_locks(request.user):
        messages.error(request, "This assignment is required by the school's master course. You can unpublish it, but not remove it.")
        return redirect("teaching:assignment", section.pk, assignment.pk)
    if assignment.submissions.exclude(submitted_at__isnull=True, score__isnull=True).exists():
        messages.error(request, "Students have handed in or been graded on this assignment. Unpublish it instead.")
        return redirect("teaching:assignment", section.pk, assignment.pk)
    assignment.delete()
    messages.success(request, "Assignment removed.")
    return redirect(_course_url(section, "assignments"))


def _parse_score(raw):
    raw = (raw or "").strip()
    if raw == "":
        return None
    try:
        return Decimal(raw)
    except InvalidOperation:
        raise services.TeachingError(f"“{raw}” is not a number.")


@login_required
def assignment_detail(request, pk, item):
    section, is_teacher, registration = _section_for_viewer(request, pk)
    assignment = get_object_or_404(Assignment, pk=item, section=section)
    if not is_teacher and not assignment.is_published:
        raise Http404
    hold = registration is not None and billing.has_financial_hold(registration.student)
    blocked = bool(registration and assignment.is_final_exam and hold)

    if request.method == "POST" and is_teacher:
        saved = 0
        try:
            for reg in services.roster(section):
                prefix = f"r{reg.id}-"
                if prefix + "score" not in request.POST:
                    continue
                services.record_score(
                    assignment, reg, request.user,
                    score=_parse_score(request.POST.get(prefix + "score")),
                    feedback=request.POST.get(prefix + "feedback", "").strip(),
                    excused=bool(request.POST.get(prefix + "excused")),
                )
                saved += 1
        except services.TeachingError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Scores saved for {saved} student(s).")
        return redirect("teaching:assignment", section.pk, assignment.pk)

    form = None
    my_submission = None
    if registration:
        my_submission = Submission.objects.filter(assignment=assignment, registration=registration).first()
        if request.method == "POST" and not blocked:
            form = SubmissionForm(request.POST, request.FILES)
            if form.is_valid():
                try:
                    services.submit_work(registration, assignment, request.user,
                                         text=form.cleaned_data["text"], upload=form.cleaned_data["file"])
                except services.TeachingError as error:
                    messages.error(request, str(error))
                except Exception as error:  # file validation (type, size)
                    from django.core.exceptions import ValidationError
                    if not isinstance(error, ValidationError):
                        raise
                    messages.error(request, " ".join(error.messages))
                else:
                    messages.success(request, "Your work was handed in.")
                    return redirect("teaching:assignment", section.pk, assignment.pk)
        else:
            form = SubmissionForm(initial={"text": my_submission.text if my_submission else ""})

    rows = []
    if is_teacher:
        subs = {s.registration_id: s for s in assignment.submissions.all()}
        rows = [(reg, subs.get(reg.id)) for reg in services.roster(section)]
    return render(request, "teaching/assignment.html", {
        "section": section, "assignment": assignment, "is_teacher": is_teacher, "registration": registration,
        "my_submission": my_submission, "form": form, "rows": rows, "blocked": blocked,
        "grades_submitted": services.grades_are_submitted(section),
    })


# ---------------------------------------------------------------- gradebook

@login_required
def categories(request, pk):
    section = _section_for_teacher(request, pk)
    grading_locked = "grading" in services.locked_parts(request.user, CoursePage.objects.filter(section=section).first())
    if request.method == "POST" and grading_locked:
        messages.error(request, "The grade categories and weights are set by the school's master course.")
        return redirect("teaching:categories", section.pk)
    if request.method == "POST":
        if request.POST.get("delete"):
            get_object_or_404(GradeCategory, pk=request.POST["delete"], section=section).delete()
            messages.success(request, "Category removed. Its assignments are now uncategorized.")
            return redirect("teaching:categories", section.pk)
        form = GradeCategoryForm(request.POST, instance=GradeCategory(section=section))
        if form.is_valid():
            if section.grade_categories.filter(name__iexact=form.cleaned_data["name"]).exists():
                form.add_error("name", "This section already has a category with that name.")
            else:
                form.save()
                messages.success(request, "Category added.")
                return redirect("teaching:categories", section.pk)
    else:
        form = GradeCategoryForm()
    cats = list(section.grade_categories.all())
    total = sum((c.weight for c in cats), Decimal(0))
    uncategorized = section.assignments.filter(category__isnull=True).count() if cats else 0
    return render(request, "teaching/categories.html", {
        "section": section, "categories": cats, "total": total, "form": form, "uncategorized": uncategorized,
        "grading_locked": grading_locked,
    })


@login_required
def gradebook(request, pk):
    section = _section_for_teacher(request, pk)
    assignments, rows = services.gradebook(section)
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="gradebook-{section.course.code.replace(" ", "")}-{section.term}.csv"'
        writer = csv.writer(response)
        writer.writerow(["Student number", "Name"] + [f"{a.title} ({a.points:g})" for a in assignments] + ["Percent", "Letter", "Final grade"])
        for row in rows:
            reg = row["registration"]
            cells = ["EX" if c and c.is_excused else ("" if not c or c.score is None else f"{c.score:g}") for c in row["cells"]]
            writer.writerow([reg.student.student_number, reg.student.user.get_full_name()] + cells
                            + [row["grade"].percent if row["grade"].percent is not None else "", row["grade"].letter, reg.grade])
        return response
    cats = list(section.grade_categories.all())
    return render(request, "teaching/gradebook.html", {
        "section": section, "assignments": assignments, "rows": rows, "categories": cats,
        "weights_total": sum((c.weight for c in cats), Decimal(0)),
        "grades_submitted": services.grades_are_submitted(section),
        "settings": TeachingSettings.load(),
    })


@login_required
def final_grades(request, pk):
    section = _section_for_teacher(request, pk)
    submitted = services.grades_are_submitted(section)
    students = services.roster(section)
    if request.method == "POST" and not submitted:
        entries = {reg.id: (request.POST.get(f"r{reg.id}-grade", ""), request.POST.get(f"r{reg.id}-earned", ""))
                   for reg in students}
        try:
            count = services.submit_final_grades(section, entries, request.user)
        except services.TeachingError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Final grades submitted for {count} student(s).")
            return redirect("teaching:final_grades", section.pk)
    flags = {f.registration_id: f for f in AttendanceFlag.objects.filter(registration__section=section)}
    rows = []
    for reg in students:
        grade = services.course_grade(reg)
        rows.append({
            "registration": reg, "grade": grade, "suggested": services.suggested_final_grade(reg, grade),
            "chosen": request.POST.get(f"r{reg.id}-grade") if request.method == "POST" else None,
            "flag": flags.get(reg.id),
        })
    withdrawn = section.registrations.filter(status=Registration.Status.WITHDRAWN).select_related("student__user")
    return render(request, "teaching/final_grades.html", {
        "section": section, "rows": rows, "submitted": submitted, "withdrawn": withdrawn,
        "choices": services.FINAL_GRADE_CHOICES, "earned_choices": [grades.A, grades.B, grades.C, grades.D, grades.F],
        "can_change": services.can_change_final_grade(request.user, section),
        "submission": getattr(section, "final_grades", None) if submitted else None,
    })


@login_required
def change_grade(request, registration_id):
    registration = get_object_or_404(Registration.objects.select_related("section__course", "section__term", "student__user"),
                                     pk=registration_id)
    if not services.can_change_final_grade(request.user, registration.section):
        raise PermissionDenied
    if request.method == "POST":
        try:
            registration = services.change_final_grade(
                registration, request.POST.get("grade", ""), request.user, request.POST.get("reason", ""),
                earned_grade=request.POST.get("earned") or None,
            )
        except services.TeachingError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Grade for {registration.student} is now {registration.grade}.")
            return redirect("teaching:final_grades", registration.section_id)
    return render(request, "teaching/change_grade.html", {
        "registration": registration, "section": registration.section,
        "choices": services.FINAL_GRADE_CHOICES + [grades.WP, grades.WF, grades.AU],
        "earned_choices": [grades.A, grades.B, grades.C, grades.D, grades.F],
        "history": registration.grade_changes.select_related("changed_by"),
    })


@login_required
def incompletes(request):
    if not request.user.has_perm("teaching.change_final_grade"):
        raise PermissionDenied
    if request.method == "POST":
        incomplete = get_object_or_404(Incomplete, pk=request.POST.get("incomplete"))
        try:
            until = datetime.strptime(request.POST.get("until", ""), "%Y-%m-%d").date()
            services.extend_incomplete(incomplete, until, request.POST.get("reason", ""), request.user)
        except ValueError:
            messages.error(request, "Enter the new deadline.")
        except services.TeachingError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Incomplete for {incomplete.registration.student} extended to {until:%b %-d, %Y}.")
        return redirect("teaching:incompletes")
    open_items = Incomplete.objects.filter(resolved_on__isnull=True).select_related(
        "registration__student__user", "registration__section__course", "registration__section__term", "extended_by"
    )
    closed = Incomplete.objects.filter(resolved_on__isnull=False).select_related(
        "registration__student__user", "registration__section__course", "registration__section__term"
    ).order_by("-resolved_on")[:50]
    return render(request, "teaching/incompletes.html", {"open_items": open_items, "closed": closed, "today": timezone.localdate()})


# ---------------------------------------------------------------- attendance

@login_required
def attendance(request, pk):
    section = _section_for_teacher(request, pk)
    if request.method == "POST":
        if request.POST.get("action") == "weekly":
            try:
                made = services.create_weekly_sessions(section)
            except services.TeachingError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, f"Added {made} weekly class session(s).")
            return redirect("teaching:attendance", section.pk)
        form = ClassSessionForm(request.POST, section=section)
        if form.is_valid():
            form.save()
            messages.success(request, "Class added.")
            return redirect("teaching:attendance", section.pk)
    else:
        form = ClassSessionForm(section=section)
    sessions = list(section.class_sessions.all())
    students = services.roster(section)
    marks = {(a.session_id, a.registration_id): a for a in Attendance.objects.filter(session__section=section)}
    settings = TeachingSettings.load()
    rows = []
    for reg in students:
        cells = [marks.get((s.id, reg.id)) for s in sessions]
        absences = sum(1 for c in cells if c and services.counts_as_absence(c.status, settings))
        rows.append({"registration": reg, "cells": cells, "absences": absences})
    flags = AttendanceFlag.objects.filter(registration__section=section).select_related("registration__student__user")
    return render(request, "teaching/attendance.html", {
        "section": section, "sessions": sessions, "rows": rows, "form": form, "flags": flags,
        "settings": settings, "today": timezone.localdate(), "outcomes": AttendanceFlag.Outcome.choices,
    })


@login_required
def take_attendance(request, pk, session_id):
    section = _section_for_teacher(request, pk)
    session = get_object_or_404(ClassSession, pk=session_id, section=section)
    students = services.roster(section)
    if request.method == "POST":
        marks = {reg.id: request.POST.get(f"r{reg.id}") for reg in students}
        notes = {reg.id: request.POST.get(f"r{reg.id}-note", "") for reg in students}
        session.topic = request.POST.get("topic", session.topic)[:200]
        session.save(update_fields=["topic"])
        try:
            flags = services.record_attendance(session, marks, request.user, notes)
        except services.TeachingError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Attendance saved for {session.date:%b %-d}.")
            for flag in flags:
                messages.warning(request, f"{flag.registration.student.user.get_full_name() or flag.registration.student} "
                                          f"now has {flag.absences} absences. The Dean has been flagged.")
            return redirect("teaching:attendance", section.pk)
    existing = {a.registration_id: a for a in session.attendance.all()}
    rows = [(reg, existing.get(reg.id)) for reg in students]
    return render(request, "teaching/take_attendance.html", {
        "section": section, "session": session, "rows": rows, "statuses": Attendance.Status.choices,
        "future": session.date > timezone.localdate(),
    })


@login_required
def attendance_flags(request):
    """The Dean's list of students who reached the absence limit, in every section."""
    if not request.user.has_perm("teaching.view_attendance_flags"):
        raise PermissionDenied
    flags = AttendanceFlag.objects.select_related(
        "registration__student__user", "registration__section__course", "registration__section__term",
        "registration__section__instructor", "reviewed_by",
    )
    if request.GET.get("show") != "all":
        flags = flags.filter(outcome=AttendanceFlag.Outcome.OPEN)
    return render(request, "teaching/flags.html", {"flags": flags, "outcomes": AttendanceFlag.Outcome.choices,
                                                   "show_all": request.GET.get("show") == "all"})


@login_required
@require_POST
def review_flag(request, flag_id):
    flag = get_object_or_404(AttendanceFlag, pk=flag_id)
    try:
        services.review_flag(flag, request.user, request.POST.get("outcome", ""), request.POST.get("note", ""))
    except services.TeachingError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Flag updated.")
    return redirect(request.POST.get("next") or "teaching:flags")


# ---------------------------------------------------------------- files

@login_required
def download(request, kind, item):
    """Files are never served directly: each download checks who is asking."""
    if kind == "syllabus":
        obj = get_object_or_404(CoursePage, pk=item)
        section, file, name = obj.section, obj.syllabus_file, obj.syllabus_file_name
        section, is_teacher, _ = _section_for_viewer(request, section.pk)
    elif kind == "material":
        obj = get_object_or_404(Material, pk=item)
        section, is_teacher, _ = _section_for_viewer(request, obj.section_id)
        if not obj.is_visible and not is_teacher:
            raise Http404
        file, name = obj.file, obj.file_name
    elif kind == "assignment":
        obj = get_object_or_404(Assignment, pk=item)
        section, is_teacher, registration = _section_for_viewer(request, obj.section_id)
        if not is_teacher and (not obj.is_published or (obj.is_final_exam and billing.has_financial_hold(registration.student))):
            raise Http404
        file, name = obj.file, obj.file_name
    elif kind == "submission":
        obj = get_object_or_404(Submission.objects.select_related("assignment__section", "registration__student"), pk=item)
        section = obj.assignment.section
        if not (services.can_teach(request.user, section) or obj.registration.student.user_id == request.user.id):
            raise PermissionDenied
        file, name = obj.file, obj.file_name
    else:
        raise Http404
    if not file:
        raise Http404
    return FileResponse(file.open("rb"), as_attachment=True, filename=name or file.name.rsplit("/", 1)[-1])
