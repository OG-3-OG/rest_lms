from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from accounts import roles
from accounts.models import User


class RoleTests(TestCase):
    def test_every_role_group_exists_after_migrate(self):
        self.assertEqual(set(Group.objects.values_list("name", flat=True)), set(roles.ALL_ROLES))

    def test_role_permissions(self):
        dean = Group.objects.get(name=roles.DEAN)
        self.assertTrue(dean.permissions.filter(codename="change_term").exists())
        self.assertFalse(dean.permissions.filter(codename="delete_student").exists())
        self.assertTrue(Group.objects.get(name=roles.ADMINISTRATOR).permissions.filter(codename="delete_student").exists())
        self.assertFalse(Group.objects.get(name=roles.STUDENT).permissions.exists())

    def test_staff_role_turns_on_staff_status(self):
        user = User.objects.create_user("dean1", password="x-long-password")
        user.groups.add(Group.objects.get(name=roles.DEAN))
        user.refresh_from_db()
        self.assertTrue(user.is_staff)
        self.assertTrue(user.has_role(roles.DEAN))
        self.assertTrue(user.has_perm("academics.change_term"))

    def test_student_role_is_not_staff(self):
        user = User.objects.create_user("stu1", password="x-long-password")
        user.groups.add(Group.objects.get(name=roles.STUDENT))
        user.refresh_from_db()
        self.assertFalse(user.is_staff)


class LoginTests(TestCase):
    def test_home_requires_login(self):
        response = self.client.get(reverse("home"))
        self.assertRedirects(response, f"{reverse('login')}?next=/")

    def test_login_page_and_sign_in(self):
        User.objects.create_user("someone", password="x-long-password", first_name="Pat")
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
        response = self.client.post(reverse("login"), {"username": "someone", "password": "x-long-password"}, follow=True)
        self.assertContains(response, "Welcome, Pat")

    def test_dean_can_open_staff_screens(self):
        user = User.objects.create_user("dean2", password="x-long-password")
        user.groups.add(Group.objects.get(name=roles.DEAN))
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("admin:academics_term_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:students_student_changelist")).status_code, 200)
        # The Dean can view students but not delete them.
        self.assertEqual(self.client.get(reverse("admin:students_student_add")).status_code, 403)
