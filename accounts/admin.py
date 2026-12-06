from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "first_name", "last_name", "email", "roles", "is_active", "is_staff")
    list_filter = ("groups", "is_active", "is_staff", "is_superuser")
    fieldsets = BaseUserAdmin.fieldsets + (("Contact", {"fields": ("phone",)}),)

    @admin.display(description="Roles")
    def roles(self, obj):
        return ", ".join(obj.role_names) or "-"

admin.site.site_header = "Redeeming Love School of Theology"
admin.site.site_title = "RLST LMS"
admin.site.index_title = "Staff administration"
