# Master courses

A **master course** is the school's official version of a catalog course: description, objectives,
required texts, policies, syllabus, grade categories and weights, materials and assignments.
The Administrator builds it at **Master courses** (`/master-courses/`). Students never see a master.

## How a section gets its copy

1. Mark the master **ready** when it is finished.
2. When a section of that course is set up (or saved, for example when an instructor is assigned) for a
   term that **hasn't started**, the master is copied into that section's course page automatically.
3. The instructor edits their copy. Nothing they do changes the master.
4. Students only ever see the section's copy.

A section is copied **once**. Changing the master later never touches sections that already have
their copy: the change reaches sections set up afterwards ("future terms only").

Sections set up *before* the master was ready: open the master and press
**Copy the master into N upcoming sections**. For a term that is already running, the instructor (or
Dean/Administrator) can press **Copy the master course into this section** on the section's course page.

Due dates: a master assignment has a *due week* (1-12). In each section it becomes 11:59 PM on the
section's class day that week. Leave it blank to let the instructor set the date.

## What is locked

Each master chooses what instructors can't change in their copy. Defaults:

| Part | Locked by default |
|---|---|
| Course description | Yes |
| Course objectives | Yes |
| Required texts | Yes |
| Course policies | Yes |
| Grade categories and weights | Yes |
| Syllabus text and file (schedule, dates) | No |
| Each assignment | Yes ("Required"); the instructor can still set its due date and when students see it |
| Each material | No; tick "Required" to lock one (the instructor can still hide or show it) |

Locks are copied with the section, so unlocking something in the master frees only future sections.
The Dean and Administrator can change locked parts in any section when needed.

## Importing syllabi

**One file:** Master courses › **Import a syllabus**. Choose whether the file is a *syllabus or course
outline* (read into the master's text) or a *course material* (slides, readings, handouts: added to
the master's materials). The course is found from a code like `BTH 1200` or the catalog title in the
file name or first line; you can also pick it. For a syllabus you see what was found, and can fix it,
before anything is saved.

Read: Word (`.docx`), PDF (with text; scans that have been OCR'd work), PowerPoint (`.pptx`) and text.
Old `.doc` / `.ppt` files must be re-saved as `.docx` / `.pptx` first.

RLST course outlines (`SSO 3300 – Church History I` / `Course Outline` / `Book: ...`) are recognised:
the `Book:` line becomes the required text and the outline becomes the syllabus text.

**A whole folder:**

```
python manage.py import_syllabi ~/Syllabi                  # dry run: shows the plan, saves nothing
python manage.py import_syllabi ~/Syllabi --commit
python manage.py import_syllabi ~/Scans --course "BTH 3800" --as material --commit
python manage.py import_syllabi ~/Syllabi --map files.csv --commit
```

A `--map` CSV settles files whose course can't be found:

```
file,course,kind
Adobe Scan Apr 05 2026.pdf,BTH 3800,material
Sin-Outline.docx,BTH 3800,material
Degree Track.docx,,skip
```

Imports never overwrite text already in a master (except the syllabus text, by a new syllabus), and
an imported master starts **not ready** so you can check it first.

## Copying a term's sections forward

**Copy sections forward** (`/master-courses/copy-term/`, Dean and Administrator) sets up a new term's
sections from an earlier term: same courses, section letters, days, times, rooms, limits and
(optionally) instructors. Zoom links are not copied. Each new section gets its ready master course.
Sections that already exist in the new term are left alone.
