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
TEACHING_RECORDS = [
    ("teaching", m) for m in (
        "coursepage", "announcement", "material", "assignment", "submission", "classsession",
        "attendance", "attendanceflag", "finalgradesubmission", "gradechange", "incomplete",
    )
]
TEACHING_SETTINGS = [("teaching", "teachingsettings")]
RECORDS = [("records", "termstanding"), ("records", "transcriptrequest")]
RECORDS_SETTINGS = [("records", "recordssettings")]
THESES = [("theses", "finalproject"), ("theses", "submission")]
THESIS_SETUP = [("theses", "stage"), ("theses", "thesissettings")]
MASTERS = [("masters", m) for m in ("mastercourse", "mastergradecategory", "mastermaterial", "masterassignment")]
ALL_ACTIONS = ["add", "change", "delete", "view"]

APPROVE_ADVISEES = "registration.approve_registration"
APPROVE_ANY = "registration.approve_any_registration"
DECIDE_DROPS = "registration.decide_drop"
MANAGE_ANY_SECTION = "teaching.manage_any_section"     # run any section's course page, gradebook and attendance
CHANGE_FINAL_GRADE = "teaching.change_final_grade"     # change a submitted grade; extend an Incomplete
VIEW_ATTENDANCE_FLAGS = "teaching.view_attendance_flags"
REOPEN_FINAL_GRADES = "teaching.delete_finalgradesubmission"
VIEW_ANY_RECORD = "records.view_any_record"            # any student's academic record, audit, transcript preview
VIEW_ADVISEE_RECORD = "records.view_advisee_record"    # advisees' records only
ISSUE_TRANSCRIPT = "records.issue_transcript"
REVIEW_STANDING = "records.review_standing"
CONFER_DEGREE = "records.confer_degree"
APPROVE_FINAL_PROJECT = "theses.approve_final_project"   # approve or return thesis/dissertation work
VIEW_ANY_FINAL_PROJECT = "theses.view_any_final_project"
OVERRIDE_MASTER_LOCKS = "masters.override_master_locks"  # change parts of a section that its master course locked

# "app_label.codename" permission strings for each role.
ROLE_PERMISSIONS = {
    # Manages records day to day: sections, registrations, holds, course pages; can correct grades.
    ADMINISTRATOR: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + SECTION + HOLD, ALL_ACTIONS)
        + _perms(TEACHING_RECORDS + TEACHING_SETTINGS, ["view"])
        + [MANAGE_ANY_SECTION, CHANGE_FINAL_GRADE, VIEW_ATTENDANCE_FLAGS, REOPEN_FINAL_GRADES]
        + _perms([("accounts", "user")], ["add", "change", "view"])
        + _perms(REGISTRATION, ["change", "view"])
        + _perms(OVERRIDE + REGISTRATION_SETTINGS + LEDGER + PRICE_TABLES + ONLINE_PAYMENTS, ["view"])
        + [APPROVE_ANY]
        # Records: the registrar's office. Issues transcripts, confers degrees, keeps transfer credit.
        + _perms(RECORDS + RECORDS_SETTINGS, ["view"])
        + [VIEW_ANY_RECORD, ISSUE_TRANSCRIPT, CONFER_DEGREE]
        # Theses and dissertations (catalog: the Administrator approves the title, draft and final copy).
        + _perms([("theses", "finalproject")], ["change", "view"])
        + _perms([("theses", "submission")], ["view"])
        + _perms(THESIS_SETUP, ["add", "change", "view"])
        + [APPROVE_FINAL_PROJECT, VIEW_ANY_FINAL_PROJECT]
        # Master courses: builds the school's official version of each course and decides what is locked.
        + _perms(MASTERS, ALL_ACTIONS)
        + [OVERRIDE_MASTER_LOCKS]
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
        # Teaching: oversees every section, changes submitted grades, extends Incompletes,
        # reviews attendance flags and sets the grade scale and attendance rules.
        + _perms(TEACHING_RECORDS, ["view"])
        + _perms(TEACHING_SETTINGS, ["change", "view"])
        + [MANAGE_ANY_SECTION, CHANGE_FINAL_GRADE, VIEW_ATTENDANCE_FLAGS, REOPEN_FINAL_GRADES]
        # Records: reviews probation and dismissal referrals, confers degrees, sets the records rules.
        + _perms(RECORDS, ["view"])
        + _perms(RECORDS_SETTINGS, ["change", "view"])
        + [VIEW_ANY_RECORD, REVIEW_STANDING, CONFER_DEGREE]
        # Follows every thesis and dissertation (the Administrator approves them).
        + _perms(THESES + THESIS_SETUP, ["view"])
        + [VIEW_ANY_FINAL_PROJECT]
        # Sees every master course and can change a locked part in a section when needed.
        + _perms(MASTERS, ["view"])
        + [OVERRIDE_MASTER_LOCKS]
    ),
    # Looks up students and approves their advisees' registrations.
    ADVISOR: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + SECTION + REGISTRATION + HOLD, ["view"])
        + [APPROVE_ADVISEES, VIEW_ADVISEE_RECORD]
    ),
    # Sees the course catalog, terms and section rosters. Runs their own sections on the
    # course pages (/courses/): syllabus, materials, assignments, gradebook, attendance, final grades.
    # That needs no permission here: the course pages check that they teach the section.
    # They can also read the master course of any course they teach (checked the same way).
    INSTRUCTOR: _perms(ACADEMIC_MODELS + SECTION + REGISTRATION, ["view"]),
    # Runs student accounts: fees, payments, refunds, payment plans, prices, financial holds.
    BUSINESS_OFFICE: (
        _perms(ACADEMIC_MODELS + STUDENT_MODELS + SECTION + REGISTRATION + ONLINE_PAYMENTS, ["view"])
        + _perms(LEDGER, ["add", "view"])
        + _perms([("billing", "paymentplan")], ["change", "delete"])
        + _perms(PRICE_TABLES, ["add", "change", "view"])
        + _perms(HOLD, ALL_ACTIONS)
        + _perms([("records", "transcriptrequest")], ["view"])
    ),
    # Students use the student portal, not the admin screens.
    STUDENT: [],
}
