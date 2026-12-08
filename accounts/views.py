from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from academics.models import Term
from billing import services as billing


@login_required
def home(request):
    """The first page after signing in. Shows the person their roles and, for students, their record."""
    user = request.user
    student = getattr(user, "student", None)
    context = {
        "student": student,
        "enrollments": student.enrollments.select_related("program", "start_term") if student else [],
        "balance": billing.balance(student) if student else None,
        "financial_hold": billing.has_financial_hold(student) if student else False,
        "upcoming_terms": Term.objects.filter(first_class_date__isnull=False).order_by("-first_class_date")[:4],
    }
    return render(request, "home.html", context)
