from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from students.models import ProgramEnrollment

from . import services
from .forms import DecisionForm, SubmitForm
from .models import FinalProject, Submission


def _project_for_viewer(request, pk):
    project = get_object_or_404(FinalProject.objects.select_related("enrollment__student__user", "enrollment__program"), pk=pk)
    if not services.can_view(request.user, project):
        raise PermissionDenied
    return project


def _is_owner(user, project):
    return project.enrollment.student.user_id == user.pk


@login_required
def mine(request):
    student = getattr(request.user, "student", None)
    if student is None:
        if request.user.has_perm("theses.view_any_final_project") or services.can_approve(request.user):
            return redirect("theses:review")
        raise PermissionDenied("This page is for students.")
    enrollments = student.enrollments.exclude(program__final_project="").exclude(
        status=ProgramEnrollment.Status.WITHDRAWN).select_related("program", "start_term")
    projects = [p for p in (services.project_for(e, create=e.status == ProgramEnrollment.Status.ACTIVE) for e in enrollments) if p]
    if len(projects) == 1:
        return redirect("theses:project", projects[0].pk)
    return render(request, "theses/mine.html", {"projects": projects})


@login_required
def project(request, pk):
    project = _project_for_viewer(request, pk)
    rows = services.progress(project)
    current = next((r for r in rows if r.is_current), None)
    owner = _is_owner(request.user, project)
    approver = services.can_approve(request.user)
    can_submit = (owner or approver) and current is not None and current.state != "pending"
    pending = project.submissions.filter(status=Submission.Status.PENDING).select_related("stage").first()
    return render(request, "theses/project.html", {
        "project": project, "rows": rows, "current": current, "is_owner": owner, "approver": approver,
        "can_submit": can_submit, "form": SubmitForm(stage=current.stage) if can_submit else None,
        "pending": pending, "decision_form": DecisionForm() if approver and pending else None,
        "history": project.submissions.select_related("stage", "submitted_by", "decided_by"),
        "today": timezone.localdate(),
    })


@login_required
@require_POST
def submit(request, pk):
    project = _project_for_viewer(request, pk)
    if not (_is_owner(request.user, project) or services.can_approve(request.user)):
        raise PermissionDenied
    current = services.current_stage(project)
    form = SubmitForm(request.POST, request.FILES, stage=current.stage if current else None)
    if not form.is_valid():
        messages.error(request, "Please check the form: " + "; ".join(e for errs in form.errors.values() for e in errs))
        return redirect("theses:project", project.pk)
    data = form.cleaned_data
    try:
        s = services.submit(project, request.user, file=data.get("file"), proposed_title=data.get("proposed_title", ""),
                            note=data.get("note", ""))
        messages.success(request, f"{s.stage.name} handed in. The Administrator will review it.")
    except services.ThesisError as exc:
        messages.error(request, str(exc))
    except ValidationError as exc:  # wrong file type
        messages.error(request, "; ".join(exc.messages))
    return redirect("theses:project", project.pk)


@login_required
@permission_required("theses.approve_final_project", raise_exception=True)
@require_POST
def decide(request, pk):
    submission = get_object_or_404(Submission, pk=pk)
    form = DecisionForm(request.POST)
    form.is_valid()
    approve = request.POST.get("action") == "approve"
    try:
        s = services.decide(submission, request.user, approve, form.cleaned_data.get("feedback", ""))
        if approve and s.project.status == FinalProject.Status.APPROVED:
            messages.success(request, f"Final {s.project.kind} approved for {s.project.student}. Graduation can go ahead.")
        else:
            messages.success(request, f"{s.stage.name} {'approved' if approve else 'returned to the student'}.")
    except services.ThesisError as exc:
        messages.error(request, str(exc))
    return redirect("theses:project", submission.project_id)


@login_required
def download(request, pk):
    submission = get_object_or_404(Submission.objects.select_related("project__enrollment__student"), pk=pk)
    if not services.can_view(request.user, submission.project) or not submission.file:
        raise Http404
    return FileResponse(submission.file.open("rb"), as_attachment=True,
                        filename=submission.file_name or submission.file.name.rsplit("/", 1)[-1])


@login_required
def review(request):
    if not (request.user.has_perm("theses.view_any_final_project") or services.can_approve(request.user)):
        raise PermissionDenied
    services.ensure_projects()
    pending = Submission.objects.filter(status=Submission.Status.PENDING).select_related(
        "project__enrollment__student__user", "stage").order_by("submitted_at")
    show = request.GET.get("show", "in_progress")
    projects = FinalProject.objects.select_related("enrollment__student__user", "enrollment__program")
    if show != "all":
        projects = projects.filter(status=FinalProject.Status.IN_PROGRESS)
    today = timezone.localdate()
    rows = []
    for p in projects.order_by("due_date"):
        current = services.current_stage(p)
        rows.append({"project": p, "current": current, "overdue": bool(current and current.overdue)})
    return render(request, "theses/review.html", {
        "pending": pending, "rows": rows, "show": show, "today": today,
        "overdue_count": sum(1 for r in rows if r["overdue"]),
    })
