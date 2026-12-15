from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import ProgramEnrollment, Student, TransferCredit


class ProgramEnrollmentInline(admin.TabularInline):
    model = ProgramEnrollment
    extra = 0
    fields = ("program", "status", "start_term", "started_on", "final_project_approved_on", "completed_on", "honors")
    readonly_fields = ("honors",)


class TransferCreditInline(admin.TabularInline):
    model = TransferCredit
    extra = 0
    fields = ("source", "institution", "description", "course", "level", "credits", "grade", "accepted_on", "notes")
    autocomplete_fields = ("course",)


@admin.register(TransferCredit)
class TransferCreditAdmin(admin.ModelAdmin):
    list_display = ("student", "source", "institution", "description", "course", "credits", "grade", "accepted_on")
    list_filter = ("source", "level", "grade")
    search_fields = ("student__student_number", "student__user__last_name", "institution", "description")
    autocomplete_fields = ("student", "course")
    fields = ("student", "source", "institution", "description", "course", "level", "credits", "grade", "accepted_on",
              "notes", "evaluated_by")
    readonly_fields = ("evaluated_by",)

    def save_model(self, request, obj, form, change):
        if not obj.evaluated_by_id:
            obj.evaluated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("student_number", "last_name", "first_name", "status", "advisor", "programs")
    list_filter = ("status", "enrollments__program", "advisor")
    search_fields = ("student_number", "user__first_name", "user__last_name", "user__email", "user__username")
    autocomplete_fields = ("user",)
    readonly_fields = ("student_number", "academic_record", "created_at", "updated_at")
    inlines = [ProgramEnrollmentInline, TransferCreditInline]
    fieldsets = (
        (None, {"fields": ("user", "student_number", "status", "advisor", "academic_record")}),
        ("Personal", {"fields": ("date_of_birth", "address")}),
        ("Admissions", {"fields": ("applied_on", "admitted_on")}),
        ("Staff notes", {"fields": ("notes", "created_at", "updated_at")}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user", "advisor").prefetch_related("enrollments__program")

    @admin.display(ordering="user__last_name")
    def last_name(self, obj):
        return obj.user.last_name

    @admin.display(ordering="user__first_name")
    def first_name(self, obj):
        return obj.user.first_name

    @admin.display(description="Academic record")
    def academic_record(self, obj):
        if not obj.pk:
            return "-"
        return format_html('<a href="{}">Transcript, GPA and degree audit</a>', reverse("records:student", args=[obj.pk]))

    @admin.display(description="Active programs")
    def programs(self, obj):
        return ", ".join(e.program.code for e in obj.enrollments.all() if e.status == ProgramEnrollment.Status.ACTIVE) or "-"


@admin.register(ProgramEnrollment)
class ProgramEnrollmentAdmin(admin.ModelAdmin):
    list_display = ("student", "program", "status", "start_term", "started_on", "completed_on", "honors")
    readonly_fields = ("honors", "conferred_by")
    list_filter = ("status", "program", "start_term")
    search_fields = ("student__student_number", "student__user__first_name", "student__user__last_name")
    autocomplete_fields = ("student",)
