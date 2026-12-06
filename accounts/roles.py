"""
User roles for the RLST LMS.

Each role is a Django "Group". A person can hold more than one role
(for example, the Dean may also teach a course). Groups and their
permissions are created automatically every time you run `migrate`
(see accounts/apps.py), so you never have to set them up by hand.

To change what a role may do, edit ROLE_PERMISSIONS below and run
`python manage.py migrate` again.
"""

STUDENT = "Student"
INSTRUCTOR = "Instructor"
ADVISOR = "Advisor"
DEAN = "Dean"
ADMINISTRATOR = "Administrator"
BUSINESS_OFFICE = "Business Office"

ALL_ROLES = [STUDENT, INSTRUCTOR, ADVISOR, DEAN, ADMINISTRATOR, BUSINESS_OFFICE]

# Roles that work on the staff side (the admin screens). Adding someone to
# one of these roles turns on their "staff status" automatically.
STAFF_ROLES = {INSTRUCTOR, ADVISOR, DEAN, ADMINISTRATOR, BUSINESS_OFFICE}


def _perms(app_model_pairs, actions):
    return [f"{app}.{action}_{model}" for app, model in app_model_pairs for action in actions]


ACADEMIC_MODELS = [
    ("academics", "program"),
    ("academics", "programrequirement"),
    ("academics", "course"),
    ("academics", "prerequisite"),
    ("academics", "term"),
]
STUDENT_MODELS = [
    ("students", "student"),
    ("students", "programenrollment"),
]
ALL_ACTIONS = ["add", "change", "delete", "view"]

# "app_label.codename" permission strings for each role.
ROLE_PERMISSIONS = {
    # Manages records day to day.
    ADMINISTRATOR: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS, ALL_ACTIONS)
        + _perms([("accounts", "user")], ["add", "change", "view"])
    ),
    # Enters each term's first class date and manages prerequisites (with overrides later).
    DEAN: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS, ["view"])
        + _perms([("academics", "term")], ["add", "change"])
        + _perms([("academics", "prerequisite")], ["add", "change", "delete"])
    ),
    # Looks up students and their programs.
    ADVISOR: _perms(ACADEMIC_MODELS + STUDENT_MODELS, ["view"]),
    # Sees the course catalog and terms. Rosters and grades come in Phase 3.
    INSTRUCTOR: _perms(ACADEMIC_MODELS, ["view"]),
    # Sees students and programs. Billing comes in Phase 2.
    BUSINESS_OFFICE: _perms(ACADEMIC_MODELS + STUDENT_MODELS, ["view"]),
    # Students use the student portal, not the admin screens.
    STUDENT: [],
}
