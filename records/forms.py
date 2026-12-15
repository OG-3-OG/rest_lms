from django import forms

from .models import TermStanding, TranscriptRequest


class TranscriptRequestForm(forms.ModelForm):
    agree = forms.BooleanField(
        label="I authorize Redeeming Love School of Theology to release my transcript as requested above.",
    )

    class Meta:
        model = TranscriptRequest
        fields = ["kind", "copies", "delivery", "recipient_name", "recipient_address", "recipient_email", "signature"]
        labels = {
            "kind": "Transcript",
            "recipient_name": "Send to (school, employer or person)",
            "signature": "Signature (type your full name)",
        }
        help_texts = {
            "recipient_name": "Required for an official transcript. Leave blank for an unofficial one sent to you.",
            "recipient_address": "For mail. Leave blank to use the address on your record (unofficial only).",
            "recipient_email": "For email. Leave blank to use your own email (unofficial only).",
        }
        widgets = {
            "kind": forms.RadioSelect,
            "recipient_address": forms.Textarea(attrs={"rows": 3}),
            "copies": forms.NumberInput(attrs={"min": 1, "max": 10}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = TranscriptRequest.Kind.choices  # no blank choice


class DeanDecisionForm(forms.Form):
    decision = forms.ChoiceField(choices=TermStanding.Decision.choices)
    note = forms.CharField(max_length=255, required=False)
