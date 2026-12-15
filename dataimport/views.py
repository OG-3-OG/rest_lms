from django import forms
from django.contrib.auth.decorators import login_required, user_passes_test
from django.http import Http404, HttpResponse
from django.shortcuts import render

from . import importers


class ImportForm(forms.Form):
    kind = forms.ChoiceField(choices=[(t.kind, t.title) for t in importers.TEMPLATES], label="What's in the file")
    file = forms.FileField(help_text=".csv or .xlsx, laid out like the template.")
    commit = forms.BooleanField(required=False, label="Save the records (leave unticked to check the file first)")


def superuser(view):
    return login_required(user_passes_test(lambda u: u.is_superuser)(view))


@superuser
def home(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    reports = None
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        try:
            _, rows = importers.read_table(upload.read(), upload.name)
            reports = importers.run([(form.cleaned_data["kind"], upload.name, rows)],
                                    commit=form.cleaned_data["commit"], user=request.user)
        except importers.FileError as exc:
            form.add_error("file", str(exc))
    return render(request, "dataimport/home.html", {"form": form, "reports": reports, "templates": importers.TEMPLATES})


@superuser
def template(request, kind):
    t = importers.TEMPLATES_BY_KIND.get(kind)
    if not t:
        raise Http404
    response = HttpResponse(t.csv_text(), content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{t.filename}"'
    return response
