"""
Programs, curricula and prerequisites from the RLST 2025-2028 catalog
(revised edition, with the policy decisions settled on 2026-12-06).

`python manage.py load_catalog` reads this file. Course titles, credits and
descriptions are in academics/data/courses.json.

No diplomas: RLST offers degrees and certificates only.
"""

# Shorthand used in the curricula below.
ELECTIVE = "elective"
NT_ELECTIVE = "nt_elective"
OT_ELECTIVE = "ot_elective"
GRADUATE_ELECTIVE = "graduate_elective"

PROGRAMS = [
    {
        "code": "SOM-CERT", "name": "School of Ministry Certificate", "level": "certificate",
        "credits_required": 30, "cumulative_credits_required": 30, "min_rlst_credits": 9,
        "description": "Credits count toward the Associate of Bible Theology. At least 9 credits must be earned at RLST (max 21 transfer).",
    },
    {
        "code": "CHAP-CERT", "name": "Chaplaincy Certificate", "level": "certificate",
        "credits_required": 27, "cumulative_credits_required": 27, "min_rlst_credits": 27,
        "accepts_transfer_credit": False, "flat_tuition": "3000.00",
        "description": "Prepares students for chaplain ministry. $3,000 flat at enrollment; payment plan allowed; no transfer credit. "
                       "Degree students who take these courses pay their per-credit rate.",
    },
    {
        "code": "BTH-AA", "name": "Associate of Bible Theology", "level": "associate",
        "credits_required": 72, "cumulative_credits_required": 72, "min_rlst_credits": 30,
    },
    {
        "code": "BTH-BA", "name": "Bachelor of Bible Theology", "level": "bachelor",
        "credits_required": 144, "cumulative_credits_required": 144, "min_rlst_credits": 30,
    },
    {
        "code": "RE-AA", "name": "Associate of Religious Education", "level": "associate",
        "credits_required": 72, "cumulative_credits_required": 72, "min_rlst_credits": 30,
    },
    {
        "code": "RE-BA", "name": "Bachelor of Religious Education", "level": "bachelor",
        "credits_required": 144, "cumulative_credits_required": 144, "min_rlst_credits": 30,
    },
    {
        "code": "MBT", "name": "Master of Bible Theology", "level": "master",
        "credits_required": 36, "cumulative_credits_required": 180, "min_rlst_credits": 30,
        "final_project": "thesis",
        "description": "The advisor sets 3-9 credits for each Specialized Study at registration; the program totals exactly 36. Thesis due Feb 1.",
    },
    {
        "code": "DMIN", "name": "Doctor of Ministry", "level": "doctorate",
        "credits_required": 36, "cumulative_credits_required": 216, "min_rlst_credits": 30,
        "final_project": "dissertation",
        "description": "Program totals exactly 36 credits. Dissertation due Feb 1.",
    },
]

# Curriculum by year. A string is a required course code; a constant above is an elective slot.
BTH_YEARS = {
    1: ["RE 100", "RE 105", "BTH 1200", "BTH 1300", "BTH 1400", "BTH 1500", "BTH 1600", "CCS 2100",
        "NTS 1100", "NTS 1200", "NTS 1300", "OTS 2100", "OTS 2200", "RE 301", "RE 302"],
    2: ["OTS 2300", "BTH 2200", "NTS 2300", "NTS 2400", "SSO 2500", "OTS 2400", "OTS 2500", "OTS 2600", "OTS 2700"],
    3: ["BTH 3100", "BTH 3200", "BTH 3500", "BTH 3600", "NTS 3100", "NTS 3200", "OTS 3100", "MTH 1001",
        ELECTIVE, ELECTIVE, ELECTIVE],
    4: ["BTH 4100", "BTH 4200", "BTH 4300", "BTH 4400", "BTH 4500", "MIS 4800", "NTS 4100", "OTS 4100", "OTS 4200",
        ELECTIVE, ELECTIVE, ELECTIVE, ELECTIVE],
}

RE_YEARS = {
    1: ["BTH 1200", "BTH 1300", "NTS 1100", "NTS 1200", "SOM 1100", "SSO 1200", "SSO 1300",
        NT_ELECTIVE, OT_ELECTIVE, ELECTIVE, ELECTIVE, ELECTIVE],
    2: ["BTH 1500", "BTH 4100", "SOM 1200", "SSO 2100", "SSO 2200", "SSO 2300", "SSO 2400",
        NT_ELECTIVE, OT_ELECTIVE, ELECTIVE, ELECTIVE, ELECTIVE],
    3: ["BTH 3100", "BTH 3600", "BTH 3700", "BTH 3800", "BTH 3900", "COM 3200", "SSO 3100", "SSO 3300", "SSO 3500",
        ELECTIVE, ELECTIVE, ELECTIVE],
    4: ["BTH 4200", "BTH 4300", "BTH 4410", "NTS 4100", "OTS 4100", "MIS 4800", "SSO 3200", "SSO 3400", "SSO 4100",
        ELECTIVE, ELECTIVE, ELECTIVE],
}

def _years(years, through_year):
    return [(year, item, 3, 3) for year, items in years.items() if year <= through_year for item in items]


# program code -> list of (year, item, min_credits, max_credits)
CURRICULA = {
    "SOM-CERT": [(None, code, 3, 3) for code in [
        "BTH 1200", "BTH 1300", "BTH 1400", "BTH 1500", "BTH 1600",
        "CCS 2100", "NTS 1100", "NTS 1200", "SOM 1100", "SOM 1200"]],
    "CHAP-CERT": [(None, code, 3, 3) for code in [
        "RE 509", "RE 511", "RE 512", "RE 513", "RE 640", "RE 643", "RE 642", "RE 641", "RE 515"]],
    "BTH-AA": _years(BTH_YEARS, 2),
    "BTH-BA": _years(BTH_YEARS, 4),
    "RE-AA": _years(RE_YEARS, 2),
    "RE-BA": _years(RE_YEARS, 4),
    "MBT": [
        (None, "BTH 5600", 3, 9),
        (None, "NTS 5600", 3, 9),
        (None, "OTS 5600", 3, 9),
        (None, "COM 5100", 6, 6),
        (None, GRADUATE_ELECTIVE, 3, 21),
    ],
    "DMIN": [
        (None, "BTH 6600", 3, 9),
        (None, "SSO 6600", 3, 9),
        (None, "COM 6100", 12, 12),
        (None, GRADUATE_ELECTIVE, 6, 18),
    ],
}

# course -> (courses that satisfy it, any one of them; programs it is waived for; notes)
PREREQUISITES = [
    ("BTH 2200", ["BTH 1200"], [], ""),
    ("BTH 2400", ["BTH 1400"], [], ""),
    ("BTH 3500", ["BTH 1500"], [], ""),
    ("BTH 3900", ["BTH 3800"], [], ""),
    ("BTH 4200", ["BTH 4100"], [], ""),
    ("COM 2200", ["COM 1200"], [], ""),
    ("COM 3200", ["COM 2200"], ["RE-AA", "RE-BA"], "Waived for Religious Education students"),
    ("LOB 3200", ["LOB 3100"], [], ""),
    ("NTS 2300", ["NTS 1300"], [], ""),
    ("OTS 2300", ["OTS 2200"], [], ""),
    ("OTS 4100", ["SOM 1100", "OTS 2100"], [], "Old Testament Survey or Pentateuch"),
    ("OTS 4200", ["OTS 4100"], [], ""),
    ("RE 105", ["RE 100"], [], ""),
    ("RE 302", ["RE 301"], [], ""),
    ("RE 511", ["RE 509"], [], ""),
    ("RE 512", ["RE 511"], [], ""),
    ("RE 643", ["RE 640"], [], ""),
    ("SSO 3400", ["SSO 3300"], [], ""),
]

# Pairs that count as the same course (only one may be taken for credit).
EQUIVALENT_COURSES = [
    ("MTH 1001", "SSO 2100"),
]
