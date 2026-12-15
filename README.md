# RLST LMS

The Learning Management System for **Redeeming Love School of Theology**, built with
[Django](https://www.djangoproject.com/) (Python).

**Phase 1 (the foundation)** holds the school's core records:

- **Users and roles:** Student, Instructor, Advisor, Dean, Administrator, Business Office.
- **Programs:** the 2 certificates and 6 degrees in the catalog, with each curriculum year by year. No diplomas.
- **Courses:** all 87 catalog courses with credits, descriptions, prerequisites and equivalents (MTH 1001 = SSO 2100).
- **Terms:** the Dean enters the first class date, and the system works out the drop, withdraw, late-registration, end-of-term and Incomplete deadlines.
- **Students:** one lifelong student record, with program enrollments (AA, then BA, then MA, then DMin).

**Phase 2 (registration and billing)** adds:

- **Sections:** each course offered in a term, with instructor, meeting time, room, seat limit and **Zoom link** (shown only to registered students).
- **Registration:** students register on the *Register* page. The system checks prerequisites (C or better, any listed option, transfer credit, or a course in progress the term before), the term credit limit, holds, past-due balances, seat limits, retake limits and the registration deadline (day 7).
- **Advisor approval:** each registration waits for the student's advisor on the *Approvals* page. The advisor sets credits for Specialized Study (3-9).
- **Drop, withdraw, audit:** week 1 = drop with no record; weeks 2-6 = withdrawal with WP/WF; after week 6 = F. The Academic Dean approves each request on the *Drop requests* page. Credit/audit switches in week 1 only.
- **Holds and overrides:** staff place holds; the Dean grants one-off overrides (prerequisite, credit limit, retake, late registration, hold, full section).
- **Tuition and fees:** charged automatically by credits earned (1-72 $45, 73-144 $50, 145-180 $55, 181+ $60), audit at 50%, $25 late fee after registration night, Chaplaincy $3,000 flat at enrollment. Other fees (application, transfer evaluation, transcript, make-up exams) are added by the Business Office.
- **Payments:** card payments online through **Stripe**; cash and check payments recorded by the Business Office; monthly payment plan (3 payments per term).
- **Refunds:** per course, counted from the day the student registered: 100% within 7 days, 50% within 30, none after. 100% if the school cancels the course.
- **Account statements:** students see theirs under *My account*; staff open any student's statement from an account entry.
- **Financial holds:** a past-due balance automatically holds grades, transcripts, final exams and diplomas (later phases check it).

**Phase 3 (teaching tools)** adds a page for every course section, under *My courses*:

- **Course page:** welcome text, office hours, the **syllabus** (typed in, uploaded, or both), the **Zoom link** with meeting ID and passcode, **announcements** and **course materials** by week (files or links, can be hidden until ready). Only the instructor, the Dean, the Administrator and the students registered in the section can open it.
- **Assignments:** instructions, a handout, points, due date and optional grade category. Students type their answer or upload a file; they can replace it until it is graded. Late work is marked late (or refused, if the assignment closes at the due date). A student with a **financial hold** cannot open or hand in a **final exam**.
- **Gradebook:** every student's scores in one grid, with the running percent and letter. Grade by total points, or by weighted categories (e.g. Papers 50%, Exams 40%, Participation 10%). Percents round to the nearest whole number: A 90, B 80, C 70, D 65, F below. Download it as a spreadsheet (CSV).
- **Attendance:** one click adds the 12 weekly classes on the section's meeting day. Mark each student present, present on Zoom (counts as present), late, excused or absent. At the **4th absence** the student is flagged to the instructor and the Dean (*Attendance flags*). Losing credit is a person's decision, not automatic.
- **Final grades:** filled in from the gradebook; the instructor checks them and submits them all at once. Audit students get AU; withdrawn students keep their WP/WF/F. After submitting, only the Dean or Administrator can change a grade, with a reason, and every grade given or changed is logged with who and when.
- **Incompletes:** an I needs the grade earned so far. It becomes that grade 2 weeks after the term ends, unless the Dean extends it on the *Incompletes* page (up to 1 year). If the extension runs out it stays I and the course must be retaken.
- **Financial holds:** a student with a financial hold can't see final grades until it is cleared.

**Phase 4 (academic records and transcripts)** adds:

- **GPA:** one lifetime RLST GPA from AA through DMin. A 4, B 3, C 2, D 1 (no credit), F 0. S/U, WP/WF, I and audits are not in it, and neither is transfer credit. When a course is retaken, both grades stay on the record but only the retake grade counts.
- **Academic standing:** after each term the Dean clicks *Work out standing* on the *Academic standing* page (or the daily `update_standing` job does it). Probation: cumulative GPA under 1.8 with fewer than 48 credits attempted, or under 2.0 from 48. Students still under 2.0 after 72 credits, or who don't improve while on probation, are **referred to the Dean**, who records the decision (continue, drop from the program, reinstate). Nothing is automatic.
- **Degree audit:** for each program, every required course and elective pool with what meets it (RLST courses, transfer and life-experience credit), courses in progress, the transfer limit (credits required minus the residency minimum; none for Chaplaincy) and the credit totals.
- **Graduation:** a checklist per student (curriculum done, program and cumulative credits, residency, 2.0 GPA, thesis/dissertation approved, no financial hold). The *Graduation* page lists who is eligible; one click confers the degree, records the date and the honors (Cum Laude 3.50, Magna 3.65, Summa 3.90) and marks the student graduated.
- **Transcripts:** students request an official (sealed, to a third party) or unofficial (to themselves) transcript under *My record*, signing the release with their typed name. The $15 fee per copy goes on their account. The registrar issues it on the *Transcript requests* page once the account is paid in full and there's no financial hold; the PDF is kept exactly as issued, with a verification code. Staff can preview any student's record as a PDF marked "not a transcript".
- **Transfer and life-experience credit:** recorded under *Staff screens → Transfer credits* (or on the student), with the source, the RLST course it counts as (or undergraduate/graduate elective credit) and who evaluated it.
- **My record:** students see their GPA, standing, degree audit, graduation check and courses by term. A financial hold hides it until the balance is paid.

**Phase 5 (theses, data import, going live)** adds:

- **Thesis and dissertation tracking:** every Master's and Doctor of Ministry student gets a record under *Thesis*,
  with a due date (February 1) and stages. Master's thesis: title, draft, final, each approved by the Administrator
  (no committee). DMin dissertation: topic, proposal, draft, final (a starting point; edit the stages under
  *Staff screens → Stages*). The student hands in each stage (a title, a file, a note); the Administrator approves it
  or returns it with comments on the *Theses* page, which also lists everything overdue. Approving the final stage
  records the approval date that graduation waits for. Advisors and the Dean can follow along.
- **Data import:** templates for staff, students, program enrollments, transfer credit, past courses and grades, and
  opening balances. Every file is checked row by row first (a dry run) and nothing is saved until it's clean.
  See [docs/DATA_IMPORT.md](docs/DATA_IMPORT.md).
- **Going live:** `python manage.py pilot_check` checks the server settings, staff roles, prices, the term's sections
  and the students, and lists what's missing. [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) sets up the live server
  (PostgreSQL, HTTPS, email, backups, daily jobs) step by step, and
  [docs/PILOT_TERM_RUNBOOK.md](docs/PILOT_TERM_RUNBOOK.md) is the checklist for the first real term.
- **Forgot password?** on the sign-in page. Imported students and staff use it to choose their password.

Every rule above is a setting the staff can change on screen, under *Registration settings*, *Billing settings*, *Tuition bands*, *Fee types*, *Refund tiers*, *Teaching settings*, *Records settings*, *Thesis settings* and *Stages*.

Staff use Django's built-in **staff screens** (`/admin/`). Students sign in and see their record on the home page.

---

## Quick start on a Mac

Open **Terminal** (press Cmd+Space, type *Terminal*, press Return) and paste these lines one block at a time.
You need Python from <https://www.python.org/downloads/> (any version from 3.12 up, including 3.15) and Git
(if `git --version` asks to install the "command line developer tools", click *Install* and wait).

```
cd ~/Documents
git clone https://github.com/OG-3-OG/rest_lms.git
cd rest_lms
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

```
python manage.py migrate
python manage.py load_catalog
python manage.py create_demo_data
python manage.py createsuperuser
python manage.py runserver
```

Open <http://127.0.0.1:8000/> and sign in. You **don't** need to export `DJANGO_SECRET_KEY` or `DJANGO_DEBUG`:
the first `python manage.py` command creates a `.env` settings file in the `rest_lms` folder with debug mode on and a
random secret key, and every later command reads it. (Finder hides files that start with a dot; press
**Cmd+Shift+.** to see `.env`, or open it with `open -e .env`.)

If you exported those variables in an earlier session, `.env` now wins over them, so there's nothing to clean up.
If you already have a `.env` from before, keep it: just check it says `DJANGO_DEBUG=True`.

Next time, you only need:

```
cd ~/Documents/rest_lms
source .venv/bin/activate
git pull
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

To try a branch that isn't merged yet (for example this phase), run `git fetch` and then
`git checkout BRANCH-NAME` before `migrate`.

The longer guide below covers Windows too and explains each step.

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

### 5. Your settings file

Nothing to do: the first `python manage.py` command in the next step creates a `.env` file from `.env.example`
with a random secret key, debug mode on, and a local SQLite database file. Edit `.env` to change a setting.
(To make it by hand instead: `cp .env.example .env` on Mac/Linux, `copy .env.example .env` on Windows.)

### 6. Build the database and load the catalog

```
python manage.py migrate
python manage.py load_catalog
python manage.py createsuperuser
```

- `migrate` creates the database tables and the six roles.
- `load_catalog` loads all programs, courses, curricula and prerequisites.
- `createsuperuser` asks for a username and password for **your** account, which can do everything.

Optional, for practice: `python manage.py create_demo_data` adds one demo user per role, sample
Winter 2026 and Spring 2027 terms with a few course sections, and a sample student registered in BTH 1200 with a
filled-in course page (syllabus, announcement, assignments, weekly classes). It prints the usernames; the password for all of them is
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

**Offer a course in a term.** *Sections → Add section*: choose the term and course, the instructor,
the meeting day, time and room, and paste the Zoom link. Leave *Capacity* blank for no seat limit.

**Cancel a section.** In the *Sections* list tick it, choose *Cancel the selected sections* from the
action menu and press *Go*. Everyone in it is removed and refunded in full.

**Let a student past a rule** (Dean). *Overrides → Add override*: pick the student and the rule, and
optionally the course and term. The student can then register.

**Place or release a hold.** *Holds → Add hold*. To release one, tick it in the list and choose
*Release the selected holds today*, or fill in *Released on*.

**Record a fee, a cash or check payment, or a correction** (Business Office). *Account entries → Add*:
choose the student and the kind (*Fee*, *Payment* or *Adjustment*) and type the amount as a positive
number. Entries can't be changed or deleted afterwards; fix a mistake with an *Adjustment*.

**Give money back to a student with a credit balance.** *Payouts → Add payout*. For a card payment
choose *Refund to the card through Stripe* and pick the payment; Stripe sends the money back.

**Change a price, fee or refund rule.** *Tuition bands*, *Fee types*, *Refund tiers* or *Billing settings*.
Changes apply to new charges only; charges already posted stay as they are.

**Run a course (instructor).** Open *My courses* and pick the section. *Edit course page* sets the syllabus,
office hours and Zoom link. Then post announcements and materials, add assignments, and use the *Gradebook*,
*Attendance* and *Final grades* tabs.

**Take attendance.** *Attendance* tab → *Add the 12 weekly classes* (once per term) → click a date → mark
each student → *Save attendance*. Classes that haven't happened yet can't be marked.

**Submit final grades.** *Final grades* tab: check each grade (filled in from the gradebook), choose the
earned-so-far grade for any Incomplete, and press *Submit final grades*.

**Change a submitted grade (Dean or Administrator).** *Final grades* tab → *Change* next to the student. A reason
is required and kept. To let the instructor resubmit the whole section instead, delete it under
*Staff screens → Final grade submissions*.

**Extend an Incomplete (Dean).** *Incompletes* in the top menu: enter the new deadline (at most 1 year after the
term) and the reason.

**Change the grade scale or attendance rules.** *Staff screens → Teaching settings*.

**Apply the Incomplete deadlines.** Run `python manage.py process_incompletes` once a day on the live server
(your host's scheduler or cron). It's safe to run any number of times.

**Work out academic standing.** Run `python manage.py update_standing` once a day (it handles terms that have ended),
or use *Academic standing → Work out standing* after final grades are in. Your decisions are kept when it runs again.

**Issue a transcript (Administrator).** *Transcript requests* in the top menu. A request shows why it can't be released
yet (balance, hold). When it says *Yes*, click *Issue*, download the PDF and send it. Cancelling a request takes the fee off.

**Confer a degree (Dean or Administrator).** *Graduation* in the top menu lists everyone eligible. A master's or
doctorate also needs the final thesis/dissertation approved (below).

**Review a thesis or dissertation (Administrator).** *Theses* in the top menu: work waiting for review is at the top.
Open it, download the file, and press *Approve* or *Return for changes* (comments required). To hand in a paper copy
for a student, open their record and use the *Hand in* form yourself. Change a due date or title by opening the
record in the staff screens. Students see their own under *Thesis*.

**Change the thesis or dissertation stages.** *Staff screens → Stages*. Untick *Active* to drop a stage; change
*Days before due* to move its deadline. The final due date (February 1) is in *Thesis settings*.

**Import records from the old system.** See [docs/DATA_IMPORT.md](docs/DATA_IMPORT.md). In short:
`python manage.py import_data --templates import_files`, fill them in, `python manage.py import_data import_files`
to check, then add `--commit` to save.

**Check the site is ready for a term.** `python manage.py pilot_check` (add `--local` on your own computer).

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
  grades.py      Which grades earn credit, meet prerequisites and allow a retake
  policy.py      Calendar rules (12-week terms, drop week, withdraw week...)
  catalog_data.py  Programs, curricula and prerequisites from the catalog
  data/courses.json  Course titles, credits and descriptions from the catalog
  management/commands/  load_catalog, create_demo_data and pilot_check
students/      Student records, program enrollments and transfer credit
registration/  Sections, registrations, holds, overrides
  services.py    Every registration rule (prerequisites, limits, drop/withdraw)
billing/       Tuition, fees, payments, refunds, payment plans, statements
  services.py    Every billing rule (tuition bands, refunds, balances, holds)
  stripe_gateway.py  The only file that talks to Stripe
teaching/      Course pages, syllabi, materials, announcements, assignments, gradebook,
               attendance, final grades and Incompletes (the /courses/ pages)
  services.py    Every teaching rule (grade math, letter scale, absence flags, grade changes)
  management/commands/process_incompletes.py  The daily Incomplete job
records/       GPA, academic standing, degree audit, graduation and transcripts (the /records/ pages)
  services.py    Every records rule (GPA and retakes, probation, audit matching, graduation checks, transcript release)
  pdf.py         Draws transcript PDFs (ReportLab)
  management/commands/update_standing.py  The daily academic-standing job
theses/        Thesis and dissertation tracking (the /thesis/ pages)
  services.py    Stages, due dates, hand-in and approval rules
dataimport/    Spreadsheet import from the old system (the /import/ page and `import_data`)
  importers.py   The templates and the checks for every column
docs/          DATA_IMPORT.md, DEPLOYMENT.md, PILOT_TERM_RUNBOOK.md
config/local_env.py  Creates .env on first run
templates/     Web pages (sign-in, home)
static/        Stylesheet
```

Each app has the same files: `models.py` (database tables), `admin.py` (staff screens),
`tests.py` (tests), `migrations/` (database change history, made by Django).

---

## Taking card payments with Stripe

Card details never touch our server: students pay on Stripe's own page. Until you add the keys
below, the *Pay online* button is hidden and students are told to contact the Business Office.

1. Create a free account at <https://dashboard.stripe.com/register>. Stay in **Test mode**
   (the switch at the top) until everything works.
2. Go to **Developers → API keys** and copy the **Secret key** (it starts `sk_test_`).
   Put it in `.env`: `STRIPE_SECRET_KEY=sk_test_...`
3. Tell Stripe where to report finished payments. Go to **Developers → Webhooks → Add endpoint**:
   - Endpoint URL: `https://YOUR-SITE/account/stripe/webhook/`
   - Events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.expired`
   - Save, then reveal the **Signing secret** (starts `whsec_`) and put it in `.env`:
     `STRIPE_WEBHOOK_SECRET=whsec_...`
4. Restart the site. Sign in as a student with a balance, open *My account* and press *Pay online*.
   Use Stripe's test card `4242 4242 4242 4242`, any future date and any 3-digit code.
5. The payment appears on the statement. When it all works, switch Stripe to **Live mode**, copy the
   live keys (`sk_live_...` and a new live webhook's `whsec_...`) into the **server's** `.env`, and restart.

**On your own computer** Stripe can't reach `127.0.0.1`, so the webhook won't arrive. That's fine: when
the student comes back from Stripe, the site asks Stripe directly and records the payment. To test the
webhook itself, install the Stripe CLI and run `stripe listen --forward-to 127.0.0.1:8000/account/stripe/webhook/`
(it prints a `whsec_` secret to use while it runs).

## Using PostgreSQL

SQLite is fine on your own computer. For the live site, use PostgreSQL:

1. Install PostgreSQL and create a database and user, for example `rlst_lms` and `rlst`.
2. In `.env`, set `DATABASE_URL=postgres://rlst:your-password@localhost:5432/rlst_lms`.
3. Run `python manage.py migrate` and `python manage.py load_catalog` again.

Nothing else changes; the driver is already in `requirements.txt`.

## Before going live

Follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) step by step, then run `python manage.py pilot_check`. In short:

These matter because the site holds student records (FERPA):

- In the server's `.env`: `DJANGO_DEBUG=False`, a long random `DJANGO_SECRET_KEY`
  (make one with `python -c "import secrets; print(secrets.token_urlsafe(50))"`), and
  `DJANGO_ALLOWED_HOSTS` set to the site's address.
- Use PostgreSQL with daily backups, and serve the site over HTTPS only.
- Run `python manage.py check --deploy` and fix what it reports.
- Run `python manage.py collectstatic` so the stylesheet is served.
- Never commit `.env`, `db.sqlite3` or the `media/` folder to git (they're already in `.gitignore`).
- Uploaded files (syllabi, materials, student work) are kept in `media/` (or `DJANGO_MEDIA_ROOT` in `.env`).
  Back that folder up daily along with the database. Files are never served directly; every download checks
  that the person may see it.
- Schedule `python manage.py process_incompletes` and `python manage.py update_standing` to run once a day.
- Set the `EMAIL_*` lines in `.env` so password-reset emails go out.
- Issued transcripts are kept in `media/transcripts/`; back it up with the rest of `media/`.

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
