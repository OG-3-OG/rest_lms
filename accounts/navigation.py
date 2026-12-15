"""Sidebar navigation for the site layout (templates/base.html).

Each signed-in user sees only the links their role allows, grouped under short headings.
Add a new page to the sidebar by adding a line to the right group below.
"""
from django.urls import reverse


def _student(user):
    try:
        return user.student
    except Exception:  # no Student row for this user
        return None


def navigation(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    perms = user.has_perm
    student = _student(user)

    learning = [("Home", "home"), ("My courses", "teaching:my_courses")]
    if student:
        learning += [
            ("Register", "registration:home"),
            ("My account", "billing:account"),
            ("My record", "records:mine"),
        ]
        if student.has_final_project:
            learning.append(("Thesis", "theses:mine"))

    office = []
    if perms("registration.approve_registration") or perms("registration.approve_any_registration"):
        office.append(("Approvals", "registration:advising"))
    if perms("registration.decide_drop"):
        office.append(("Drop requests", "registration:drops"))
    if perms("teaching.view_attendance_flags"):
        office.append(("Attendance flags", "teaching:flags"))
    if perms("teaching.change_final_grade"):
        office.append(("Incompletes", "teaching:incompletes"))
    if perms("records.view_any_record") or perms("records.view_advisee_record"):
        office.append(("Student records", "records:students"))
    if perms("records.issue_transcript"):
        office.append(("Transcript requests", "records:requests"))
    if perms("records.review_standing"):
        office.append(("Academic standing", "records:standing"))
    if perms("theses.approve_final_project") or perms("theses.view_any_final_project"):
        office.append(("Theses", "theses:review"))
    if perms("records.confer_degree"):
        office.append(("Graduation", "records:graduation"))
    if perms("masters.view_mastercourse"):
        office.append(("Master courses", "masters:list"))
    if perms("registration.add_section"):
        office.append(("Copy sections forward", "masters:copy_term"))

    admin = []
    if user.is_superuser:
        admin.append(("Import data", "dataimport:home"))
    if user.is_staff:
        admin.append(("Staff screens", "admin:index"))

    groups = []
    for heading, links in (("Learning", learning), ("Faculty & office", office), ("Administration", admin)):
        items = [{"label": label, "url": reverse(name), "active": False} for label, name in links]
        if items:
            groups.append({"heading": heading, "items": items})

    # Highlight the link whose address is the longest match for the current page
    # (so /courses/flags/ lights up "Attendance flags", not "My courses").
    path = request.path
    matches = [i for g in groups for i in g["items"] if path == i["url"] or (i["url"] != "/" and path.startswith(i["url"]))]
    if matches:
        max(matches, key=lambda i: len(i["url"]))["active"] = True
    return {"nav_groups": groups}
