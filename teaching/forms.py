from django import forms

from registration.models import Section

from .models import Announcement, Assignment, ClassSession, CoursePage, GradeCategory, Material


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class CoursePageForm(forms.ModelForm):
    class Meta:
        model = CoursePage
        fields = ["welcome", "syllabus", "syllabus_file", "office_hours", "contact"]
        widgets = {"welcome": forms.Textarea(attrs={"rows": 4}), "syllabus": forms.Textarea(attrs={"rows": 16})}


class ZoomForm(forms.ModelForm):
    class Meta:
        model = Section
        fields = ["zoom_url", "zoom_meeting_id", "zoom_passcode"]


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 6})}


class MaterialForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = ["title", "week", "description", "file", "link", "is_visible"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class GradeCategoryForm(forms.ModelForm):
    class Meta:
        model = GradeCategory
        fields = ["name", "weight"]


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = [
            "title", "category", "points", "due_at", "instructions", "file",
            "accepts_submissions", "closes_at_due_date", "is_final_exam", "is_published",
        ]
        widgets = {"due_at": DateTimeInput(), "instructions": forms.Textarea(attrs={"rows": 8})}

    def __init__(self, *args, section, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.section = section
        self.fields["category"].queryset = section.grade_categories.all()
        self.fields["due_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        if not section.grade_categories.exists():
            del self.fields["category"]


class ClassSessionForm(forms.ModelForm):
    class Meta:
        model = ClassSession
        fields = ["date", "topic", "recording_link"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, section, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.section = section

    def validate_unique(self):
        # section isn't a form field, so check the one-session-per-day rule by hand.
        super().validate_unique()
        date = self.cleaned_data.get("date")
        qs = ClassSession.objects.filter(section=self.instance.section, date=date).exclude(pk=self.instance.pk)
        if date and qs.exists():
            self.add_error("date", "There is already a class on this day.")


class SubmissionForm(forms.Form):
    text = forms.CharField(widget=forms.Textarea(attrs={"rows": 8}), required=False, label="Your answer")
    file = forms.FileField(required=False, label="Upload a file")
