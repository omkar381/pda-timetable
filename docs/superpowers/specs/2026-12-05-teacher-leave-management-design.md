# Teacher Leave Management — design (v2.5.0)

## 1. Policy research (5 Dec 2026)

| Question | Finding |
|---|---|
| PDA / HKE Society leave rules online? | **Not found.** pdacek.ac.in has no staff service-rules or leave-rules link. Its "Mandatory disclosure" page carries an academic *Rules & Regulations* PDF whose text cannot be extracted, and it covers students. Search results mention HKE Society service rules but no copy of their text turned up. |
| VTU | VTU sets academic regulations; it does not set leave entitlements for staff of a private (aided / unaided) autonomous college. |
| AICTE | AICTE pay-and-service regulations exist; the leave clauses could not be confirmed from a primary source. |
| Karnataka (KCSR / Karnataka Leave Rules 1957) | These apply to **government servants**. They must not be applied to college staff automatically. |

**Decision:** every leave rule in the system is **configurable** and the defaults are marked **UNVERIFIED** and **disabled**.
A teacher cannot apply for a leave type until an administrator opens it, checks it against the HKE Society service rules
(or the office's circular), corrects it and presses **Verify & enable**. The system records who verified it and when.

Default types (all unverified, all editable): CL, Special CL, EL, Medical leave, Maternity, Paternity, On-duty (OD),
Compensatory off, Extraordinary leave / LWP, Academic leave. The figures are placeholders only, taken from
common practice in Karnataka engineering colleges. The Policy page states this.

## 2. Mapping the request onto this application

| Request | Here |
|---|---|
| ERP / HR Management | Menu **Leave** (admin, HOD, principal) |
| Teacher PWA | The faculty login, now an installable PWA (manifest + service worker), with a new **Take a leave** page |
| HOD | `admin` role. New `departments` list on the account; empty = all departments |
| Principal / Management | New `principal` role (leave approval + leave reports; read-only elsewhere). The super admin can act at any stage |
| Teachers, departments | Faculty records of the terms (merged across terms, newest wins). New optional **Employee ID** field on Faculty |
| Timetable | Final (else published) timetable of the newest term that has the teacher |
| File storage | `DATA_DIR/leave_files/` + metadata rows in SQLite (same as the rest: one DB in the data folder) |
| Notifications | New `notifications` table, bell in the menu bar, browser notification while the app is open. Web Push needs a push service + VAPID keys, which the offline desktop app cannot have, so it is not included |
| Multi-tenant | One institution per installation; isolation is by department (HOD scope) and by teacher (faculty sees only own) |

## 3. Data (SQLite, `app/leave.py`)

- `leave_types` (code, name, description, `config` JSON, active, verified, verified_by/at, revision)
- `leave_meta` key/value: weekly offs, off-Saturdays, academic-year start month, letterhead, reference-number prefix, low-balance threshold
- `holidays`, `leave_blackouts` (exam weeks etc.; block or warn; per leave type)
- `leave_apps` (snapshot of teacher name / designation / department / employee ID at the time; status; stage; chain; revision)
- `leave_actions` — every step with actor, role, time, comment (approval history)
- `leave_files` — attachments and sanction orders (versions; superseded flag; sha256)
- `leave_ledger` — every credit, accrual, carry-forward, debit, reversal and adjustment; `ref` is UNIQUE so the same debit or credit can never be written twice
- `leave_subs` — substitute arrangement per affected class
- `notifications`, `leave_counters` (reference numbers)

## 4. Rules

- Days are counted per leave type: `working` (skip weekly offs, off-Saturdays, holidays), `sandwich` (holidays *between* leave days count, those at the ends do not) or `calendar`.
- Half day (FN / AN) only for one date and only when the type allows it.
- Leave year per type: calendar, academic (start month configurable) or financial. One application cannot span two leave years.
- Credits are written lazily and idempotently: yearly credit, or monthly accrual (entitlement / 12), or manual only (e.g. comp-off), carry-forward capped by `max_carry_forward` and `max_accumulation`.
- Blocking checks: inactive type, cadre not eligible, overlap with own pending / approved leave, notice period, back-dating limit, maximum at a time, balance (unless negative allowed), missing document, blocking blackout. Warnings: warn-blackout, classes affected without substitute.
- Approval chain per type (`hod`, `principal`). Final approval runs in one DB transaction: status update guarded by revision → balance re-check → UNIQUE debit → history. Then the sanction order PDF is generated and stored.
- Cancellation of approved leave → reversal credit (UNIQUE ref), new PDF version stamped CANCELLED. Withdrawal of a pending application → nothing to reverse.
