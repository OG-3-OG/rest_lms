"""
Apply the Incomplete rules. Run once a day (e.g. from cron or the host's scheduler):

    python manage.py process_incompletes

- An I with no extension turns into the earned grade after its deadline
  (2 weeks after the term ends).
- An I whose Dean extension has run out stays I, and the course must be retaken.
"""

from django.core.management.base import BaseCommand

from teaching import services


class Command(BaseCommand):
    help = "Turn expired Incompletes into the earned grade (or close them if a Dean extension ran out)."

    def handle(self, *args, **options):
        converted, expired = services.process_incompletes()
        self.stdout.write(self.style.SUCCESS(
            f"{converted} Incomplete(s) changed to the earned grade; {expired} extension(s) ran out (grade stays I)."
        ))
