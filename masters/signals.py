from django.db.models.signals import post_save
from django.dispatch import receiver

from registration.models import Section

from . import services


@receiver(post_save, sender=Section, dispatch_uid="rlst_copy_master_into_section")
def copy_master_into_section(sender, instance, raw=False, **kwargs):
    """A section set up (or given an instructor) for a term that hasn't started gets the master course."""
    if raw:  # loading fixtures
        return
    services.maybe_copy_on_save(instance)
