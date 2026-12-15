# Starter content for master courses

RLST's own course outlines and slide decks, shared by the school for its master courses.
Load them into the LMS (dry run first, then for real):

    python manage.py import_syllabi seed/master-courses --map seed/master-courses/map.csv
    python manage.py import_syllabi seed/master-courses --map seed/master-courses/map.csv --commit

`map.csv` says which course each file belongs to. Running it again skips materials already added.
The masters start "not ready": check each one at /master-courses/, then tick "Ready to use".
