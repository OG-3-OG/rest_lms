from django.apps import AppConfig
from django.db.models.signals import post_migrate


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
    verbose_name = "Accounts and roles"

    def ready(self):
        from . import signals  # noqa: F401  (connects the role signal)

        # Runs after `migrate` finishes each app, so the last run sees every permission.
        post_migrate.connect(signals.sync_role_groups, dispatch_uid="rlst_sync_role_groups")
