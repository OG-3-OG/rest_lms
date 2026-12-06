"""
Academic calendar rules from the RLST catalog, in one place.

If the Chancellor changes one of these rules, change the number here.
(A later phase can move these into settings tables editable on screen.)
"""

TERM_LENGTH_WEEKS = 12          # every term is 12 weeks
DROP_WEEK = 1                   # drop with no record through the end of week 1
WITHDRAW_LAST_WEEK = 6          # withdraw with WP/WF in weeks 2-6; after week 6 the grade is F
MIDTERM_WEEK = 6
LATE_REGISTRATION_LAST_DAY = 7  # registration closes after day 7 of the term
INCOMPLETE_GRACE_DAYS = 14      # an I becomes the earned grade 2 weeks after the term ends

MIN_PREREQUISITE_GRADE = "C"    # a prerequisite must be passed with C or higher
FULL_TIME_CREDITS = 9           # full-time = 9 credits per term (a guide, not a cap)
