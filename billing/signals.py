from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from students.models import ProgramEnrollment

from . import services


@receiver(post_save, sender=ProgramEnrollment)
def bill_flat_price_programs(sender, instance, created, **kwargs):
    """Chaplaincy ($3,000) is billed when the student enrolls, and refunded by the normal tiers if they withdraw."""
    if instance.program.flat_tuition is None:
        return
    if created:
        services.charge_flat_tuition(instance)
    elif instance.status == ProgramEnrollment.Status.WITHDRAWN:
        services.refund_flat_tuition(instance, timezone.localdate())
