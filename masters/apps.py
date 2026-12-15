from django.apps import AppConfig


class MastersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "masters"
    verbose_name = "Master courses"

    def ready(self):
        from . import signals  # noqa: F401  (copies a ready master into new sections)
