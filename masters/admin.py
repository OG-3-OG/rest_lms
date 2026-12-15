"""Master courses are built on their own pages (/master-courses/). These staff screens are for looking things up."""

from django.contrib import admin

from .models import MasterAssignment, MasterCourse, MasterGradeCategory, MasterMaterial


class CategoryInline(admin.TabularInline):
    model = MasterGradeCategory
    extra = 0


class MaterialInline(admin.TabularInline):
    model = MasterMaterial
    extra = 0
    fields = ("week", "title", "link", "file", "is_locked")


class AssignmentInline(admin.TabularInline):
    model = MasterAssignment
    extra = 0
    fields = ("due_week", "title", "category", "points", "is_final_exam", "is_locked")


@admin.register(MasterCourse)
class MasterCourseAdmin(admin.ModelAdmin):
    list_display = ("course", "is_ready", "updated_at", "imported_from")
    list_filter = ("is_ready",)
    search_fields = ("course__code", "course__title")
    autocomplete_fields = ("course",)
    readonly_fields = ("imported_from", "updated_at", "updated_by")
    inlines = [CategoryInline, MaterialInline, AssignmentInline]
