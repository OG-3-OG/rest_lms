from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from academics.models import Term


@login_required
def home(request):
    """The first page after signing in. Shows the person their roles and, for students, their record."""
    user = request.user
    student = getattr(user, "student", None)
    context = {
        "student": student,
        "enrollments": student.enrollments.select_related("program", "start_term") if student else [],
        "upcoming_terms": Term.objects.filter(first_class_date__isnull=False).order_by("-first_class_date")[:4],
    }
    return render(request, "home.html", context)
