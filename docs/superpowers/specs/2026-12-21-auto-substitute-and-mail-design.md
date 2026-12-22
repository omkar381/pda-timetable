# Auto substitute allotment and HOD mail — design (v2.6.0)

## Intent
When a teacher's leave is finally approved, every class she would miss (lecture, lab, CIE invigilation) is covered
automatically by a free colleague, with no clashes. The HOD is told by e-mail when a leave is applied for and can
approve or reject from the mail. Teachers and substitutes are told by e-mail and in-app.

## Goals
- No double booking: a substitute is never busy in the timetable, never on approved leave, never on a CIE duty at that
  time, and never already covering another slot at the same time (also across different leave applications).
- Ranking: (1) teacher of the same section(s) for another subject, (2) teacher of the same semester/class,
  (3) any free teacher. Ties: lightest load that day, then fewest substitutions so far.
- Lab sessions go to lab-capable staff only; lecture classes never to lab-only staff (existing LAB_CADRES rule).
- A period nobody can cover is flagged "unfilled" for the HOD; never guessed.
- Re-allot when anything changes (substitute applies for leave later, leave cancelled, timetable changed).

## Non-goals
- Teachers starting a leave by e-mailing the college Gmail (user: not needed).
- Receiving mail, web push, SMS.

## Approaches
1. Extend the existing `impact()` in leave_api.py and add a ranking step (chosen): smallest change, same data.
2. Separate scheduling service — rejected: duplicates timetable loading.
3. Solve substitutes with CP-SAT for the whole leave at once — rejected for now: greedy with a fixed order is
   explainable to the HOD; a full-leave pass handles multi-day leaves (assignments see earlier ones as busy).

## Design
- New `app/substitute.py`: pure engine. Input: teacher on leave, slots, teachers, busy map, away map, existing
  substitutions (other leaves), exam duties. Output: per slot an assignment (+ reason) or unfilled (+ why).
- `leave_subs` gets `source` (auto/manual), `reason`; engine runs on final approval inside the same flow, and via
  `POST /leave/apps/{id}/reallot`. Manual choices by HOD are kept (locked) on re-allot.
- Exam/CIE duty of the absent teacher also becomes a slot (invigilator replaced by a free non-lab teacher).
- `app/mailer.py`: SMTP (Gmail app password via env / settings page), HTML+text, send in background thread,
  outbox table `mail_log` (to, subject, status, error). Teacher email stored on Faculty; HOD email on user account.
- Mail to HOD carries signed one-click Approve / Reject links (HMAC token, expiry, single use).
- Pages: Arrangements (per day, printable slip), substitution report per teacher, unfilled queue.
- Mail is optional: if SMTP is not configured everything works in-app and the outbox shows "not configured".

## Left to the builder
Wording of mails, exact layout of the Arrangements page (existing enterprise look: top bar, dense tables, no emoji).
