from django.contrib import admin

from .models import ProgramEnrollment, Student, TransferCredit


class ProgramEnrollmentInline(admin.TabularInline):
    model = ProgramEnrollment
    extra = 0
    fields = ("program", "status", "start_term", "started_on", "completed_on")


class TransferCreditInline(admin.TabularInline):
    model = TransferCredit
    extra = 0
    fields = ("institution", "description", "course", "credits", "grade", "accepted_on")
    autocomplete_fields = ("course",)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("student_number", "last_name", "first_name", "status", "advisor", "programs")
    list_filter = ("status", "enrollments__program", "advisor")
    search_fields = ("student_number", "user__first_name", "user__last_name", "user__email", "user__username")
    autocomplete_fields = ("user",)
    readonly_fields = ("student_number", "created_at", "updated_at")
    inlines = [ProgramEnrollmentInline, TransferCreditInline]
    fieldsets = (
        (None, {"fields": ("user", "student_number", "status", "advisor")}),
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

    @admin.display(description="Active programs")
    def programs(self, obj):
        return ", ".join(e.program.code for e in obj.enrollments.all() if e.status == ProgramEnrollment.Status.ACTIVE) or "-"


@admin.register(ProgramEnrollment)
class ProgramEnrollmentAdmin(admin.ModelAdmin):
    list_display = ("student", "program", "status", "start_term", "started_on", "completed_on")
    list_filter = ("status", "program", "start_term")
    search_fields = ("student__student_number", "student__user__first_name", "student__user__last_name")
    autocomplete_fields = ("student",)
