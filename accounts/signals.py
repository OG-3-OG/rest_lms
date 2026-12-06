from django.contrib.auth.models import Group, Permission
from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from .models import User
from .roles import ROLE_PERMISSIONS, STAFF_ROLES


def sync_role_groups(**kwargs):
    """Create each role's Group and give it exactly the permissions in roles.py."""
    for role_name, perm_strings in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=role_name)
        perms = []
        for perm_string in perm_strings:
            app_label, codename = perm_string.split(".")
            try:
                perms.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
            except Permission.DoesNotExist:
                # Happens part-way through the first migrate; a later app's run fills it in.
                pass
        group.permissions.set(perms)


@receiver(m2m_changed, sender=User.groups.through)
def turn_on_staff_status_for_staff_roles(sender, instance, action, **kwargs):
    """Anyone given a staff role (Dean, Advisor, ...) can open the admin screens."""
    if action != "post_add" or not isinstance(instance, User):
        return
    if not instance.is_staff and instance.groups.filter(name__in=STAFF_ROLES).exists():
        instance.is_staff = True
        instance.save(update_fields=["is_staff"])
