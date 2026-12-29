# Department Timetable

A web app that **makes, checks, edits and publishes** the class timetable for a college
department. It was built for the CSE & CSD department of PDA College of Engineering,
Kalaburagi, but it works for any department.

It handles the hard parts of a real engineering-college timetable:

- **Lab batch rotation.** Batch 1 does one lab while batch 2 does another lab in a
  different room at the same time, then they swap. Every batch does every lab once a week.
- **Shared classes.** Electives and open electives across several sections; fixed blocks
  such as the major project, COE, NSS and sports.
- **No clashes.** No teacher, section, batch, lecture hall or lab is ever in two places at once.
  Rooms are always big enough, and labs never cross the lunch break.
- **Teacher changes mid-semester.** "Fix after changes" removes every clash while moving
  as few classes as possible, and lists exactly what moved.
- **Checking a hand-made timetable.** Upload it from Excel and every rule is checked.

## New in version 2.5 — Teacher leave management

**The leave rules are not verified yet.** HKE Society / PDA College publish no service rules or leave rules online (checked 5 Dec 2026).
So every leave type starts **closed and marked Unverified**. The figures are placeholders, not college policy, and Karnataka government
(KCSR) entitlements are not applied. The HOD or super admin opens **Leave → Leave rules**, corrects each rule against the office
circular, records the source and presses **Verify & enable**. Changing a verified rule closes it until it is verified again.
Details: `docs/superpowers/specs/2026-12-05-teacher-leave-management-design.md`.

- **Faculty (installable app):** menu **Take a leave** shows balance cards, the application status and the sanction orders. **Apply for leave**:
  - pick the leave type, dates and full or half day, and give a reason, contact and documents;
  - before you submit, it shows the days counted (holidays and weekly offs follow each type's rule), the balance now and after approval, any rule broken, and your classes in those dates with free colleagues you can propose as substitutes;
  - nothing is deducted until the leave is approved;
  - you can withdraw a pending application or correct and resubmit one the HOD sent back.

  On a phone, open the site and choose *Add to Home screen* to install it.
- **HOD / principal:** menu **Leave**: applications waiting for you, the leave balance, the affected timetable with substitute choices, documents, and history. **Approve**, **Reject** (reason required) or **Ask for clarification**. Each leave type has an approval route (HOD, or HOD → Principal). An HOD sees only their departments (super admin: Users → *Leave approvals: change*). There is a new **Principal** role.
- **Sanction order (PDF):** made automatically on final approval.
  - It carries the college letterhead and emblem, a unique reference number (`PDACE/LV/2026/0001`), the particulars, the class arrangement and the approval record.
  - The signature and seal areas are left blank for the authority.
  - Preview, download and print it. **Regenerate** after a correction keeps every old version.
  - Cancelling an approved leave restores the days and issues a version stamped CANCELLED.
- **Balances:** a ledger of every credit and debit. Credits are yearly or monthly, with carry-forward and maximum accumulation, on a calendar, academic or financial leave year. A deduction can never happen twice. Manual adjustments need a reason and are logged. An institution-wide utilisation chart is included.
- **Leave calendar:** who is away each day, pending and approved, with holidays, restricted periods (exam weeks: block or warn) and a red mark when two or more from one department are away.
- **Reports** (Excel and PDF):
  - individual history;
  - department-wise, leave-type-wise, monthly and annual utilisation;
  - pending, rejected and leave without pay;
  - low balance.
- **Notifications:** a bell in the header and a browser alert while the app is open. Web push to a closed phone app is not included: it needs a push service and keys that the offline desktop app cannot have.
- **Faculty → Employee ID** column (printed on the order).

## Version 2.4.1 — desktop app stays responsive while generating

- On the PC application, **Generate** and **Fix after changes** now leave two CPU threads free for the window, the page and Windows. Before, the solver took every thread of a 4- or 8-thread laptop for the whole run, so the program lagged or showed "Not responding" until it finished. A 4-thread PC now solves with 2 threads (the demo still comes out with 0 clashes; it just takes a little longer). The online server still uses all threads.

## New in version 2.4 — I to IV year in one timetable

- **First year (I sem) is scheduled together with II–IV year** in one clash-free timetable, so a CSE teacher who also teaches a first-year class (Programming in C, C lab, IDT, ESC-I Essentials of IT) is never put in two places.
- **First-year rules from the Vice Principal's timetable**: sections sit in the First-year Block (FB LH01…), Physics lab and C lab run together and swap batches, Maths lab and CAED lab as whole-section blocks, Library and Centre of Excellence hours, and the **ESC-I basket fixed at the same time for every section** (Mon–Wed, period V).
- **Rooms can be kept for some classes only**: untick *Common* on a room (e.g. the First-year Block halls and labs) and it is used only by classes that name it; II–IV year classes never take those halls.
- **Only CSE staff are named for now**: Maths, Physics, CAED, Soft Skills and Kannada are taught by other departments and show as one note per section instead of many warnings.
- **First-year duties in other departments** (Planning → First-year duties): CSE staff also teach first-year sections of ISE, AI&DS, E&CE, EEE, Civil and Mechanical (Programming / Introduction to C and its lab, Introduction to AI, IDT). Their days and periods are fixed by the Vice Principal's timetable, so they are entered as fixed duties: the generator never gives that teacher a class at the same time, and the duties show on the faculty timetable, "My timetable", search and workload ("1st yr other depts" column). The demo carries all 28 from the 07.09.2026 sheet; checking the hand-made timetables finds real clashes (e.g. Prof. Sushmita: 5B AIML lab and I sem K Introduction to AI on Monday period IV).
- **I sem pages are signed by the Vice Principal (Academics) and the Principal** (Settings → First-year signature lines).
- The demo term carries the real I sem draft (sections A–E). Checking it against the department timetable finds a genuine clash: Prof. Shivani has the 5D AIML lab and the 1C IDT lab at the same time on Wednesday, periods VI–VII.
- Search understands first-year sections ("1A now", "I A Monday", "IA section") and FB halls ("FB LH01 free Tuesday"); "IA test" still means the IA test.

## New in version 2.3

- **Ask the timetable** — a search box in the menu bar (press **/** to jump to it) that answers plain questions from the
  approved timetable, using the current day and time:
  - *what is running in IIIB now* · *VII sem now* · *what is happening at 11.30 on Wednesday*
  - *where is Rekha now* · *Pankaj tomorrow* · *Rameshwari workload*
  - *Sayyada free on Tuesday* · *free halls now* · *free labs Friday P5* · *is LH22 free Thursday period 3* · *who is in L2 now*
  - *who teaches DSDO in 3B* · *when is OS for 3A* · *AIML*
  - *IA test VA* (from the CIE test timetables)

  It knows breaks, lunch, the Saturday half day, Sundays and after-college hours. Faculty accounts can use it too.

## New in version 2.2

- **CIE / IA test timetables** (menu **CIE tests**), in the department's own sheet format:
  - Choose the test (1st / 2nd / 3rd IA, Improvement), the dates and the semesters.
  - Theory papers only; two papers a day; each semester at its own times (III 10:00 & 2:30, V 11:30 & 4:00, VII 12:00 & 3:15), so the same halls serve all semesters.
  - Common papers are written together (a CSD section writes its own equivalent, e.g. 22CG51 with 22CS51). Shared electives are one paper.
  - Each section sits in its two test halls (Sections page → *IA test halls*), half the class in each, with the **concerned staff** and one **faculty invigilator**. Invigilation is shared fairly, never lab staff, never anyone marked on leave.
  - Seating by USN range (paste each section's USN list on the Sections page).
  - Click a subject to move the paper; click the staff cells to change invigilators. Every change is re-checked for hall and people clashes.
  - PDF (one page per semester, seating, HOD signature, duty chart) and Excel.
- **Faculty logins** (Administration → Users → *Faculty logins*): one click creates a view-only login for every faculty member
  (username = short name, e.g. `radha_b`). They must change the first password, then see **Today** (next class and room),
  their weekly timetable (from the Final or published timetable) and their IA test duties. Nothing else is open to them.

## New in version 2.1

- **Installable Windows application** (`PDA-Timetable-Setup-2.4.0.exe`):
  - Works with **no internet**.
  - Opens in its own window with the college emblem.
  - Keeps all data on the computer in `%LOCALAPPDATA%\PDA Timetable\data`.
- **Accounts:**
  - Super admin `omkar` manages every account, including the HOD's. There is no separate super-admin page: it uses the same Users screen with more rights.
  - HOD admin `hod_cse` approves timetables as **Final**, which locks editing, and manages editors and viewers.
- **College rules learned from the printed timetable:**
  - Saturday is a half day; only COE activities may use Saturday afternoon.
  - Period VII is kept for labs.
  - L1 and L5 hold two batches at once.
- **Internet deployment:** the server on Render and the website on Vercel or Cloudflare Pages.

## Default accounts (change the passwords after the first login)

| Username | Password | Role |
|---|---|---|
| `omkar` | `omkarpada@123` | Super admin: everything, including the HOD account |
| `hod_cse` | `pdacek@1956` | Admin (HOD): approves Final timetables, manages editors and viewers |

These accounts are created only on a new, empty installation. On a public server, set `TT_SUPERADMIN_PASSWORD` and
`TT_ADMIN_PASSWORD` so that the passwords written in this guide are never used on the internet.

## Install on a college PC (offline)

1. Run **`PDA-Timetable-Setup-2.4.0.exe`**. It installs for the current user, so no administrator rights are needed.
2. Open **PDA Timetable** from the Start menu or the desktop shortcut.
3. Log in with one of the accounts above.

- Data and backups stay on that PC, in `%LOCALAPPDATA%\PDA Timetable\data`. Copy that folder to back everything up.
- Uninstalling keeps the data folder.

**To build the installer yourself:**

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build_exe.ps1
```

Inno Setup 6 must be installed first (`winget install JRSoftware.InnoSetup`).
The installer is written to `installer\Output\`.

## Put it on the internet (Render + Vercel / Cloudflare Pages)

1. **Server on Render:**
   1. Push this folder to GitHub.
   2. In Render, choose New → Blueprint and select the repository. `render.yaml` sets everything up.
   3. Enter `TT_SUPERADMIN_PASSWORD`, `TT_ADMIN_PASSWORD` and (after step 2) `TT_CORS_ORIGINS`.
   4. Keep the persistent disk (a paid instance type); without it the data is lost on every restart.
2. **Website:** build the site, pointing it at the Render address:

   ```
   python deploy/build_frontend.py --api https://<your-service>.onrender.com
   ```

   Deploy `deploy/frontend-dist` as a static site:
   - **Vercel:** `vercel deploy deploy/frontend-dist --prod`
   - **Cloudflare Pages:** upload the folder, with no build command.

   `vercel.json`, `_redirects` and `_headers` are included.
3. **Connect them:** on Render, set `TT_CORS_ORIGINS` to the website address, e.g. `https://pda-timetable.vercel.app`.

The website signs in with a token (sent as an `Authorization` header), so it works even when the browser blocks cross-site cookies.

## New in version 2.0

- **College format everywhere:** the screen, the PDF and the Excel export follow the department's own printed timetable.
  - Day blocks with sections grouped by semester (IIIA–IIIE, VA–VE, VIIA–VIID).
  - A lunch column between periods IV and V.
  - Labs written as `DSC C1-(L6) / CP C2-(L5)`.
  - Electives merged across the sections that share them.
- **PDF downloads with the college letterhead and emblem:**
  - Master timetable on 2 pages, plus a subject-allotment page with a lab note and signature lines.
  - Section-wise, faculty-wise and room-wise PDFs.
- **Half days and blocked periods:** college-wide no-class periods (e.g. Saturday afternoon) and periods blocked for one section only. The generator never uses them, and the checker flags any class placed there.
- **College-style filling:** a "fill morning periods first" preference, like the hand-made timetable.
- **Import from PDA College data:**
  - The department's 55 faculty and lab staff.
  - Subjects for each semester of the 22 Series (CSE III–IV and CSD III–VIII, from the official schemes on pdacek.ac.in) and the 25 Series III semester.
  - Schemes not published on the website are marked *verify with department*.
- **Compare:** a scorecard and side-by-side view of any two timetables, for example the hand-made one against a generated one, using exactly the same rules.
- **Enterprise interface:** college header strip, top menu bar, dense data tables and a footer crediting the developer.

## What it does

| Area | Features |
|---|---|
| Data | Rooms, teachers (cadre, weekly limit, unavailable and "prefer not" slots), sections (students, batches, home hall), subjects (L-T-P), classes, lab rotation groups, shared / fixed activities. Excel import and export. Data check with clear messages. |
| Generate | Google OR-Tools CP-SAT solver. All hard rules are guaranteed. It also tries to avoid free periods, last periods, long teaching runs and "prefer not" slots. If something cannot fit, it places everything else and lists what is missing. |
| Check | An independent checker re-checks every timetable: generated, edited or imported. It covers clashes, room size, missing rooms or teachers, breaks, daily and weekly limits, hours per subject, and lab rotation. |
| Edit | Click any class to see the best slots to move it to (green = no new problem); a free room is picked automatically. You can also lock classes and undo. |
| Fix after changes | Minimal-change repair against the current timetable, with a list of what changed. |
| Output | Master grid in the college format; sheets per section, teacher and room; workload; room use; CSV for the ERP (e.g. Contineo); print with signature lines; a public read-only link for students. |
| Safety | Logins with roles (viewer / editor / admin). Every change is saved with a revision number, so nobody silently overwrites another person's work. Audit log, JSON backup and restore. |

## Run it on Windows (simplest)

You need **Python 3.10 – 3.12** from python.org. Tick "Add to PATH" when installing.

1. Double-click **`run.bat`**. The first time, it installs the libraries; this takes a few minutes.
2. Open **http://localhost:8000**.
3. Log in as `admin`. The first password is in **`data\FIRST_ADMIN_PASSWORD.txt`**.
   Change it under your user name (top right), then delete that file.

To let other computers on the college network use it, run `run.bat -Lan`. Other computers
then open `http://<this-computer's-IP>:8000`. Allow port 8000 in Windows Firewall if asked.

## Run it with Docker (server or cloud)

```bash
export TT_ADMIN_PASSWORD='choose-a-strong-password'
docker compose up -d --build
```

Then open `http://<server>:8000`. Data is kept in the `timetable-data` Docker volume.

To put it on the internet, run it behind a web server with HTTPS, such as Caddy or Nginx,
and set `TT_SECURE_COOKIES=1`. A minimal Caddyfile:

```
timetable.example.edu {
    reverse_proxy 127.0.0.1:8000
}
```

## Settings (environment variables)

| Variable | Meaning | Default |
|---|---|---|
| `TT_DATA_DIR` | Where the database and keys are kept | `./data` (`/data` in Docker) |
| `TT_ADMIN_USER` / `TT_ADMIN_PASSWORD` | First admin, created only when there are no users yet | `admin` / random, written to `FIRST_ADMIN_PASSWORD.txt` |
| `TT_SECRET_KEY` | Signs login cookies | random, saved in `data/.secret_key` |
| `TT_SECURE_COOKIES` | `1` = cookies only over HTTPS | `0` |
| `TT_SOLVER_WORKERS` | CPU threads for the solver | up to 8 |

Run **one** server process (`--workers 1`), because generation jobs run inside the server
process. One process is plenty for a department.

## Backups

- The whole database is the file `data/timetable.db`. Copy it while the app is stopped.
- Or use **Excel & backup → Download backup** for each term. Restore it from the Terms page.

## How to use (coordinator)

1. **Terms → New term** (or *Copy as new term* from last semester). **Load PDA demo** shows a full example.
2. **Settings:** days, periods, tea and lunch breaks, daily limits, weekly limit per cadre.
3. **Rooms, Teachers, Sections, Subjects.** Or fill everything in Excel (*Excel & backup*) and upload it.
4. **Classes:** one row per lecture or tutorial: section, subject, teacher, times a week.
   *Add a section's classes from the scheme* fills these from the subjects' L-T-P.
5. **Lab batches:** rows with the same section and group rotate. For example, 5A group A = CN lab + AIML lab.
6. **Shared / fixed:** electives across sections, open electives, project blocks, COE, NSS.
   Use *Fixed start* to pin a slot.
7. **Overview:** fix every data **error**. Warnings are advice; for example, hours that don't match the scheme.
8. **Timetables → Generate.** Open the result. Click any class to move it, lock what must not move,
   print it, export it, and publish the student link.
9. **When teachers change:** edit the Classes tab and save, then open the timetable and click
   **Fix after changes**. Compare the old and new versions in *Compare*.

## Development

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q          # 19 tests: rules, generator, repair, full API flow
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Code map:

| File | What it does |
|---|---|
| `app/models.py` | Data model, with validation |
| `app/expand.py` | Turns the data into schedulable units, including the lab rotation maths |
| `app/checker.py` | Independent rule checker, data check and summaries |
| `app/solver.py` | CP-SAT generator, minimal-change repair and hall assignment |
| `app/excel_io.py` | Excel import and export |
| `app/main.py` | Web API |
| `app/store.py` | SQLite storage |
| `app/auth.py` | Logins |
| `static/` | Web screens in plain HTML/JS, with no build step |

**About the demo data:** it was typed by eye from phone photos of the department's printed
odd-semester 2026-27 timetable and allotment sheets. Verify it on paper before showing
results to anyone.

### Online demo data (v2.5.1)

On Render the free plan wipes the database at every restart. With `TT_MOCK_DATA=1` (set in `render.yaml`)
the server refills an empty database at start-up from `app/mock.py`: the demo term with its final timetable,
a login for every faculty member (username = short name, e.g. `radha_b`) and for the `principal`, fixed-date
holidays, and ten leave applications in every state. All demo logins share one password: `TT_MOCK_PASSWORD`,
or the default in `app/mock.py`. Leave types are switched on for the demo only; their rules remain unverified
placeholders. Remove `TT_MOCK_DATA` before real use.

The website shows an **Install app** button on phones (Chrome's install prompt, or the steps for iPhone Safari).

### Permanent data on the free plan (v2.5.2)

`app/backup.py` keeps the data in a private GitHub repository: the database and leave documents are saved
within a minute of any change (and at shutdown), and restored when the server starts with an empty disk.
On Render set `TT_BACKUP_REPO` (e.g. `omkar381/pda-timetable-data`) and `TT_BACKUP_TOKEN` (a fine-grained
token with *Contents: Read and write* on that repository only). `/healthz` shows `"backup": true` and the
time of the last save. Demo data is added only when nothing was restored.


### Requests of the teachers, and restoring deleted work (v2.11.0)

- **Requests** (`app/desk.py`, `static/desk.js`, phone screens in `static/phone.js`): a teacher reports a problem (a room, a laboratory, the
  timetable, something else) or asks for a short permission to leave for an hour or two. Both arrive in the inbox of the department's HOD, who
  answers them there. A permission shows the classes that fall into its time and how many were given in that month; the app sets no limit of its
  own, because the college has not given one. An approved permission makes the teacher busy at that time when substitutes are looked for. Nothing
  is taken from a leave balance. Teachers use only addresses below `/api/requests/mine`.
- **Recently deleted** (`app/trash.py`, on *Academic terms*): deleted terms, timetables, examinations and seating plans are kept for 30 days and
  come back whole. If another timetable was approved in the meantime, the Final one of a restored term comes back as Tentative.
- After *Start real use* the demo term can no longer be loaded. The list of the server's addresses (`/openapi.json`) is no longer served.

### From the demo to real use (v2.10.0)

- **Administration > Demo and real use** (`app/golive.py`, `static/golive.js`), for the super admin. *Make fresh demo records* renews the
  invented leave records and circulars with dates counted from today. *Start real use* is done once: it removes those records, keeps
  timetables, master data, examinations, holidays, rules and the accounts of the super admin and the HOD, and gives every teacher and the
  principal a first password of their own, on slips to print. After that neither step can run again, and `TT_MOCK_DATA` has no effect.
  *Make new slips* gives new first passwords to those who have not logged in yet.
- **Small servers:** at most 8 requests are worked on together (`TT_THREADS`), password checks take turns, and prepared timetables are kept
  in memory until a term, timetable or examination changes (`app/keep.py`; what it returns is shared, so never change it). Measured in a
  container with 512 MB: 58 teachers logging in at the same second, all exports and the generator peak at about 320 MB. With 0.5 CPU everybody
  is in after 17 seconds; with the 0.1 CPU of a free plan it takes about a minute and a half.
- A changed or reset password ends the other sessions of that account.

### The teachers' phone app (v2.10.0)

- **Who sees it:** a teacher's login on a phone, in the browser or installed from *Add to Home screen*. At a computer or on a tablet teachers
  get the website, and the HOD, the principal, the administrators and the editors get the website everywhere.
- **Files:** `static/phone.js` (screens), `static/phone.css` (everything inside `#phone` or `body.tp`), `static/fonts/` (Mona Sans, SIL Open Font
  License). `app.js` hands over to it in `showPage()`; without that line teachers have the website on the phone again.
- **Same data, same rules:** it uses the calls of the website. New are `GET /api/leave/me/days` (what really happens on each day: no classes on
  a holiday, on own leave or during the students' examination; exam duties; classes taken for colleagues) and
  `GET /api/leave/me/requests/answered`. Tests: `tests/test_phone.py`.

### Inbox, circulars, phone messages, offline timetable (v2.9.0)

- **Inbox** (`app/inbox_api.py`, `static/inbox.js`): first page of the HOD and the principal. Leave, classes without a teacher and
  examinations with errors, the most urgent first. Applications without a problem can be approved together. The list of terms moved
  to *Academic terms* (`#/terms`).
- **Circulars** (`app/circulars.py`): to all, to departments, to chosen teachers or to the HODs, with an attachment. Teachers confirm
  with *I have read this*; the sender sees who has not and can send a reminder.
- **Phone messages** (`app/push.py`): Web Push, without an outside account or fee. Needs HTTPS. The key of the server is made at the first
  use and kept in the database; if the database is lost, everybody has to turn messages on again. iPhone: only after *Add to Home Screen*.
- **Morning e-mail:** 07:30 Indian time on working days, only to people for whom something waits. *Leave rules -> E-mail* changes the time.
  The server must be awake at that hour (on a free host a pinger is needed); if it wakes later, the mail goes out then, until noon.
- **Without internet:** a teacher's own timetable is kept on the device after each visit and removed at logout.

### Colleague requests, analysis and examinations (v2.8.0)

- **Leave with consent.** The form shows every class that would be missed and the teachers who are free. The applicant asks a
  colleague, the colleague accepts in the app or from the e-mail, and only then can the application be submitted. The HOD sees who
  agreed. Can be switched off under *Leave rules -> Working days & letterhead*. New types: Commuted Leave and Restricted Holiday
  (closed until the HOD verifies them).
- **Analysis:** free labs and halls on a date, all classes in an hour, one class, day-wise, subject allotment, fair hours; Excel export.
- **Fair hours** is a goal of the generator (*Settings*): nobody always gets the same hour.
- **Examinations:** CIE and SEE, squad, attenders who bring the papers, duties sent to the faculty, seating plans, table stickers.
- **User manual:** username menu -> *User manual* (`static/manual/`). After changing `manual.html`, print it to PDF from Edge or Chrome
  and replace `Timetable-User-Manual.pdf`.

### Reliability release (v2.7.0) - fixes from the institutional audit

- **Approval gate:** a timetable can be approved as Final or published only when the checker finds no mandatory-rule error. Only one Final per term (the earlier one goes back to Tentative). A Final or published timetable cannot be deleted; a published timetable that is edited refreshes its public page.
- **Arrangements stay true:** after any change to faculty/rooms data, timetables, examinations, holidays or term dates, every approved leave that still has days to come is re-checked and its class arrangements corrected (history is never rewritten). Several leaves of the same days are now allotted *together* for maximum coverage.
- **Examinations:** the exam planner never gives duty to a teacher on approved leave or one whose class is still running; exam sessions suspend the classes of the semesters that write them; duties of faculty removed from the term are re-assigned; papers on a declared holiday are flagged.
- **Shared faculty:** a teacher who is in two terms (e.g. CSE and CSD) is checked against both timetables.
- **Term dates:** *Dates* on the term list set when a term is in force; leave arrangements use the term in force on each leave date. Terms are no longer chosen by "last edited".
- **Leave:** HOD/principal can *Change dates* of an approved leave (balance adjusted by the difference); a holiday declared later recounts the days and refunds; carry-forward no longer depends on who opened the balance page; a refund after year end is carried or lapsed, never stranded; monthly accrual adds up to exactly the annual entitlement; a corrected application with changed dates goes back to the HOD.
- **Accounts:** *Deactivate / Activate* on the Users page (history is kept). Built-in default passwords must be changed at first login.

### Automatic substitutes and leave mail (v2.6.0)

**Substitutes.** When the last approver approves a leave, every class, lab session and CIE exam duty of the teacher in
those dates is given to a free colleague at once (`app/substitute.py`). A colleague is never chosen if they are the absent
teacher, on approved leave (half days respected), marked unavailable, in a class or exam duty of their own at that hour, or
already covering something else at that hour (this leave or any other). Lab staff take laboratory sessions only; teachers marked
away for a CIE test do not invigilate. Among the free: teachers of the same section first, then of the same subject, then of the
same semester, then anyone; the lighter day and the fewer earlier substitutions win ties. A class nobody can take stays visible as
"No free teacher" with the reason, and the HOD is told. Choices the HOD makes by hand are kept while they stay valid; a choice that
would double-book someone is refused. If a substitute later gets leave, the classes that counted on them are re-arranged. The HOD
can press **Allot automatically** on any open or approved application. **Class arrangements** (menu Leave) shows and prints the
slip of a day; Reports has *Class arrangements* and *Substitution duty by teacher*.

**Mail.** Leave → Leave rules → *E-mail*. For Gmail use `smtp.gmail.com`, port 587, STARTTLS, the Gmail address and a Google
App Password. The password is kept in `mail.json` in the data folder (not in the database or the cloud backup); on Render use
`TT_SMTP_HOST`, `TT_SMTP_PORT`, `TT_SMTP_USER`, `TT_SMTP_PASSWORD`, `TT_SMTP_FROM`, `TT_PUBLIC_URL`. The HOD (and principal) gets a
mail for every application with **Approve** and **Reject** links that work without logging in (one account, one version of the
application, 7 days; opening a link only asks, nothing is decided until the button is pressed). Teachers get the decision and
their class arrangements, substitutes get their classes. A failed mail never stops a leave; Recent mail lists every attempt.
Addresses: HOD / principal on the E-mail tab (own address, or any by the super admin), teachers on *Take a leave* or the Faculty page.
