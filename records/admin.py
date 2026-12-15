from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import RecordsSettings, TermStanding, TranscriptRequest


@admin.register(RecordsSettings)
class RecordsSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Academic probation", {"fields": (
            "probation_credit_threshold", "probation_gpa_below_threshold", "probation_gpa",
        )}),
        ("Referral to the Dean (dismissal review)", {"fields": (
            "dismissal_review_credits", "dismissal_review_gpa", "probation_min_improvement",
        )}),
        ("Graduation", {"fields": (
            "graduation_min_gpa", "cum_laude_gpa", "magna_cum_laude_gpa", "summa_cum_laude_gpa", "honors_for_certificates",
        )}),
        ("Transcripts", {"fields": (
            "transcripts_need_zero_balance", "show_record_during_hold", "school_address", "registrar_title",
        )}),
    )

    def has_add_permission(self, request):
        return not RecordsSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TermStanding)
class TermStandingAdmin(admin.ModelAdmin):
    list_display = ("student", "term", "term_gpa", "cumulative_gpa", "credits_attempted", "standing", "dean_decision")
    list_filter = ("standing", "dean_decision", "term")
    search_fields = ("student__student_number", "student__user__first_name", "student__user__last_name")
    readonly_fields = (
        "student", "term", "term_gpa", "cumulative_gpa", "credits_attempted", "credits_earned", "standing", "reason",
        "updated_at", "dean_decision", "dean_note", "decided_by", "decided_on",
    )

    def has_add_permission(self, request):
        return False


@admin.register(TranscriptRequest)
class TranscriptRequestAdmin(admin.ModelAdmin):
    list_display = ("requested_at", "student", "kind", "copies", "delivery", "recipient_name", "status", "open_queue")
    list_filter = ("status", "kind", "delivery")
    search_fields = ("student__student_number", "student__user__first_name", "student__user__last_name", "recipient_name")
    readonly_fields = (
        "student", "kind", "copies", "delivery", "recipient_name", "recipient_address", "recipient_email", "signature",
        "requested_at", "requested_by", "fee_entry", "status", "issued_at", "issued_by", "verification_code", "pdf",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="")
    def open_queue(self, obj):
        return format_html('<a href="{}">Transcript requests page</a>', reverse("records:requests"))
