from django.contrib import admin

from .models import FinalProject, Stage, Submission, ThesisSettings


@admin.register(ThesisSettings)
class ThesisSettingsAdmin(admin.ModelAdmin):
    fields = ("due_month", "due_day", "thesis_months", "dissertation_months", "max_upload_mb")

    def has_add_permission(self, request):
        return not ThesisSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Stage)
class StageAdmin(admin.ModelAdmin):
    list_display = ("kind", "order", "name", "days_before_due", "asks_for_title", "needs_file", "is_active")
    list_display_links = ("name",)
    list_filter = ("kind", "is_active")
    ordering = ("kind", "order")


class SubmissionInline(admin.TabularInline):
    model = Submission
    extra = 0
    can_delete = False
    fields = ("stage", "proposed_title", "file_name", "submitted_by", "submitted_at", "status", "decided_by", "decided_at", "feedback")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(FinalProject)
class FinalProjectAdmin(admin.ModelAdmin):
    list_display = ("enrollment", "kind", "title", "due_date", "status", "approved_on")
    list_filter = ("kind", "status")
    search_fields = ("title", "enrollment__student__student_number", "enrollment__student__user__last_name")
    readonly_fields = ("enrollment", "kind", "approved_on", "created_at")
    fields = ("enrollment", "kind", "title", "due_date", "status", "approved_on", "notes", "created_at")
    inlines = [SubmissionInline]

    def has_add_permission(self, request):
        return False  # made automatically for master's and doctoral enrollments
