"""
Letter grades and what they mean for credit, prerequisites and retakes.

Phase 3 adds grade entry by instructors; registration and billing already
need to know which grades earn credit, so the rules live here.
"""

A, B, C, D, F = "A", "B", "C", "D", "F"
S, U = "S", "U"              # satisfactory / unsatisfactory (no GPA)
I = "I"                      # incomplete
WP, WF = "WP", "WF"          # withdrawn passing / failing
AU = "AU"                    # audit (no credit)

CHOICES = [
    (A, "A"), (B, "B"), (C, "C"), (D, "D"), (F, "F"),
    (S, "S (satisfactory)"), (U, "U (unsatisfactory)"), (I, "I (incomplete)"),
    (WP, "WP (withdrawn passing)"), (WF, "WF (withdrawn failing)"), (AU, "AU (audit)"),
]

# A C or better is needed for credit and to meet a prerequisite. D = 1.0 GPA but 0 credit.
EARNS_CREDIT = {A, B, C, S}
# Grades that count as an unsuccessful attempt, so the course may be retaken.
RETAKE_ALLOWED_AFTER = {D, F, U, WF}

# Quality points per credit (catalog, "Grading System and Quality Points"). Only these grades count in the GPA:
# S/U, WP/WF, I and AU are "not computed in the GPA".
GRADE_POINTS = {A: 4, B: 3, C: 2, D: 1, F: 0}
IN_GPA = set(GRADE_POINTS)
# Grades that count as credits attempted (for the probation and dismissal-review thresholds).
ATTEMPTED = {A, B, C, D, F, S, U, WF}
# A later attempt with one of these grades replaces the earlier grade in the GPA (Grade Forgiveness Policy).
COMPLETES_A_RETAKE = {A, B, C, D, F, S, U}
