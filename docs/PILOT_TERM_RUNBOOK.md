# Pilot term runbook

A checklist for running the first real term on the LMS. Work down it in order. Each step says
**who** does it. Dates count back from the term's first class.

Tip: `python manage.py pilot_check` (on the live server) checks most of the setup for you and lists
anything missing. Run it at each milestone below.

## Choose the pilot

- [ ] **Chancellor / Master Gary:** pick the pilot term and how much of the school is in it. Suggested: one term,
      every student, but keep the old system running side by side until final grades are in and match.
- [ ] Decide who to call when something breaks (normally Master Gary) and tell the staff.

## 8 weeks before: the live site

- [ ] **Master Gary:** set up the live server (DEPLOYMENT.md), with HTTPS, PostgreSQL, email and daily backups.
- [ ] Run `python manage.py pilot_check`. Every **Live server** line should be OK.
- [ ] Make a backup and **restore it onto a test copy** once, so you know restoring works (DEPLOYMENT.md, "Backups").

## 6 weeks before: people and records

- [ ] **Master Gary:** import staff, students, enrollments, transfer credit, past grades and balances (DATA_IMPORT.md).
      Dry run first, then `--commit`.
- [ ] **Administrator:** spot-check five students' GPA, credits and degree audit against the old records.
- [ ] **Business Office:** compare every imported balance against the old ledger. Total owed should match to the cent.
- [ ] **Administrator:** give every active student an advisor (pilot_check lists anyone without one).
- [ ] **Administrator:** open **Theses**, check each master's and doctoral student's due date and record stages already
      approved in the old system.

## 5 weeks before: rules and prices

- [ ] **Dean:** add the term (**Staff screens → Terms**) with its first class date and registration night.
- [ ] **Dean:** review **Registration settings**, **Teaching settings** and **Records settings** (the defaults are listed in each phase's notes).
- [ ] **Business Office:** review **Tuition bands**, **Fee types**, **Refund tiers** and **Billing settings**.
- [ ] **Business Office:** decide whether online card payments start this term. If yes, set up Stripe with **live** keys
      (README, "Taking card payments with Stripe") and make one real $1 payment, then refund it.

## 4 weeks before: sections

- [ ] **Dean:** add every section for the term: instructor, meeting day and time, room, seat limit, Zoom link.
- [ ] **Instructors:** sign in (set a password with *Forgot password?*), open **My courses**, fill in the course page
      and syllabus, add the first weeks' materials and assignments, and set up the gradebook categories.
- [ ] Run `pilot_check`. Every **Term** line should be OK (Zoom links, instructors, times).

## 3 weeks before: training (1 hour each)

- [ ] **Advisors:** approving registrations (**Approvals**), reading a degree audit (**Student records**).
- [ ] **Dean:** drop/withdraw requests, overrides, Incompletes, academic standing, attendance flags.
- [ ] **Business Office:** account statements, recording cash/check payments, payment plans, refunds, holds.
- [ ] **Administrator:** transcript requests, graduation, thesis reviews, adding a student by hand.
- [ ] **Instructors:** course page, assignments, gradebook, attendance, final grades.

## 2 weeks before: open to students

- [ ] **Administrator:** send every student the welcome email (below).
- [ ] Watch for students who can't sign in. pilot_check lists how many have never signed in.

## Registration night

- [ ] Staff on hand (in person or Zoom) to help students register.
- [ ] **Advisors:** approve registrations the same night.
- [ ] **Business Office:** check that tuition was charged for each approved registration.
- [ ] Late registration fee applies from the next day; registration closes after day 7.

## During the term

- [ ] **Week 1:** drops (no record). **Dean** decides drop requests promptly.
- [ ] **Weeks 2-6:** withdrawals with WP/WF. **Weeks 7-12:** withdrawal = F.
- [ ] **Instructors:** take attendance every class. The Dean sees a flag at the 4th absence.
- [ ] **Business Office:** follow up past-due balances (they hold grades, transcripts, finals and diplomas).
- [ ] **Every week:** Master Gary checks that the nightly backup ran and that the daily jobs ran (DEPLOYMENT.md, step 9).

## End of term

- [ ] **Instructors:** submit final grades within a week of the last class.
- [ ] **Administrator:** compare final grades in the LMS against the paper/old-system grades for the pilot term.
- [ ] **Dean:** **Academic standing → Work out standing**; record decisions for anyone referred.
- [ ] **Dean:** Incompletes turn into the earned grade 2 weeks after the term unless extended.
- [ ] **Administrator:** issue any transcripts requested.
- [ ] **Everyone:** 30-minute review. What was confusing? What rule was wrong? Note changes for the next term.
- [ ] **Chancellor:** decide whether to retire the old system.

## February 1: theses and dissertations

- [ ] **Administrator:** open **Theses**. Anything overdue is marked. Approve final copies, then confer degrees on the
      **Graduation** page.

## Welcome email (copy and edit)

> Subject: Your new RLST student account
>
> Dear [first name],
>
> Starting this [Winter 2026] term, Redeeming Love School of Theology is using a new online system for
> registration, course pages, grades, your account and transcripts.
>
> 1. Go to https://[your-site-address]/accounts/password_reset/
> 2. Type this email address and press *Reset my password*. You'll get an email with a link.
> 3. Choose a password (at least 10 characters), then sign in with the username **[username]**.
>
> Registration night is [date]. Your advisor, [advisor name], approves your courses.
> If anything doesn't work, reply to this email or call [phone].
>
> Blessings,
> [name], Administrator

## If something goes wrong

| Problem | What to do |
|---|---|
| A student can't sign in | Staff screens → Users → find them → check the email is right; they use *Forgot password?* again. |
| Reset email never arrives | Check spam. Check the server's email settings (`EMAIL_*` in `.env`). Staff can set a password on the user's page. |
| A rule blocks a student who should be allowed | Dean adds an **Override** for that student and rule. |
| A charge is wrong | Business Office adds an **Adjustment** (entries are never edited or deleted). |
| A grade is wrong after submission | Dean or Administrator: *Final grades* tab → *Change*, with a reason. |
| The site is down | See DEPLOYMENT.md, "When the site is down". Keep paper sign-in sheets for attendance as a fallback. |
| Data looks wrong after the import | Restore the backup taken before the import, fix the files, import again. |
