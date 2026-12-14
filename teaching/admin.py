"""
Staff screens for teaching records. Instructors do their day-to-day work on the
course pages (/courses/); these screens are for the Dean and Administrator to
look things up and to change the teaching settings.
"""

from django.contrib import admin
from django.shortcuts import redirect

from .models import (
    Announcement, Assignment, Attendance, AttendanceFlag, ClassSession, CoursePage, FinalGradeSubmission, GradeChange,
    Incomplete, Material, Submission, TeachingSettings,
)


@admin.register(TeachingSettings)
class TeachingSettingsAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Letter-grade scale (percents round to the nearest whole number)", {"fields": ("a_min", "b_min", "c_min", "d_min")}),
        ("Attendance", {"fields": ("absence_flag_at", "excused_absences_count", "late_counts_as_present")}),
        ("Assignments and grades", {"fields": ("accept_late_submissions", "instructors_can_change_submitted_grades", "max_upload_mb")}),
    )

    def has_add_permission(self, request):
        return not TeachingSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        return redirect("admin:teaching_teachingsettings_change", TeachingSettings.load().pk)


class ReadOnlyAdmin(admin.ModelAdmin):
    """History that is only changed through the course pages, so every rule and log entry applies."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CoursePage)
class CoursePageAdmin(admin.ModelAdmin):
    list_display = ("section", "office_hours", "updated_at")
    list_filter = ("section__term",)
    search_fields = ("section__course__code", "section__course__title")
    raw_id_fields = ("section",)


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "section", "posted_by", "posted_at")
    list_filter = ("section__term",)
    search_fields = ("title", "section__course__code")
    raw_id_fields = ("section",)
    readonly_fields = ("posted_by",)


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ("title", "section", "week", "is_visible", "posted_at")
    list_filter = ("section__term", "is_visible")
    search_fields = ("title", "section__course__code")
    raw_id_fields = ("section",)
    readonly_fields = ("posted_by", "file_name")


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("title", "section", "category", "points", "due_at", "is_final_exam", "is_published")
    list_filter = ("section__term", "is_final_exam", "is_published")
    search_fields = ("title", "section__course__code")
    raw_id_fields = ("section", "category")


@admin.register(Submission)
class SubmissionAdmin(ReadOnlyAdmin):
    list_display = ("registration", "assignment", "submitted_at", "is_late", "score", "is_excused", "graded_by")
    list_filter = ("assignment__section__term", "is_late")
    search_fields = ("registration__student__student_number", "registration__student__user__last_name", "assignment__title")


@admin.register(ClassSession)
class ClassSessionAdmin(admin.ModelAdmin):
    list_display = ("section", "date", "topic")
    list_filter = ("section__term",)
    raw_id_fields = ("section",)


@admin.register(Attendance)
class AttendanceAdmin(ReadOnlyAdmin):
    list_display = ("registration", "session", "status", "recorded_by", "recorded_at")
    list_filter = ("status", "session__section__term")
    search_fields = ("registration__student__student_number", "registration__student__user__last_name")


@admin.register(AttendanceFlag)
class AttendanceFlagAdmin(ReadOnlyAdmin):
    list_display = ("registration", "absences", "raised_on", "outcome", "reviewed_by")
    list_filter = ("outcome",)


@admin.register(FinalGradeSubmission)
class FinalGradeSubmissionAdmin(admin.ModelAdmin):
    """Deleting one re-opens final grade entry for that section (the grades already given stay until resubmitted)."""

    list_display = ("section", "submitted_by", "submitted_at")
    list_filter = ("section__term",)
    readonly_fields = ("section", "submitted_by", "submitted_at")

    def has_add_permission(self, request):
        return False


@admin.register(GradeChange)
class GradeChangeAdmin(ReadOnlyAdmin):
    list_display = ("registration", "old_grade", "new_grade", "percent", "reason", "changed_by", "changed_at")
    list_filter = ("new_grade",)
    search_fields = ("registration__student__student_number", "registration__student__user__last_name")


@admin.register(Incomplete)
class IncompleteAdmin(ReadOnlyAdmin):
    list_display = ("registration", "earned_grade", "deadline", "extended_until", "resolved_on", "resolution")
    list_filter = ("resolved_on",)
