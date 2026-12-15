from django import forms

from academics.models import Course, Term

from .models import MasterAssignment, MasterCourse, MasterGradeCategory, MasterMaterial
from .syllabus_import import SUPPORTED


class MasterCourseForm(forms.ModelForm):
    class Meta:
        model = MasterCourse
        fields = [
            "is_ready", "welcome", "description", "objectives", "required_texts", "policies", "syllabus", "syllabus_file",
            "lock_description", "lock_objectives", "lock_required_texts", "lock_policies", "lock_syllabus", "lock_grading",
        ]
        widgets = {
            "welcome": forms.Textarea(attrs={"rows": 3}),
            "description": forms.Textarea(attrs={"rows": 4}),
            "objectives": forms.Textarea(attrs={"rows": 6}),
            "required_texts": forms.Textarea(attrs={"rows": 4}),
            "policies": forms.Textarea(attrs={"rows": 6}),
            "syllabus": forms.Textarea(attrs={"rows": 16}),
        }

    TEXT_FIELDS = ["welcome", "description", "objectives", "required_texts", "policies", "syllabus", "syllabus_file"]
    LOCK_FIELDS = ["lock_description", "lock_objectives", "lock_required_texts", "lock_policies", "lock_syllabus", "lock_grading"]


class MasterGradeCategoryForm(forms.ModelForm):
    class Meta:
        model = MasterGradeCategory
        fields = ["name", "weight"]


class MasterMaterialForm(forms.ModelForm):
    class Meta:
        model = MasterMaterial
        fields = ["title", "week", "description", "file", "link", "is_locked"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class MasterAssignmentForm(forms.ModelForm):
    class Meta:
        model = MasterAssignment
        fields = [
            "title", "category", "points", "due_week", "instructions", "file",
            "accepts_submissions", "closes_at_due_date", "is_final_exam", "is_locked",
        ]
        widgets = {"instructions": forms.Textarea(attrs={"rows": 8})}

    def __init__(self, *args, master, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.master = master
        self.fields["category"].queryset = master.grade_categories.all()
        if not master.grade_categories.exists():
            del self.fields["category"]


class SyllabusUploadForm(forms.Form):
    SYLLABUS, MATERIAL = "syllabus", "material"
    file = forms.FileField(label="File", help_text="Word (.docx), PDF, PowerPoint (.pptx) or text. One course per file.")
    kind = forms.ChoiceField(
        label="What is it?", initial=SYLLABUS, widget=forms.RadioSelect,
        choices=[(SYLLABUS, "A syllabus or course outline: read it into the master's syllabus"),
                 (MATERIAL, "A course material (slides, a reading, a handout): add it to the master's materials")],
    )
    course = forms.ModelChoiceField(
        Course.objects.filter(is_active=True).order_by("subject", "number"), required=False,
        label="Course (optional)",
        help_text="Leave blank to find the course in the file: a code like BTH 1200, or the course title.",
    )
    week = forms.IntegerField(required=False, min_value=1, max_value=12, label="Week (materials only, optional)")
    required = forms.BooleanField(required=False, label="Required material (instructors can't change or remove it)")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        name = upload.name.lower()
        if not name.endswith(SUPPORTED):
            if name.endswith(".doc"):
                raise forms.ValidationError("Old Word (.doc) files can't be read. Open it in Word and save it as .docx.")
            raise forms.ValidationError("Use a Word (.docx), PDF, or text file.")
        if upload.size > 20 * 1024 * 1024:
            raise forms.ValidationError("Files can be at most 20 MB.")
        return upload


class CopyTermForm(forms.Form):
    from_term = forms.ModelChoiceField(Term.objects.all(), label="Copy sections from")
    to_term = forms.ModelChoiceField(Term.objects.all(), label="Into")
    keep_instructors = forms.BooleanField(required=False, initial=True, label="Keep the same instructors")

    def clean(self):
        data = super().clean()
        if data.get("from_term") and data.get("from_term") == data.get("to_term"):
            raise forms.ValidationError("Choose two different terms.")
        return data
