from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from academics.models import Term
from billing import services as billing

from . import services
from .models import Registration, RegistrationSettings, Section


def _student_or_403(request):
    student = getattr(request.user, "student", None)
    if student is None:
        raise PermissionDenied("Only students can register for courses.")
    return student


def _open_terms():
    today = timezone.localdate()
    terms = [t for t in Term.objects.filter(first_class_date__isnull=False).order_by("first_class_date") if t.end_date >= today]
    return terms


@login_required
def register_home(request):
    """The student's registration page: courses offered this term and the student's own schedule."""
    student = _student_or_403(request)
    terms = _open_terms()
    term = None
    if request.GET.get("term"):
        term = get_object_or_404(Term, pk=request.GET["term"])
    elif terms:
        today = timezone.localdate()
        term = next((t for t in terms if t.late_registration_deadline >= today), terms[0])

    if request.method == "POST":
        section = get_object_or_404(Section, pk=request.POST.get("section"))
        try:
            credits = int(request.POST.get("credits") or section.course.min_credits)
        except ValueError:
            credits = section.course.min_credits
        try:
            registration, warnings = services.register(
                student, section, credits=credits, is_audit=bool(request.POST.get("audit")), user=request.user,
            )
        except services.RegistrationError as error:
            messages.error(request, str(error))
        else:
            if registration.status == Registration.Status.PENDING:
                messages.success(request, f"{section.course.code} requested. Your advisor will review it.")
            else:
                messages.success(request, f"You are registered for {section.course.code}.")
            for warning in warnings:
                messages.warning(request, warning)
        return redirect(f"{request.path}?term={section.term_id}")

    my_registrations = []
    sections = []
    if term:
        my_registrations = student.registrations.filter(section__term=term).select_related("section__course", "section__instructor")
        taken = {r.section_id for r in my_registrations if r.status in Registration.HOLDS_A_SEAT}
        sections = [s for s in term.sections.filter(is_cancelled=False).select_related("course", "instructor") if s.id not in taken]
        for section in sections:
            section.credit_options = range(section.course.min_credits, section.course.max_credits + 1)
    context = {
        "student": student,
        "terms": terms,
        "term": term,
        "sections": sections,
        "my_registrations": my_registrations,
        "holds": student.holds.filter(released_on__isnull=True),
        "past_due": billing.past_due(student),
        "settings": RegistrationSettings.load(),
        "today": timezone.localdate(),
    }
    return render(request, "registration/register.html", context)


@login_required
@require_POST
def request_drop(request, pk):
    student = _student_or_403(request)
    registration = get_object_or_404(Registration, pk=pk, student=student)
    try:
        registration = services.request_drop(registration, request.user, reason=request.POST.get("reason", "")[:255])
    except services.RegistrationError as error:
        messages.error(request, str(error))
    else:
        if registration.status == Registration.Status.CANCELLED:
            messages.success(request, f"Your request for {registration.course.code} was cancelled.")
        elif registration.drop_pending:
            messages.success(request, f"Your drop request for {registration.course.code} was sent to the Academic Dean.")
        else:
            messages.success(request, f"{registration.course.code} was dropped.")
    return redirect(f"{reverse('registration:home')}?term={registration.term.pk}")


@login_required
@require_POST
def switch_audit(request, pk):
    student = _student_or_403(request)
    registration = get_object_or_404(Registration, pk=pk, student=student)
    try:
        services.switch_audit(registration, not registration.is_audit, request.user)
    except services.RegistrationError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{registration.course.code} is now {'audit' if registration.is_audit else 'for credit'}.")
    return redirect(f"{reverse('registration:home')}?term={registration.term.pk}")


@login_required
def advising(request):
    """Advisors approve or turn down their advisees' registrations."""
    user = request.user
    if not (user.has_perm("registration.approve_registration") or user.has_perm("registration.approve_any_registration")):
        raise PermissionDenied
    if request.method == "POST":
        registration = get_object_or_404(Registration, pk=request.POST.get("registration"))
        note = request.POST.get("note", "")[:255]
        try:
            if request.POST.get("action") == "approve":
                credits = request.POST.get("credits")
                services.approve(registration, user, credits=int(credits) if credits else None, note=note)
                messages.success(request, f"Approved {registration.course.code} for {registration.student}.")
            else:
                services.deny(registration, user, note=note)
                messages.success(request, f"Turned down {registration.course.code} for {registration.student}.")
        except (services.RegistrationError, ValueError) as error:
            messages.error(request, str(error))
        return redirect("registration:advising")

    pending = Registration.objects.filter(status=Registration.Status.PENDING).select_related(
        "student__user", "section__course", "section__term"
    )
    if not user.has_perm("registration.approve_any_registration"):
        pending = pending.filter(student__advisor=user)
    rows = []
    for registration in pending:
        missing = services.missing_prerequisites(registration.student, registration.course, registration.term)
        rows.append({
            "registration": registration,
            "term_credits": services.term_credits(registration.student, registration.term),
            "missing": missing,
            "credit_options": range(registration.course.min_credits, registration.course.max_credits + 1),
        })
    return render(request, "registration/advising.html", {"rows": rows})


@login_required
@permission_required("registration.decide_drop", raise_exception=True)
def drop_requests(request):
    """The Academic Dean approves drops and withdrawals and records WP or WF."""
    if request.method == "POST":
        registration = get_object_or_404(Registration, pk=request.POST.get("registration"))
        approve = request.POST.get("action") == "approve"
        try:
            services.decide_drop(registration, request.user, grade=request.POST.get("grade") or None, approve=approve)
        except services.RegistrationError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{'Approved' if approve else 'Turned down'}: {registration.course.code} for {registration.student}.")
        return redirect("registration:drops")

    waiting = Registration.objects.filter(
        Q(status=Registration.Status.REGISTERED) & Q(drop_requested_on__isnull=False)
    ).select_related("student__user", "section__course", "section__term")
    rows = [{"registration": r, "outcome": services.drop_outcome(r, r.drop_requested_on),
             "refund_percent": billing.refund_percent((r.drop_requested_on - r.requested_on).days)} for r in waiting]
    return render(request, "registration/drops.html", {"rows": rows})
