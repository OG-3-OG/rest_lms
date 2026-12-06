from django.contrib import admin

from .models import Course, Prerequisite, Program, ProgramRequirement, Term


class ProgramRequirementInline(admin.TabularInline):
    model = ProgramRequirement
    extra = 0
    fields = ("year", "kind", "course", "min_credits", "max_credits", "sort_order")
    autocomplete_fields = ("course",)


@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "level", "credits_required", "cumulative_credits_required", "is_active")
    list_filter = ("level", "is_active")
    search_fields = ("name", "code")
    inlines = [ProgramRequirementInline]


class PrerequisiteInline(admin.TabularInline):
    model = Prerequisite
    fk_name = "course"
    extra = 0
    filter_horizontal = ("satisfied_by", "waived_for_programs")
    verbose_name = "prerequisite (met by passing any one of the chosen courses)"


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "credits_display", "is_graduate", "is_active")
    list_filter = ("subject", "is_active")
    search_fields = ("code", "title", "description")
    filter_horizontal = ("equivalent_courses",)
    readonly_fields = ("code",)
    fields = ("subject", "number", "code", "title", "description", "min_credits", "max_credits", "equivalent_courses", "is_active")
    inlines = [PrerequisiteInline]

    @admin.display(description="Credits")
    def credits_display(self, obj):
        return obj.credits_display

    @admin.display(description="Graduate", boolean=True)
    def is_graduate(self, obj):
        return obj.is_graduate


@admin.register(Prerequisite)
class PrerequisiteAdmin(admin.ModelAdmin):
    list_display = ("__str__", "notes")
    search_fields = ("course__code", "course__title")
    autocomplete_fields = ("course",)
    filter_horizontal = ("satisfied_by", "waived_for_programs")


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ("__str__", "first_class_date", "drop_deadline", "withdraw_deadline", "end_date")
    list_filter = ("season", "year")
    readonly_fields = (
        "end_date", "drop_deadline", "late_registration_deadline",
        "midterm_week_start", "withdraw_deadline", "incomplete_deadline",
    )
    fieldsets = (
        (None, {"fields": ("season", "year", "first_class_date", "registration_night")}),
        ("Dates worked out from the first class date", {"fields": readonly_fields}),
    )
