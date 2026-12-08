from django.apps import AppConfig


class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "billing"
    verbose_name = "Billing and student accounts"

    def ready(self):
        from . import signals  # noqa: F401  (bills flat-price programs such as Chaplaincy)
