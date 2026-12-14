from django.contrib import admin, messages
from django.utils import timezone

from . import services
from .models import Hold, Override, Registration, RegistrationSettings, Section


@admin.register(RegistrationSettings)
class RegistrationSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not RegistrationSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        # Only one row: go straight to it.
        from django.shortcuts import redirect
        return redirect("admin:registration_registrationsettings_change", RegistrationSettings.load().pk)


class RosterInline(admin.TabularInline):
    model = Registration
    extra = 0
    can_delete = False
    fields = ("student", "credits", "is_audit", "status", "grade", "requested_on")
    readonly_fields = fields
    verbose_name_plural = "roster"

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "instructor", "delivery", "meeting_days", "meeting_time", "capacity", "seats_taken", "is_cancelled")
    list_filter = ("term", "delivery", "is_cancelled")
    search_fields = ("course__code", "course__title")
    autocomplete_fields = ("course",)
    readonly_fields = ("is_cancelled", "cancelled_on")
    fieldsets = (
        (None, {"fields": ("term", "course", "section_code", "instructor", "capacity", "allow_audit")}),
        ("When and where", {"fields": ("delivery", "meeting_days", "meeting_time", "room")}),
        ("Zoom", {"fields": ("zoom_url", "zoom_meeting_id", "zoom_passcode")}),
        ("Cancelled", {"fields": ("is_cancelled", "cancelled_on")}),
    )
    inlines = [RosterInline]
    actions = ["cancel_sections"]

    @admin.display(description="Seats taken")
    def seats_taken(self, obj):
        return obj.seats_taken

    @admin.action(description="Cancel the selected sections (students are removed and refunded in full)")
    def cancel_sections(self, request, queryset):
        if not request.user.has_perm("registration.change_section"):
            self.message_user(request, "You may not cancel sections.", messages.ERROR)
            return
        for section in queryset.filter(is_cancelled=False):
            count = services.cancel_section(section, request.user)
            self.message_user(request, f"Cancelled {section}; {count} student(s) removed and refunded.")


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    """Staff view of registrations. Students register on the Register page; advisors and the Dean use their pages."""

    list_display = ("student", "section", "credits", "is_audit", "status", "grade", "requested_on", "drop_requested_on")
    list_filter = ("status", "section__term", "is_audit", "is_retake")
    search_fields = ("student__student_number", "student__user__last_name", "student__user__first_name", "section__course__code")
    readonly_fields = (
        "student", "section", "credits", "is_audit", "status", "is_retake", "requested_on", "requested_by",
        "approved_by", "approved_at", "advisor_note", "drop_requested_on", "drop_reason", "drop_decided_by",
        "drop_decided_at", "created_at", "updated_at",
    )
    fields = readonly_fields[:6] + ("grade",) + readonly_fields[6:]

    def get_readonly_fields(self, request, obj=None):
        # Grades are given on the course pages (Final grades) and changed on the grade-change page,
        # which logs who changed what and why. Only a superuser can edit one here (e.g. to load old records).
        if request.user.is_superuser:
            return self.readonly_fields
        return self.readonly_fields + ("grade",)

    def has_add_permission(self, request):
        return False  # use the Register page so every rule and charge applies

    def has_delete_permission(self, request, obj=None):
        return False  # drops and withdrawals keep the history


@admin.register(Hold)
class HoldAdmin(admin.ModelAdmin):
    list_display = ("student", "kind", "reason", "blocks_registration", "placed_on", "released_on")
    list_filter = ("kind", "blocks_registration", ("released_on", admin.EmptyFieldListFilter))
    search_fields = ("student__student_number", "student__user__last_name", "reason")
    autocomplete_fields = ("student",)
    readonly_fields = ("placed_by",)
    actions = ["release"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.placed_by = request.user
        super().save_model(request, obj, form, change)

    @admin.action(description="Release the selected holds today")
    def release(self, request, queryset):
        count = queryset.filter(released_on__isnull=True).update(released_on=timezone.localdate())
        self.message_user(request, f"Released {count} hold(s).")


@admin.register(Override)
class OverrideAdmin(admin.ModelAdmin):
    list_display = ("student", "kind", "course", "term", "reason", "granted_by", "granted_on")
    list_filter = ("kind", "term")
    search_fields = ("student__student_number", "student__user__last_name", "reason")
    autocomplete_fields = ("student", "course")
    readonly_fields = ("granted_by",)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.granted_by = request.user
        super().save_model(request, obj, form, change)
