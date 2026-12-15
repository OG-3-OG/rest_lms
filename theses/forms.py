from django import forms


class SubmitForm(forms.Form):
    proposed_title = forms.CharField(max_length=300, required=False, label="Proposed title")
    file = forms.FileField(required=False, help_text="PDF or Word file.")
    note = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Note to the reviewer")

    def __init__(self, *args, stage=None, **kwargs):
        super().__init__(*args, **kwargs)
        if stage is not None:
            if not stage.asks_for_title:
                del self.fields["proposed_title"]
            else:
                self.fields["proposed_title"].required = True
            self.fields["file"].required = stage.needs_file


class DecisionForm(forms.Form):
    feedback = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Comments for the student")
