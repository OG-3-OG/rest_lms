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
    ("students", "transfercredit"),
]
SECTION = [("registration", "section")]
REGISTRATION = [("registration", "registration")]
HOLD = [("registration", "hold")]
OVERRIDE = [("registration", "override")]
REGISTRATION_SETTINGS = [("registration", "registrationsettings")]
LEDGER = [("billing", "accountentry"), ("billing", "paymentplan"), ("billing", "payout")]
PRICE_TABLES = [("billing", "tuitionband"), ("billing", "feetype"), ("billing", "refundtier"), ("billing", "billingsettings")]
ONLINE_PAYMENTS = [("billing", "onlinepayment")]
ALL_ACTIONS = ["add", "change", "delete", "view"]

APPROVE_ADVISEES = "registration.approve_registration"
APPROVE_ANY = "registration.approve_any_registration"
DECIDE_DROPS = "registration.decide_drop"

# "app_label.codename" permission strings for each role.
ROLE_PERMISSIONS = {
    # Manages records day to day: sections, registrations (grades until Phase 3), holds.
    ADMINISTRATOR: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + SECTION + HOLD, ALL_ACTIONS)
        + _perms([("accounts", "user")], ["add", "change", "view"])
        + _perms(REGISTRATION, ["change", "view"])
        + _perms(OVERRIDE + REGISTRATION_SETTINGS + LEDGER + PRICE_TABLES + ONLINE_PAYMENTS, ["view"])
        + [APPROVE_ANY]
    ),
    # Enters each term's first class date, manages prerequisites, sets up sections,
    # grants overrides, approves drops and withdrawals, and sets the registration rules.
    DEAN: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + REGISTRATION + HOLD, ["view"])
        + _perms([("academics", "term")], ["add", "change"])
        + _perms([("academics", "prerequisite")], ["add", "change", "delete"])
        + _perms(SECTION, ["add", "change", "view"])
        + _perms(OVERRIDE, ALL_ACTIONS)
        + _perms(REGISTRATION_SETTINGS, ["change", "view"])
        + [APPROVE_ANY, DECIDE_DROPS]
    ),
    # Looks up students and approves their advisees' registrations.
    ADVISOR: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + SECTION + REGISTRATION + HOLD, ["view"])
        + [APPROVE_ADVISEES]
    ),
    # Sees the course catalog, terms and section rosters. Grades come in Phase 3.
    INSTRUCTOR: _perms(ACADEMIC_MODELS + SECTION + REGISTRATION, ["view"]),
    # Runs student accounts: fees, payments, refunds, payment plans, prices, financial holds.
    BUSINESS_OFFICE: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + SECTION + REGISTRATION + ONLINE_PAYMENTS, ["view"])
        + _perms(LEDGER, ["add", "view"])
        + _perms([("billing", "paymentplan")], ["change", "delete"])
        + _perms(PRICE_TABLES, ["add", "change", "view"])
        + _perms(HOLD, ALL_ACTIONS)
    ),
    # Students use the student portal, not the admin screens.
    STUDENT: [],
}
