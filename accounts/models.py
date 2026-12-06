from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    A person who can sign in: student, instructor, advisor, Dean, administrator...

    Roles are Django Groups (see accounts/roles.py). Use `user.has_role("Dean")`
    to check one.
    """

    phone = models.CharField(max_length=30, blank=True)

    def has_role(self, role_name):
        return self.groups.filter(name=role_name).exists()

    @property
    def role_names(self):
        return list(self.groups.order_by("name").values_list("name", flat=True))

    def __str__(self):
        full_name = self.get_full_name()
        return f"{full_name} ({self.username})" if full_name else self.username
