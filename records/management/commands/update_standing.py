from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from academics.models import Term
from records import services


class Command(BaseCommand):
    help = (
        "Works out academic standing (good, probation, referred to the Dean) for terms that have ended. "
        "Run it daily, or after final grades are in. Dean decisions are kept."
    )

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=400, help="Only terms that ended within this many days (default 400).")

    def handle(self, *args, **options):
        today = timezone.localdate()
        terms = [t for t in Term.objects.filter(first_class_date__isnull=False).order_by("first_class_date")
                 if t.end_date < today and t.end_date >= today - timedelta(days=options["days"])]
        for term in terms:  # oldest first, so each term sees the one before it
            counts = services.update_standing(term)
            self.stdout.write(f"{term}: {counts['good']} good, {counts['probation']} probation, "
                              f"{counts['dean_review']} referred to the Dean.")
        if not terms:
            self.stdout.write("No ended terms to work out.")
