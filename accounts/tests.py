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


class StaffScreenTests(TestCase):
    """Every staff screen opens for a superuser (catches broken admin settings)."""

    def test_admin_pages_open(self):
        from django.contrib import admin

        self.client.force_login(User.objects.create_superuser("root", password="a-long-test-password"))
        for model, model_admin in admin.site._registry.items():
            info = (model._meta.app_label, model._meta.model_name)
            for view in ("changelist", "add"):
                if view == "add" and not model_admin.has_add_permission(type("R", (), {"user": User.objects.get(username="root")})()):
                    continue
                response = self.client.get(reverse(f"admin:{info[0]}_{info[1]}_{view}"), follow=True)
                self.assertEqual(response.status_code, 200, f"{info} {view}")

    def test_phase2_role_permissions(self):
        dean = User.objects.create_user("d", password="a-long-test-password")
        dean.groups.add(Group.objects.get(name=roles.DEAN))
        advisor = User.objects.create_user("a", password="a-long-test-password")
        advisor.groups.add(Group.objects.get(name=roles.ADVISOR))
        bursar = User.objects.create_user("b", password="a-long-test-password")
        bursar.groups.add(Group.objects.get(name=roles.BUSINESS_OFFICE))
        self.assertTrue(dean.has_perm("registration.decide_drop"))
        self.assertTrue(dean.has_perm("registration.add_override"))
        self.assertTrue(advisor.has_perm("registration.approve_registration"))
        self.assertFalse(advisor.has_perm("registration.decide_drop"))
        self.assertTrue(bursar.has_perm("billing.add_accountentry"))
        self.assertFalse(bursar.has_perm("billing.change_accountentry"))
        self.assertFalse(advisor.has_perm("billing.view_accountentry"))


class SidebarTests(TestCase):
    """The sidebar shows only the links a role may use, and highlights the current page."""

    def test_dean_sees_office_links_and_current_page(self):
        user = User.objects.create_user("dean3", password="x-long-password", is_staff=True)
        user.groups.add(Group.objects.get(name=roles.DEAN))
        self.client.force_login(user)
        page = self.client.get(reverse("teaching:flags"))
        groups = {g["heading"]: [i["label"] for i in g["items"]] for g in page.context["nav_groups"]}
        self.assertIn("Attendance flags", groups["Faculty & office"])
        self.assertIn("Staff screens", groups["Administration"])
        self.assertNotIn("Import data", groups["Administration"])
        active = [i["label"] for g in page.context["nav_groups"] for i in g["items"] if i["active"]]
        self.assertEqual(active, ["Attendance flags"])  # not "My courses", whose address is a prefix
        self.assertContains(page, "img/rlst-logo.png")

    def test_signed_out_pages_have_no_sidebar(self):
        page = self.client.get(reverse("login"))
        self.assertNotContains(page, 'class="sidebar"')
        self.assertContains(page, "img/rlst-logo.png")
