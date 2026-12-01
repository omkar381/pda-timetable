# CIE test timetable + faculty login — design (approved 2 Dec 2026)

## Why
The HOD prepares every IA (CIE) test timetable by hand, one sheet per semester, with rooms,
concerned staff, invigilators and USN seating. Faculty have no way to see their own timetable.

## CIE tests (as the department does it today — from the signed sheets of 27-10-2026 / 21-11-2026)
- 3 IA tests per semester (1st, 2nd, 3rd / improvement), each over ~3 dates typed by the user
  (the calendar of events is tentative: IA-1 was 26–28 Oct in the calendar but held 29–31 Oct).
- Theory subjects only (labs excluded); 2 sessions a day, each 1 h 15 min.
- Each semester has its own session times on the same days (defaults, editable):
  III 10:00–11:15 / 2:30–3:45, V 11:30–12:45 / 4:00–5:15, VII 12:00–1:15 / 3:15–4:30.
  That is how the same rooms are reused by all semesters.
- All sections of a semester write a common subject in the same session; a CSD section writes
  its own equivalent (22CG51 with 22CS51 — matched by the digits of the code).
- Electives: a shared (Combined) class is one paper for all its sections at the same time.
- Each section sits in a fixed pair of rooms (Section.test_rooms; A → LH20 & LH21 …), half the
  class (by USN order) in each room.
- Two people per section: the "Concerned Staff" (subject teacher) and one "Faculty" invigilator.
  If the subject teacher is already needed elsewhere at an overlapping time, a second invigilator
  is assigned. Invigilators: fair spread (fewest duties first), never two places at overlapping
  times, never lab staff, never excluded (on leave) faculty.
- Output: PDF exactly in the sheet's format (one page per semester: header, table with Concerned
  Staff + Faculty + Classrooms, grey separators between sessions, seating arrangement, HOD
  signature), Excel, and a duty chart.
- Editable after generation: move a subject to another session, change an invigilator; re-checked.

## Faculty login
- New role `faculty` (view only, linked to a teacher by short name). Admin creates accounts for all
  faculty with one click: username = short name in lower case, one default password the HOD types,
  password change forced at first login.
- Faculty can only use: My timetable (Today card + week grid from the Final timetable of the latest
  term, else the latest published one) and their CIE duties.

## Calls made by Claude
- Slot order: fill earliest sessions first (last day may have one session, like the VII sheet).
- USN lists are optional (one per section, pasted); without them the seating column is blank.
- Test plans stored in a new `tests` table, rows recomputed from term data (like timetables).
