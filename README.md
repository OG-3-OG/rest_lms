# RLST LMS

The Learning Management System for **Redeeming Love School of Theology**, built with
[Django](https://www.djangoproject.com/) (Python).

This is **Phase 1: the foundation**. It holds the school's core records:

- **Users and roles:** Student, Instructor, Advisor, Dean, Administrator, Business Office.
- **Programs:** the 2 certificates and 6 degrees in the catalog, with each curriculum year by year. No diplomas.
- **Courses:** all 87 catalog courses with credits, descriptions, prerequisites and equivalents (MTH 1001 = SSO 2100).
- **Terms:** the Dean enters the first class date, and the system works out the drop, withdraw, late-registration, end-of-term and Incomplete deadlines.
- **Students:** one lifelong student record, with program enrollments (AA, then BA, then MA, then DMin).

Staff use Django's built-in **staff screens** (`/admin/`). Students sign in and see their record on the home page.

Later phases add registration and billing, teaching tools, transcripts, and thesis tracking.

---

## Run it on your computer (step by step)

You only do steps 1 to 6 once. After that, see "Every time you work on it" below.

### 1. Install the tools

- **Python 3.12 or newer.** Download it from <https://www.python.org/downloads/>.
  On Windows, tick **"Add python.exe to PATH"** on the first installer screen.
- **Git.** Download it from <https://git-scm.com/downloads>.

Check both work by opening a terminal (Mac: *Terminal*; Windows: *PowerShell*) and typing:

```
python --version
git --version
```

On a Mac, if `python` isn't found, use `python3` everywhere this guide says `python`.

### 2. Download the code

```
git clone https://github.com/OG-3-OG/rest_lms.git
cd rest_lms
```

### 3. Create a virtual environment

A virtual environment keeps this project's Python packages separate from everything else on your computer.

```
python -m venv .venv
```

Then **activate** it:

- Mac / Linux: `source .venv/bin/activate`
- Windows (PowerShell): `.venv\Scripts\Activate.ps1`
  (If Windows says scripts are disabled, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.)

Your prompt now starts with `(.venv)`. You need to activate it every time you open a new terminal.

### 4. Install the packages

```
pip install -r requirements.txt
```

### 5. Create your settings file

Copy the example settings file to `.env`:

- Mac / Linux: `cp .env.example .env`
- Windows: `copy .env.example .env`

The defaults are fine for your own computer: debug mode on, and a local SQLite database file.

### 6. Build the database and load the catalog

```
python manage.py migrate
python manage.py load_catalog
python manage.py createsuperuser
```

- `migrate` creates the database tables and the six roles.
- `load_catalog` loads all programs, courses, curricula and prerequisites.
- `createsuperuser` asks for a username and password for **your** account, which can do everything.

Optional, for practice: `python manage.py create_demo_data` adds one demo user per role, a sample
Winter 2026 term and a sample student. It prints the usernames; the password for all of them is
`rlst-demo-2026`. It only works while debug mode is on.

### 7. Start the site

```
python manage.py runserver
```

Open <http://127.0.0.1:8000/> in your browser and sign in. Staff screens are at
<http://127.0.0.1:8000/admin/>. Press **Ctrl+C** in the terminal to stop the server.

### Every time you work on it

```
cd rest_lms
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
git pull                          # get the latest code
pip install -r requirements.txt   # in case packages changed
python manage.py migrate          # in case the database changed
python manage.py runserver
```

### Run the tests

```
python manage.py test
```

All tests should pass before you merge a change.

---

## Common tasks

**Add a staff member.** In the staff screens open *Users → Add user*. Set a username and password,
then on the next page fill in their name and email and choose their role under **Groups**.
Giving someone a staff role (Dean, Advisor, Instructor, Administrator, Business Office) lets them
open the staff screens automatically.

**Add a student.** Create a user for them with the **Student** role, then open
*Students → Add student*, pick that user, and add their program under *Program enrollments*.
The student number (e.g. `RLST00042`) is filled in when you save.

**Set up a term.** *Terms → Add term*: choose the season and year, then enter the first class date.
Save, and the deadlines appear under "Dates worked out from the first class date".

**Change what a role may do.** Edit `ROLE_PERMISSIONS` in `accounts/roles.py`, then run
`python manage.py migrate`. The roles are updated every time `migrate` runs.

**Change a calendar rule** (for example, the withdraw deadline week). Edit `academics/policy.py`.

**Make a database change.** After you edit a `models.py` file:

```
python manage.py makemigrations
python manage.py migrate
```

Commit the new file in the `migrations` folder along with your change.

---

## How the code is organized

```
config/        Site settings (settings.py) and web addresses (urls.py)
accounts/      Users and roles. roles.py says what each role may do.
academics/     Programs, courses, prerequisites, curricula and terms.
  policy.py      Calendar rules (12-week terms, drop week, withdraw week...)
  catalog_data.py  Programs, curricula and prerequisites from the catalog
  data/courses.json  Course titles, credits and descriptions from the catalog
  management/commands/  load_catalog and create_demo_data
students/      Student records and program enrollments
templates/     Web pages (sign-in, home)
static/        Stylesheet
```

Each app has the same files: `models.py` (database tables), `admin.py` (staff screens),
`tests.py` (tests), `migrations/` (database change history, made by Django).

---

## Using PostgreSQL

SQLite is fine on your own computer. For the live site, use PostgreSQL:

1. Install PostgreSQL and create a database and user, for example `rlst_lms` and `rlst`.
2. In `.env`, set `DATABASE_URL=postgres://rlst:your-password@localhost:5432/rlst_lms`.
3. Run `python manage.py migrate` and `python manage.py load_catalog` again.

Nothing else changes; the driver is already in `requirements.txt`.

## Before going live

These matter because the site holds student records (FERPA):

- In the server's `.env`: `DJANGO_DEBUG=False`, a long random `DJANGO_SECRET_KEY`
  (make one with `python -c "import secrets; print(secrets.token_urlsafe(50))"`), and
  `DJANGO_ALLOWED_HOSTS` set to the site's address.
- Use PostgreSQL with daily backups, and serve the site over HTTPS only.
- Run `python manage.py check --deploy` and fix what it reports.
- Run `python manage.py collectstatic` so the stylesheet is served.
- Never commit `.env` or `db.sqlite3` to git (they're already in `.gitignore`).

---

## Catalog notes

The data comes from the revised 2025-2028 catalog and the policy decisions settled on 2026-12-06,
which are awaiting the Chancellor's sign-off. A few things to know:

- Course titles follow the curriculum lists where the descriptions use a different title.
- CLE 400/500/600 are "variable credit" in the catalog with no range given; they are loaded as 1-9 credits. Adjust them in the staff screens if needed.
- Courses that appear in no curriculum (e.g. LOB, most COM, BTH 2400) are loaded so they can be used as electives.
- Running `load_catalog` again only adds what is missing. It never overwrites changes made in the
  staff screens. Use `python manage.py load_catalog --update-courses` to reset course titles,
  credits and descriptions to the catalog versions.
