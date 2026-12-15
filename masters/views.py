import os
import re
import uuid
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from academics.models import Course

from . import services, syllabus_import
from .forms import (
    CopyTermForm, MasterAssignmentForm, MasterCourseForm, MasterGradeCategoryForm, MasterMaterialForm, SyllabusUploadForm,
)
from .models import LOCKABLE_PARTS, MasterAssignment, MasterCourse, MasterGradeCategory, MasterMaterial

IMPORT_DIR = "syllabus-imports"


# ---------------------------------------------------------------- helpers

def _require_editor(request):
    if not services.can_edit_masters(request.user):
        raise PermissionDenied("Only the Administrator builds master courses.")


def _master_for_editor(request, course_pk):
    _require_editor(request)
    return get_object_or_404(MasterCourse.objects.select_related("course"), course_id=course_pk)


def _keep_file_name(instance, form, field, name_field):
    upload = form.cleaned_data.get(field)
    if upload and hasattr(upload, "name") and field in form.changed_data:
        setattr(instance, name_field, upload.name[:255])
    elif not upload:
        setattr(instance, name_field, "")


def _touch(master, user):
    master.updated_by = user
    master.save(update_fields=["updated_by", "updated_at"])


# ---------------------------------------------------------------- list and detail

@login_required
def master_list(request):
    user = request.user
    if user.has_perm("masters.view_mastercourse"):
        courses = Course.objects.filter(is_active=True)
    else:
        courses = Course.objects.filter(sections__instructor=user).distinct()
        if not courses.exists():
            raise PermissionDenied
    query = request.GET.get("q", "").strip()
    if query:
        courses = courses.filter(Q(code__icontains=query) | Q(title__icontains=query))
    status = request.GET.get("status", "")
    if status == "none":
        courses = courses.filter(master__isnull=True)
    elif status == "draft":
        courses = courses.filter(master__is_ready=False)
    elif status == "ready":
        courses = courses.filter(master__is_ready=True)
    courses = courses.select_related("master").annotate(
        n_materials=Count("master__materials", distinct=True), n_assignments=Count("master__assignments", distinct=True),
    ).order_by("subject", "number")
    counts = {
        "total": Course.objects.filter(is_active=True).count(),
        "ready": MasterCourse.objects.filter(is_ready=True).count(),
        "draft": MasterCourse.objects.filter(is_ready=False).count(),
    }
    return render(request, "masters/list.html", {
        "courses": courses, "q": query, "status": status, "counts": counts,
        "can_edit": services.can_edit_masters(user),
    })


@login_required
def master_detail(request, course_pk):
    course = get_object_or_404(Course, pk=course_pk)
    if not services.can_view_master(request.user, course):
        raise PermissionDenied
    can_edit = services.can_edit_masters(request.user)
    master = MasterCourse.objects.filter(course=course).first()
    if request.method == "POST":
        _require_editor(request)
        if master is None:
            master = MasterCourse.objects.create(course=course, description="", updated_by=request.user)
            messages.success(request, f"Master course started for {course.code}. Add its content below.")
        return redirect("masters:detail", course.pk)
    context = {"course": course, "master": master, "can_edit": can_edit, "parts": LOCKABLE_PARTS}
    if master:
        cats = list(master.grade_categories.all())
        context.update({
            "categories": cats,
            "weights_total": sum((c.weight for c in cats), Decimal(0)),
            "materials": master.materials.all(),
            "assignments": master.assignments.select_related("category"),
            "sections": services.sections_using(master),
            "waiting": services.upcoming_sections_without_copy(master) if can_edit else [],
            "locked": master.locked_parts,
        })
    return render(request, "masters/detail.html", context)


@login_required
def master_edit(request, course_pk):
    master = _master_for_editor(request, course_pk)
    if request.method == "POST":
        form = MasterCourseForm(request.POST, request.FILES, instance=master)
        if form.is_valid():
            master = form.save(commit=False)
            _keep_file_name(master, form, "syllabus_file", "syllabus_file_name")
            master.updated_by = request.user
            master.save()
            messages.success(request, "Master course saved. Sections already set up keep their own copy.")
            return redirect("masters:detail", master.course_id)
    else:
        form = MasterCourseForm(instance=master)
    return render(request, "masters/edit.html", {"master": master, "course": master.course, "form": form})


@login_required
@require_POST
def copy_upcoming(request, course_pk):
    master = _master_for_editor(request, course_pk)
    try:
        sections = services.copy_to_upcoming_sections(master, request.user)
    except services.MasterError as error:
        messages.error(request, str(error))
    else:
        if sections:
            messages.success(request, "Copied into " + ", ".join(f"{s.term} section {s.section_code}" for s in sections) + ".")
        else:
            messages.info(request, "Every upcoming section already has its copy.")
    return redirect("masters:detail", master.course_id)


@login_required
@require_POST
def copy_into_section(request, section_pk):
    """From a section's course page: take the master now (for a section set up before the master was ready)."""
    from registration.models import Section
    from teaching import services as teaching

    section = get_object_or_404(Section.objects.select_related("course", "term"), pk=section_pk)
    if not teaching.can_teach(request.user, section):
        raise PermissionDenied
    master = MasterCourse.objects.filter(course=section.course, is_ready=True).first()
    if master is None:
        messages.error(request, "This course has no ready master course yet.")
    else:
        try:
            services.copy_master_to_section(master, section, request.user)
        except services.MasterError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, "The master course was copied into this section. Edit your copy freely; "
                                      "parts marked “Set by the school” are locked.")
    return redirect("teaching:course", section.pk)


# ---------------------------------------------------------------- materials, categories, assignments

@login_required
def material_edit(request, course_pk, item=None):
    master = _master_for_editor(request, course_pk)
    material = get_object_or_404(MasterMaterial, pk=item, master=master) if item else MasterMaterial(master=master)
    if request.method == "POST":
        form = MasterMaterialForm(request.POST, request.FILES, instance=material)
        if form.is_valid():
            material = form.save(commit=False)
            _keep_file_name(material, form, "file", "file_name")
            material.save()
            _touch(master, request.user)
            messages.success(request, f"“{material.title}” saved.")
            return redirect(reverse("masters:detail", args=[master.course_id]) + "#materials")
    else:
        form = MasterMaterialForm(instance=material)
    return render(request, "masters/form.html", {
        "master": master, "course": master.course, "form": form, "multipart": True,
        "title": "Edit material" if item else "Add material",
    })


@login_required
@require_POST
def material_delete(request, course_pk, item):
    master = _master_for_editor(request, course_pk)
    material = get_object_or_404(MasterMaterial, pk=item, master=master)
    if material.file:
        material.file.delete(save=False)
    material.delete()
    _touch(master, request.user)
    messages.success(request, "Material removed from the master. Sections that already have a copy keep theirs.")
    return redirect(reverse("masters:detail", args=[master.course_id]) + "#materials")


@login_required
def categories(request, course_pk):
    master = _master_for_editor(request, course_pk)
    if request.method == "POST":
        if request.POST.get("delete"):
            get_object_or_404(MasterGradeCategory, pk=request.POST["delete"], master=master).delete()
            _touch(master, request.user)
            messages.success(request, "Category removed.")
            return redirect("masters:categories", master.course_id)
        form = MasterGradeCategoryForm(request.POST, instance=MasterGradeCategory(master=master))
        if form.is_valid():
            if master.grade_categories.filter(name__iexact=form.cleaned_data["name"]).exists():
                form.add_error("name", "This master already has a category with that name.")
            else:
                form.save()
                _touch(master, request.user)
                messages.success(request, "Category added.")
                return redirect("masters:categories", master.course_id)
    else:
        form = MasterGradeCategoryForm()
    cats = list(master.grade_categories.all())
    return render(request, "masters/categories.html", {
        "master": master, "course": master.course, "categories": cats, "form": form,
        "total": sum((c.weight for c in cats), Decimal(0)),
    })


@login_required
def assignment_edit(request, course_pk, item=None):
    master = _master_for_editor(request, course_pk)
    assignment = get_object_or_404(MasterAssignment, pk=item, master=master) if item else MasterAssignment(master=master)
    if request.method == "POST":
        form = MasterAssignmentForm(request.POST, request.FILES, instance=assignment, master=master)
        if form.is_valid():
            assignment = form.save(commit=False)
            _keep_file_name(assignment, form, "file", "file_name")
            assignment.save()
            _touch(master, request.user)
            messages.success(request, f"“{assignment.title}” saved.")
            return redirect(reverse("masters:detail", args=[master.course_id]) + "#assignments")
    else:
        form = MasterAssignmentForm(instance=assignment, master=master)
    return render(request, "masters/form.html", {
        "master": master, "course": master.course, "form": form, "multipart": True,
        "title": "Edit assignment" if item else "New assignment",
    })


@login_required
@require_POST
def assignment_delete(request, course_pk, item):
    master = _master_for_editor(request, course_pk)
    assignment = get_object_or_404(MasterAssignment, pk=item, master=master)
    if assignment.file:
        assignment.file.delete(save=False)
    assignment.delete()
    _touch(master, request.user)
    messages.success(request, "Assignment removed from the master. Sections that already have a copy keep theirs.")
    return redirect(reverse("masters:detail", args=[master.course_id]) + "#assignments")


# ---------------------------------------------------------------- syllabus import

def _known_codes():
    return {code.replace(" ", ""): code for code in Course.objects.values_list("code", flat=True)}


def _titles():
    return dict(Course.objects.filter(is_active=True).values_list("code", "title"))


def _detect_course(filename, data):
    """The catalog course a file belongs to, from a code or title in its name or first lines (None if unclear)."""
    try:
        text = syllabus_import.extract_text(filename, data)
    except syllabus_import.SyllabusError:
        text = ""
    code = syllabus_import.find_course_code(filename, text, _known_codes())
    if not code:
        code, _ = syllabus_import.find_course_by_title(filename, text, _titles())
    return Course.objects.filter(code=code).first() if code else None


def _import_material(request, form, upload, data):
    course = form.cleaned_data["course"] or _detect_course(upload.name, data)
    if course is None:
        form.add_error("course", "The course couldn't be found from the file. Choose it here.")
        return None
    master, _ = MasterCourse.objects.get_or_create(course=course, defaults={"updated_by": request.user})
    material = MasterMaterial(
        master=master, title=syllabus_import.title_from_filename(upload.name), week=form.cleaned_data["week"],
        is_locked=form.cleaned_data["required"], file_name=os.path.basename(upload.name)[:255],
    )
    material.file.save(os.path.basename(upload.name), ContentFile(data), save=False)
    material.save()
    _touch(master, request.user)
    messages.success(request, f"Added “{material.title}” to the {course.code} master's materials.")
    return redirect(reverse("masters:detail", args=[course.pk]) + "#materials")


def _temp_path(token):
    if not re.fullmatch(r"[0-9a-f]{32}\.(docx|pdf|txt|md|pptx)", token or ""):
        raise Http404
    return f"{IMPORT_DIR}/{token}"


@login_required
def import_syllabus(request):
    _require_editor(request)
    if request.method == "POST" and request.POST.get("step") == "save":
        return _import_save(request)
    form = SyllabusUploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        data = upload.read()
        if form.cleaned_data["kind"] == form.MATERIAL:
            response = _import_material(request, form, upload, data)
            if response:
                return response
            return render(request, "masters/import.html", {"form": form})
        try:
            parsed = syllabus_import.parse(upload.name, data, _known_codes(), _titles())
        except syllabus_import.SyllabusError as error:
            form.add_error("file", str(error))
        else:
            course = form.cleaned_data["course"] or Course.objects.filter(code=parsed.course_code).first()
            token = uuid.uuid4().hex + os.path.splitext(upload.name)[1].lower()
            default_storage.save(_temp_path(token), ContentFile(data))
            master = MasterCourse.objects.filter(course=course).first() if course else None
            fields = []
            for part in syllabus_import.TEXT_PARTS:
                found = parsed.parts.get(part, "")
                current = getattr(master, part, "") if master else ""
                fields.append({
                    "name": part, "label": LOCKABLE_PARTS[part], "value": found, "current": current,
                    "checked": bool(found) and not current,
                })
            return render(request, "masters/import_preview.html", {
                "parsed": parsed, "token": token, "filename": upload.name, "course": course, "master": master,
                "courses": Course.objects.filter(is_active=True).order_by("subject", "number"),
                "fields": fields,
                "weights_text": "\n".join(f"{name} | {pct:g}" for name, pct in parsed.grade_weights),
                "master_has_categories": bool(master and master.grade_categories.exists()),
                "replace_syllabus": not (master and master.syllabus),
            })
    return render(request, "masters/import.html", {"form": form})


def _parse_weights(raw):
    weights, errors = [], []
    for line in raw.splitlines():
        if not line.strip():
            continue
        name, _, pct = line.rpartition("|")
        try:
            value = Decimal(pct.strip().rstrip("%"))
        except InvalidOperation:
            errors.append(f"“{line.strip()}” should look like “Papers | 40”.")
            continue
        if not name.strip() or not (0 < value <= 100):
            errors.append(f"“{line.strip()}” should look like “Papers | 40”.")
            continue
        weights.append((name.strip()[:100], value))
    return weights, errors


def _import_save(request):
    token = request.POST.get("token", "")
    path = _temp_path(token)
    if not default_storage.exists(path):
        messages.error(request, "That upload has expired. Please upload the file again.")
        return redirect("masters:import")
    course = Course.objects.filter(pk=request.POST.get("course") or 0).first()
    if course is None:
        messages.error(request, "Choose the course this syllabus belongs to.")
        return redirect("masters:import")
    weights, errors = _parse_weights(request.POST.get("weights", ""))
    if errors:
        for error in errors:
            messages.error(request, error)
        return redirect("masters:import")
    with default_storage.open(path, "rb") as handle:
        data = handle.read()
    values = {part: request.POST.get(part, "").strip()
              for part in syllabus_import.TEXT_PARTS if request.POST.get(f"use_{part}")}
    if request.POST.get("use_syllabus"):
        values["syllabus"] = syllabus_import.extract_text(token, data)
    master, created = MasterCourse.objects.get_or_create(course=course, defaults={"updated_by": request.user})
    filename = os.path.basename(request.POST.get("filename") or token)[:200] or token
    added = syllabus_import.save_to_master(
        master, values=values, weights=weights if request.POST.get("use_weights") else [],
        filename=filename, data=data, user=request.user, replace_weights=bool(request.POST.get("replace_weights")),
    )
    default_storage.delete(path)
    parts = [LOCKABLE_PARTS.get(p, "syllabus text") for p in values]
    note = f"Imported {filename} into the {course.code} master"
    if parts:
        note += ": " + ", ".join(parts).lower()
    if added:
        note += f", and {added} grade categor{'y' if added == 1 else 'ies'}"
    messages.success(request, note + ". Check it, add materials and assignments, then mark it ready.")
    return redirect("masters:detail", course.pk)


# ---------------------------------------------------------------- copy last term forward

@login_required
def copy_term(request):
    if not request.user.has_perm("registration.add_section"):
        raise PermissionDenied
    form = CopyTermForm(request.POST or None)
    result = None
    if request.method == "POST" and form.is_valid():
        try:
            created, skipped = services.copy_sections_forward(
                form.cleaned_data["from_term"], form.cleaned_data["to_term"], form.cleaned_data["keep_instructors"],
            )
        except services.MasterError as error:
            messages.error(request, str(error))
        else:
            result = {"created": created, "skipped": skipped, "to_term": form.cleaned_data["to_term"],
                      "with_master": [s for s in created if services.has_copy(s)]}
            messages.success(request, f"Set up {len(created)} section(s) in {form.cleaned_data['to_term']}.")
    return render(request, "masters/copy_term.html", {"form": form, "result": result, "today": timezone.localdate()})


# ---------------------------------------------------------------- files

@login_required
def download(request, kind, item):
    if kind == "syllabus":
        obj = get_object_or_404(MasterCourse, pk=item)
        master, file, name = obj, obj.syllabus_file, obj.syllabus_file_name
    elif kind == "material":
        obj = get_object_or_404(MasterMaterial.objects.select_related("master"), pk=item)
        master, file, name = obj.master, obj.file, obj.file_name
    elif kind == "assignment":
        obj = get_object_or_404(MasterAssignment.objects.select_related("master"), pk=item)
        master, file, name = obj.master, obj.file, obj.file_name
    else:
        raise Http404
    if not services.can_view_master(request.user, master):
        raise PermissionDenied
    if not file:
        raise Http404
    return FileResponse(file.open("rb"), as_attachment=True, filename=name or file.name.rsplit("/", 1)[-1])
