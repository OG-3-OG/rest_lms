from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from academics.models import Program, Term
from billing import services as billing
from students.models import ProgramEnrollment, Student

from . import pdf, services
from .forms import DeanDecisionForm, TranscriptRequestForm
from .models import RecordsSettings, TermStanding, TranscriptRequest


def _own_student(request):
    student = getattr(request.user, "student", None)
    if student is None:
        raise PermissionDenied("This page is for students.")
    return student


def _fee():
    try:
        return services.transcript_fee().amount
    except services.RecordsError:
        return None


def _record_context(student, viewer):
    hidden = services.record_hidden_by_hold(student, viewer)
    context = {"student": student, "hidden": hidden, "financial_hold": billing.has_financial_hold(student)}
    if hidden:
        return context
    enrollments = list(student.enrollments.select_related("program").order_by("started_on", "id"))
    audits = []
    for e in enrollments:
        if e.status == ProgramEnrollment.Status.WITHDRAWN:
            continue
        audit = services.degree_audit(e)
        checks = services.graduation_checks(e, audit) if e.status == ProgramEnrollment.Status.ACTIVE else []
        audits.append({"enrollment": e, "audit": audit, "checks": checks, "eligible": services.is_eligible(checks) if checks else False})
    context.update({
        "transcript": services.build_transcript(student),
        "standing": services.current_standing(student),
        "audits": audits,
    })
    return context


# ---------------------------------------------------------------- students

@login_required
def my_record(request):
    student = _own_student(request)
    context = _record_context(student, request.user)
    context.update({
        "is_self": True,
        "requests": student.transcript_requests.all()[:20],
        "fee": _fee(),
    })
    return render(request, "records/record.html", context)


@login_required
def request_transcript(request):
    student = _own_student(request)
    initial = {"signature": "", "kind": TranscriptRequest.Kind.OFFICIAL, "copies": 1}
    form = TranscriptRequestForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.request_transcript(
                student, kind=data["kind"], copies=data["copies"], delivery=data["delivery"], signature=data["signature"],
                recipient_name=data["recipient_name"], recipient_address=data["recipient_address"],
                recipient_email=data["recipient_email"], user=request.user,
            )
        except services.RecordsError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, "Your transcript request is in. The fee has been added to your account; "
                                      "the registrar releases the transcript once the account is paid in full.")
            return redirect("records:mine")
    return render(request, "records/request_form.html", {
        "form": form, "fee": _fee(), "student": student, "financial_hold": billing.has_financial_hold(student),
        "balance": billing.balance(student),
    })


@login_required
@require_POST
def cancel_request(request, pk):
    transcript_request = get_object_or_404(TranscriptRequest, pk=pk)
    own = transcript_request.student.user_id == request.user.id
    if not own and not request.user.has_perm("records.issue_transcript"):
        raise PermissionDenied
    try:
        services.cancel_request(transcript_request, request.user, request.POST.get("note", ""))
        messages.success(request, "Request cancelled and the fee taken off the account.")
    except services.RecordsError as exc:
        messages.error(request, str(exc))
    return redirect("records:mine" if own else "records:requests")


@login_required
def issued_pdf(request, pk):
    """The transcript as issued. Staff who issue transcripts; the student for an unofficial copy (sent to them)."""
    transcript_request = get_object_or_404(TranscriptRequest, pk=pk, status=TranscriptRequest.Status.ISSUED)
    own_unofficial = (transcript_request.student.user_id == request.user.id
                      and transcript_request.kind == TranscriptRequest.Kind.UNOFFICIAL)
    if not own_unofficial and not request.user.has_perm("records.issue_transcript"):
        raise PermissionDenied
    if not transcript_request.pdf:
        raise Http404
    name = f"{transcript_request.kind}-transcript-{transcript_request.student.student_number}.pdf"
    return FileResponse(transcript_request.pdf.open("rb"), as_attachment=True, filename=name, content_type="application/pdf")


# ---------------------------------------------------------------- staff: any student's record

def _can_search(user):
    return user.has_perm("records.view_any_record") or user.has_perm("records.view_advisee_record")


@login_required
def student_search(request):
    if not _can_search(request.user):
        raise PermissionDenied
    students = Student.objects.select_related("user").order_by("user__last_name", "user__first_name")
    if not request.user.has_perm("records.view_any_record"):
        students = students.filter(advisor=request.user)
    q = request.GET.get("q", "").strip()
    if q:
        students = students.filter(
            Q(student_number__icontains=q) | Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
            | Q(user__email__icontains=q)
        )
    return render(request, "records/students.html", {"students": students[:100], "q": q})


@login_required
def student_record(request, pk):
    student = get_object_or_404(Student.objects.select_related("user", "advisor"), pk=pk)
    if not services.can_view_record(request.user, student):
        raise PermissionDenied("You can see only your advisees' records.")
    if student.user_id == request.user.id:
        return redirect("records:mine")
    context = _record_context(student, request.user)
    context["requests"] = student.transcript_requests.all()[:20]
    return render(request, "records/record.html", context)


@login_required
def preview_pdf(request, pk):
    student = get_object_or_404(Student.objects.select_related("user"), pk=pk)
    if student.user_id == request.user.id or not services.can_view_record(request.user, student):
        raise PermissionDenied
    content = pdf.render(services.build_transcript(student), mode=pdf.PREVIEW)
    response = HttpResponse(content, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="record-preview-{student.student_number}.pdf"'
    return response


# ---------------------------------------------------------------- registrar: transcript requests

@login_required
@permission_required("records.issue_transcript", raise_exception=True)
def request_queue(request):
    waiting = list(TranscriptRequest.objects.filter(status=TranscriptRequest.Status.WAITING)
                   .select_related("student__user").order_by("requested_at"))
    for r in waiting:
        r.problems = services.release_problems(r)
    recent = TranscriptRequest.objects.exclude(status=TranscriptRequest.Status.WAITING).select_related(
        "student__user", "issued_by")[:50]
    return render(request, "records/requests.html", {"waiting": waiting, "recent": recent})


@login_required
@permission_required("records.issue_transcript", raise_exception=True)
@require_POST
def issue(request, pk):
    transcript_request = get_object_or_404(TranscriptRequest, pk=pk)
    try:
        services.issue_transcript(transcript_request, request.user)
        messages.success(request, f"Issued. Download the PDF and send it to {transcript_request.recipient_name} "
                                  f"({transcript_request.get_delivery_display().lower()}).")
    except services.RecordsError as exc:
        messages.error(request, str(exc))
    return redirect("records:requests")


# ---------------------------------------------------------------- Dean: academic standing

@login_required
@permission_required("records.review_standing", raise_exception=True)
def standing(request):
    terms = list(Term.objects.filter(first_class_date__isnull=False).order_by("-first_class_date"))
    term = None
    if request.GET.get("term"):
        term = next((t for t in terms if str(t.pk) == request.GET["term"]), None)
    term = term or next(iter(terms), None)
    if request.method == "POST" and term:
        counts = services.update_standing(term)
        messages.success(request, f"Standing worked out for {term}: {counts['good']} in good standing, "
                                  f"{counts['probation']} on probation, {counts['dean_review']} referred to the Dean.")
        return redirect(f"{request.path}?term={term.pk}")
    rows = (TermStanding.objects.filter(term=term).exclude(standing=TermStanding.Standing.GOOD)
            .select_related("student__user", "decided_by").order_by("-standing", "cumulative_gpa")) if term else []
    good = TermStanding.objects.filter(term=term, standing=TermStanding.Standing.GOOD).count() if term else 0
    return render(request, "records/standing.html", {
        "terms": terms, "term": term, "rows": rows, "good": good, "decision_form": DeanDecisionForm(),
        "settings": RecordsSettings.load(),
    })


@login_required
@permission_required("records.review_standing", raise_exception=True)
@require_POST
def dean_decision(request, pk):
    row = get_object_or_404(TermStanding.objects.select_related("student", "term"), pk=pk)
    form = DeanDecisionForm(request.POST)
    if form.is_valid():
        services.record_dean_decision(row, form.cleaned_data["decision"], form.cleaned_data["note"], request.user)
        messages.success(request, f"Decision recorded for {row.student}.")
    else:
        messages.error(request, "Choose a decision.")
    return redirect(f"/records/standing/?term={row.term_id}")


# ---------------------------------------------------------------- graduation

@login_required
@permission_required("records.confer_degree", raise_exception=True)
def graduation(request):
    enrollments = ProgramEnrollment.objects.filter(status=ProgramEnrollment.Status.ACTIVE).select_related(
        "program", "student__user").order_by("program__sort_order", "student__user__last_name")
    program = request.GET.get("program", "")
    if program:
        enrollments = enrollments.filter(program__code=program)
    rows = []
    for e in enrollments:
        audit = services.degree_audit(e)
        checks = services.graduation_checks(e, audit)
        rows.append({"enrollment": e, "audit": audit, "checks": checks, "eligible": services.is_eligible(checks),
                     "missing": [c for c in checks if not c.ok]})
    only = request.GET.get("show", "eligible")
    shown = [r for r in rows if r["eligible"]] if only == "eligible" else rows
    conferred = ProgramEnrollment.objects.filter(status=ProgramEnrollment.Status.COMPLETED).select_related(
        "program", "student__user", "conferred_by").order_by("-completed_on")[:30]
    return render(request, "records/graduation.html", {
        "rows": shown, "total": len(rows), "eligible_count": sum(1 for r in rows if r["eligible"]), "show": only,
        "programs": Program.objects.all(), "program": program, "conferred": conferred,
    })


@login_required
@permission_required("records.confer_degree", raise_exception=True)
@require_POST
def confer(request, pk):
    enrollment = get_object_or_404(ProgramEnrollment, pk=pk)
    try:
        e = services.confer(enrollment, request.user)
        honors = f" {e.honors}" if e.honors else ""
        messages.success(request, f"{e.program.name} conferred on {e.student}{honors}.")
    except services.RecordsError as exc:
        messages.error(request, str(exc))
    return redirect("records:graduation")
