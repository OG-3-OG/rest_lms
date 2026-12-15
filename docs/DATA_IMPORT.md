# Bringing records over from the old system

The LMS can import six kinds of record from spreadsheets. Each has a template with the right
columns. You can fill the templates in Excel, Numbers or Google Sheets and save them as **CSV**,
or keep them as **Excel (.xlsx)**.

| # | File | What it holds |
|---|------|---------------|
| 1 | `staff.csv` | Instructors, advisors, the Dean, the Administrator, the Business Office, with their roles |
| 2 | `students.csv` | One row per student (name, email, old student number, advisor, status) |
| 3 | `enrollments.csv` | Which programs each student is in or finished (AA, BA, MA, DMin...), with dates and honors |
| 4 | `transfer_credits.csv` | Transfer and life-experience credit already accepted |
| 5 | `course_history.csv` | Every course each student took at RLST, by term, with the final grade |
| 6 | `balances.csv` | What each student owes today (or is owed) |

Always import them **in that order**: students need their advisors to exist, enrollments need the students, and so on.

## The safe way to import

1. **Back up the database first** (see DEPLOYMENT.md, "Backups"). On your own computer, copy `db.sqlite3`.
2. **Get the templates.** Either sign in as the superuser and open **Import data** in the top menu (each file name
   is a download link), or run:
   ```
   python manage.py import_data --templates import_files
   ```
   That makes a folder `import_files` with the six templates. Each has one or two example rows: **delete them**.
3. **Fill them in** from the old records. Column names must stay exactly as they are (capitals and spaces don't
   matter). Required columns are marked with * on the Import data page. Dates can be `2024-09-09` or `09/09/2024`.
4. **Check them (dry run).** Nothing is saved:
   ```
   python manage.py import_data import_files
   ```
   Every problem is listed with its row number (row 1 is the column names). Fix the rows and run it again until it says
   **All clean**. Warnings don't stop the import, but read them.
5. **Save them:**
   ```
   python manage.py import_data import_files --commit
   ```
   If any file has an error, **nothing at all is saved**, so you never end up half-imported.
6. **Afterwards:**
   - `python manage.py update_standing --days 36500` works out academic standing for the past terms (optional: it can
     put long-ago students on probation lists; skip it if you only want standing from the pilot term on).
   - Open **Staff screens → Terms** and correct the first class date of any term the import made with an approximate date
     (the warnings list them). Term dates decide the order of courses on a transcript.
   - Open **Theses** in the top menu: every active master's and doctoral student gets a thesis/dissertation record with a
     due date. Fix due dates and titles there, and approve the stages already done in the old system.
   - Spot-check three or four students: open **Student records**, compare the GPA, credits and degree audit with the old system.

You can also upload one file at a time on the **Import data** page. The command is better for the first real import,
because it checks all six files together (for example, that every student in `course_history.csv` is in `students.csv`).

## Running it again

Each file can be imported again safely, for example after fixing a few rows:

- **staff / students**: the person is matched by username / student number (or email) and updated.
- **enrollments**: matched by student, program and start date (or status), and updated.
- **transfer credit**: a row identical to one already there is skipped.
- **course history**: matched by student, course, term and section; the grade is updated.
- **balances**: a student who already has an opening balance is skipped (delete it in **Account entries** to replace it).

## Rules to know

- **Student numbers.** Old numbers are kept as they are (e.g. `2019-014`). Don't put numbers in the LMS's own style
  (`RLST00042`) in the file; leave the column blank and the LMS gives a new number.
- **Passwords.** Imported people have no password. They set one with **Forgot password?** on the sign-in page, which
  emails them a link. Email must be set up first (DEPLOYMENT.md, step 7). Each student needs their own email.
- **Chaplaincy.** Importing a Chaplaincy enrollment does **not** charge the $3,000 again. Put anything still owed in `balances.csv`.
- **Grades.** A, B, C, D, F, S, U, WP, WF and AU. WP/WF rows are recorded as withdrawals. `I` can't be imported: settle
  Incompletes in the old records first (or import the earned grade and add the Incomplete by hand). A course taken again
  in a later term is marked as a retake automatically, and only the later grade counts in the GPA.
- **Terms.** If a term isn't in the LMS, the import makes it. Give `first_class_date` on at least one row of that term,
  or it gets an approximate date (Fall Sep 8, Winter Dec 1, Spring Mar 25, Summer Jun 15).
- **Balances.** The amount is posted as an *Adjustment* on `due_on` (or today). A positive balance due before today is
  past due, so the student gets an automatic financial hold until it's paid, as the catalog says.
- **Thesis already approved.** Put the date in `thesis_approved_on` in `enrollments.csv`; the thesis record then shows approved.
