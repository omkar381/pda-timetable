# PDA Timetable Management System - Institutional Functional Test Report

**Version tested:** timetable-app v2.6.0 working tree (uncommitted, as found on 2026-12-21). **Method:** black-box + white-box functional audit, 10 test modules
(`timetable-app/audit/`), independent verifiers, isolated temporary database. **Production code and production data were not modified or opened.**
Baseline only: no remediation was authorised, so no "after fix" re-runs exist.

## VERDICT: NOT READY FOR DEPLOYMENT

Reason: 4 confirmed High-severity defects (D-01, D-05, D-06, D-08) breach mandatory invariants that the release criteria require to hold (plus 8 Medium and 3 Low defects), only 2 of 8 disaster simulations
pass, and the leave rules themselves are still unverified placeholders. The good news is equally concrete: the leave approval workflow, role permissions,
leave-balance accounting under normal and concurrent use, solver correctness and honesty on impossible data all held up under adversarial testing.
Every defect below is reproduced by an automated test that fails today and will pass once the defect is fixed.

## 0. Headline numbers (all from executed tests, nothing assumed)

| | |
|---|---|
| Tests executed | **158** (pytest nodes, 121 distinct test IDs; AU01 is a 38-row parametrised permission matrix) |
| Passed / Failed / Blocked / Not executed | **125 / 33 / 0 / 0** |
| Of the 33 failures | 19 tests tied to defects D-01..D-13, 6 failing disaster simulations (composites of the same defects), 3 policy questions, 3 unsupported features, 2 optimisation weaknesses |
| Disaster simulations | **SIM4 and SIM5 pass; SIM1, SIM2, SIM3, SIM6, SIM7, SIM8 fail** (all 8 executed to the end) |
| Project's own pre-existing suite | 89 pass / 1 fail (`tests/test_leave.py::test_apply_approve_deducts_once_and_makes_order`; it appears to assume the leave falls in the current calendar year, so it breaks from 21 Dec when the leave lands in 2027; a date-sensitive test, not shown to be a product fault) |

Internal checks inside single tests: AC01 reconciles three teachers' balances against an independent reference after each of 120 random operations
(at least 300 comparisons actually made, 0 mismatches); SB04 compares the substitute engine with an exhaustive search on 300 random instances (0 shortfalls, 0 ineligible picks);
LV02 runs 60 property-based examples of day counting against an independent counter (0 differences); SB01 independently audits 14 random multi-absence days.

## 1. Confirmed defects

Severity: High = breaks a mandatory institutional invariant and can cause a wrong timetable, duty or arrangement to be acted on; Medium = wrong or
inconsistent record, workaround exists; Low = cosmetic or tiny numeric effect. Test IDs are in `audit/t_*.py`; re-run one with
`pytest audit/t_timetable.py -k TT12`.

| ID | Module | Sev | What happens | Regression test |
|---|---|---|---|---|
| D-01 | Timetable approval/publication | **High** | Any timetable can be approved Final and published, however invalid. A *partial* timetable with 2 of 4 weekly sessions of a subject missing was approved Final (HTTP 200); a timetable with a teacher clash created by one manual edit was approved Final, and the edit response gave no warning. `patch_tt` and `publish` (main.py:800, 1217) check only the role; `_store_result` stores "partial" results as normal drafts. | TT11, TT12 |
| D-02 | Timetable lifecycle | Medium | An Editor can delete the approved Final timetable (HTTP 200) although only the HOD may withdraw its approval; the leave arrangements built on it are left dangling (main.py:824, `need("editor")`, no status check). | TT13 |
| D-03 | Timetable lifecycle | Medium | Two timetables of one term can both be Final; nothing is superseded. Readers (`pick_tt`, `/api/my`, search) silently take the newest-created one. | TT14 |
| D-04 | Publication | Medium | A published (Tentative) timetable can still be edited; the public snapshot stays on the old version with no "outdated" marker while faculty pages read the live entries. | TT15 |
| D-05 | Substitute/arrangement reconciliation | **High** | Arrangements are written only when a leave is approved or "Allot" is pressed. They are never revalidated when the term data, timetable, Final status, exams or holidays change afterwards. Reproduced: substitute made unavailable (SB12); substitute then given an exam duty at the same hour (SB13); exam deleted but its duty arrangement stays confirmed (SB14, "cancelled examinations must not retain active duties"); Final timetable replaced -> arrangements point at classes that no longer exist and new classes have no arrangement (XM01); substitute leaves the term -> arrangement still names them (XM05). Also visible in SIM1, SIM2, SIM8. No hook exists in save_term, patch_entry, save_test, set_people, move_paper, delete_test, patch_tt or delete_tt. | SB12, SB13, SB14, XM01, XM05 |
| D-06 | Examinations vs leave | **High** | The exam planner ignores approved leave: regenerating a plan assigned 2 duties on the leave date to a teacher on approved leave (SB15); an exam created after the leave was approved leaves the teacher's duty with no arrangement row and no flag (SIM7 final state). `cie.assign_people` / `cie.build` know nothing about leave. | SB15, SIM7 |
| D-07 | Examinations vs faculty list | Medium | After a teacher is removed from the term, their exam duties stay in the plan as ghost assignments (`tname` returns "?"; no issue raised) (SIM8). | SIM8 (exam_ghost) |
| D-08 | Shared faculty across terms | **High** | Substitutes and a teacher's affected classes are computed from the single newest term that holds the teacher (`directory()` / `engine_for`). A teacher who is in both a CSE term and a CSD term was chosen as substitute for a CSE class while teaching a CSD class at that hour (SB19), and on their own leave only 1 of 2 classes was accounted for (SB20). Safe only if both departments live in ONE term (as the demo data does); the system neither enforces nor warns. | SB19, SB20 |
| D-09 | Leave accounting | Medium | Carry-forward needs the previous year's account to exist, and accounts are created lazily when someone views or applies. A teacher whose 2026 account nobody opened carries 0 days of Medical Leave into 2027 instead of up to 10. Carry therefore depends on page views (`ensure_credits`, `has_prev`). | AC06 |
| D-10 | Leave accounting | Medium | Cancelling an approved leave after its leave year has closed refunds into the closed year: the 2 days sit as +2.0 in CY2026 and are neither carried nor lapsed (AC05: carry stayed 8.0). | AC05 |
| D-11 | Leave accounting | Low | Monthly accrual rounds each month to 2 dp: 10/12 = 0.83 x 12 = 9.96, so 0.04 day per teacher per year per monthly type silently disappears. | AC02 |
| D-12 | Calendar / leave / arrangements | Medium | A holiday declared after approval changes nothing: 3 days still charged for a leave that now has 2 working days, and 2-5 arrangements stay "confirmed" on the holiday (LV20, XM03, SIM6). No flag is raised. | LV20, XM03, SIM6 |
| D-13 | Term selection | Medium | Which term drives a teacher's leave arrangements is "most recently updated term". Renaming or saving an OLD term makes it newest and silently switches every teacher's arrangements to that term's timetable (XM06). | XM06 |
| D-14 | History display | Low | The detail page of an approved semester-1 leave recomputes "impact" against the current (semester-2) timetable, so history is displayed against the wrong timetable. The stored arrangement rows stay correct (SIM3). | SIM3 |
| D-15 | Validator | Low | The solver treats a unit's `max_per_day` as hard, but the production checker reports it only as a warning, so a manual move with "0 new errors" can break it (found in SIM8). Independent verifier VF07 documents the gap. | VF07, SIM8 |

## 2. Unsupported features, policy questions, optimisation weaknesses (not counted as defects)

**Unsupported**
- U-01 No effective dates on terms or timetables (XM07, XM08): "historical and future-effective timetable versions" cannot exist. Leave for any date uses the newest term's Final timetable; a leave across a semester change is arranged entirely from one semester's timetable.
- U-02 Approved leave cannot be extended, shortened or re-dated (LV25): only cancel + re-apply (SIM2/SIM6 used that route successfully).
- U-03 There is no "deactivate" for faculty; an account can only be deleted (AU05 shows history survives deletion).

**Policy questions for the HOD / Principal (the audit did not invent answers)**
- P-01 An HOD who is also a faculty record can approve their own leave (LV18, HTTP 200). Is self-approval acceptable, or must the Principal decide?
- P-02 After a Principal's clarification request, a teacher can change dates/type and the application returns to the PRINCIPAL stage, skipping a second HOD look (LV14: 1 day became 5 days that way).
- P-03 Exam duty versus regular class: in the normal dataset 8 invigilation duties overlap the holder's own class/lab (EX07). Are classes suspended during CIE?
- P-04 All 10 leave types ship as "UNVERIFIED placeholder" rules; the real PDA / HKE rules were never confirmed. Also unconfirmed per project notes: COE meaning, lab seat counts, workload rule (16/14 vs 18/14/12), CSE V-VII schemes.
- P-05 Should a leave be cancellable after it has been taken (retrospective cancellation refunds days)? Currently yes.
- P-06 The Principal can cancel any department's approved leave; CL/OD chains have no Principal step.

**Optimisation weakness (O-01)** Substitutes are chosen leave-by-leave at approval time. When several leaves are approved one after another, an earlier choice can leave a later class uncovered although a better global assignment exists: reproduced with the exact "Class A / Class B / Faculty X / Faculty Y" example (SB03: covers 1 of a possible 2) and in 2 of 14 random multi-absence days (SB01, one class each). Within a single leave the engine reached the exhaustive optimum in 300/300 random instances (SB04) and in SB02, SB06, SB07 (half the department absent: optimum reached). Maximum coverage is not a stated requirement, so this is not a correctness failure.

## 3. What passed (evidence of strength)

- **Authority and permissions:** 44/44. The 38-operation x 6-role matrix (Super Admin, HOD, Editor, Viewer, Principal, Faculty) matched the documented role model exactly; an HOD cannot create or alter another HOD/principal/super admin; demotion takes effect on the next request; faculty cannot read, withdraw or act on colleagues' leave; HOD department scope is enforced and re-evaluated when departments change (AU01-AU07, LV10, LV16, LV17, XM04, SIM4).
- **Leave workflow:** valid transitions, skipped-stage refusal (principal before HOD, HOD at principal stage), replayed/stale approvals (409), approval after cancellation/rejection refused, repeated cancellation refunds once, pending/rejected leave never debits, failed approval leaves no partial record (LV07), clarification blocks decisions until resubmitted.
- **Concurrency:** 4 simultaneous approvals -> exactly 1 accepted and 1 debit; approve/reject/cancel race -> 1 winner; two applications racing for the last balance -> exactly 1; competing approvals for the only free substitute, manual vs automatic allocation, and exam move during allocation all ended consistent (LV21-23, RC01-03, TT16-17).
- **Accounting:** at least 300 reference comparisons after random apply/approve/reject/cancel/withdraw/adjust/replay sequences, 6 checkpoints in SIM6 and the leave-year/lapse/carry cases (AC01, AC03, AC04, AC07-AC10) all reconcile exactly; only D-09..D-12 deviate.
- **Timetable solver:** small, normal (3 sections, 12 staff) and complex (54 faculty, 14 sections, 3 semesters, shared electives, lab rotations, Saturday half day: feasible in 107 s) datasets all passed the independent verifier with 0 hard violations and exact required hours; seven impossible configurations in six tests (teacher overload, one hall for three sections, conflicting fixed periods, never-available teacher, excess hours, missing lab, unsynchronisable elective) were refused, reported infeasible/partial with an unplaced list, or timed out - never presented as success. Repair moved 1 session where the independent lower bound was 1 (TT18) and a failed repair left the approved timetable byte-identical (TT19, SIM7).
- **Substitute engine safety:** across SB01 (14 days, up to 10 absent staff), SB05 (everyone absent: every class flagged unfilled), SB06 (one free colleague), SB07 (half department), SB08 (substitute later on leave -> reassigned), SB09, SB10 (repeat allocation idempotent), SB11 (cancel reconciles), SB17 (same-section preference), SB18 (A->B->C cascade): 0 ineligible substitutes, 0 double bookings, 0 silently missing classes at the time of allocation.
- **Examinations:** generated plans have no section/hall/person conflicts and full cover (EX01); unplaceable papers and short staffing are individually flagged (EX02, EX03); manual double-booking and clashing moves are flagged as errors (EX04, EX05); shared electives are synchronised (EX06); capacity shortfalls flagged (EX08).

## 4. Independent verification results

- **Independent timetable verifier** (`verify.py`, re-derives lab rotation, room sharing, breaks, closed slots, availability, per-day/week limits from the raw data model, never imports the production solver/checker): 0 hard violations on every generated timetable; self-test VF01-VF08 proves it detects 9/9 seeded fault classes (teacher clash, section clash, room clash, capacity, break crossing, closed slot, missing session, unavailability, orphan). It found one place where it is stricter than production (same-day limit, D-15).
- **Independent substitute oracle** (own candidate pool: leave, regular classes, labs, exam duty, other substitutions, unavailability, lab-staff rule, invigilation exclusion) audited every arrangement in SB, XM and SIM tests; two independent maximum-coverage models (exhaustive search and CP-SAT) agree on 60 random cases (VF08).
- **Not done (honest gaps):** exhaustive enumeration of all feasible full timetables for a tiny problem was not performed (verifier + solver status only); the hand-typed demo timetable (imported rows) was not independently verified; no single dataset with "hundreds of leave applications" was built (leave volume was spread across tests); no true multi-year historical dataset (year transitions were emulated with a patched clock for specific accounts and SIM8's month-by-month calendar); batch-specific leave/timetable modifications and lab-rotation changes after publication were not separately tested; PDF/Excel/e-mail/notifications/UI/infrastructure/penetration testing excluded as instructed.

## 5. Remaining operational risks (if used before fixes)

1. A Final timetable may carry clashes or missing classes and nobody is stopped (D-01).
2. Any later change silently invalidates already-confirmed arrangements; teachers may be told to cover a class at an hour they cannot (D-05). Workaround: press "Allot automatically" on every approved leave after any change.
3. Exam duties can fall on teachers who are on leave, and nothing alerts the HOD (D-06).
4. Keep CSE and CSD in ONE term; do not edit or rename older terms while a newer term exists (D-08, D-13).
5. Leave balances for 2027 onward: open every teacher's balance in each year (to materialise accounts) and re-check carry-forward and refunds manually until D-09/D-10 are fixed.
6. All leave rules are placeholders until the office verifies them (P-04).

## 6. Release acceptance criteria

| Criterion | Met? |
|---|---|
| All critical institutional invariants verified | No - see D-01, D-05, D-06, D-08 |
| All critical functional tests pass | No - 33 failing tests |
| No unresolved critical/high defects | No - D-01, D-05, D-06, D-08 |
| Timetables independently validated | Yes for generated ones; no approval gate (D-01) |
| Leave balances mathematically reconciled | Yes for normal and concurrent use; D-09..D-12 open |
| Substitute eligibility and coverage independently verified | Yes at allocation time; not maintained afterwards (D-05) |
| Examination duties consistent | No (D-06, D-07) |
| Cross-module workflows correct | No - 6 of 8 XM tests fail |
| Historical records accurate | Partly (ledger and stored arrangements yes; D-14, U-01) |
| All eight disaster simulations succeed | No - 2/8 |
| Traceability and regression tests | Yes - every defect has a failing automated test |
| Policy uncertainties resolved/accepted | No - P-01..P-06 |

**Final verdict: NOT READY FOR DEPLOYMENT.** Suggested path to "CONDITIONALLY READY / READY FOR CONTROLLED PILOT": fix D-01 (approval/publish gate that re-runs the checker),
D-05 + D-06 (one reconciliation function called from every data/timetable/exam/holiday change that re-validates arrangements and exam duties against leave),
D-08 (merge or cross-check terms for shared faculty, or refuse to proceed with a teacher in two terms), then re-run `pytest audit` and require 158/158 with the
policy items answered; D-02..D-04, D-09..D-13 can follow in a pilot with the workarounds above.


# Appendix A - generated evidence (from results.jsonl)

## 2. Module-wise results

| Module | Tests | Pass | Fail | Blocked |
|---|---|---|---|---|
| LV Leave workflow & authority | 27 | 23 | 4 | 0 |
| AC Leave accounting (reference model) | 10 | 7 | 3 | 0 |
| SB Substitute allocation | 20 | 12 | 8 | 0 |
| TT Timetable generation / edit / approval | 21 | 16 | 5 | 0 |
| EX Examinations (CIE) | 9 | 8 | 1 | 0 |
| XM Cross-module (3+ modules) | 8 | 2 | 6 | 0 |
| AU Roles & permissions | 44 | 44 | 0 | 0 |
| SIM Disaster simulations | 8 | 2 | 6 | 0 |
| VF Verifier self-test | 8 | 8 | 0 | 0 |
| RC Simultaneous operations | 3 | 3 | 0 | 0 |

## 3. Failing tests and their classification

| Test | Class | Ref | Message (first line) |
|---|---|---|---|
| AC02 | Defect | D-11 | E   AssertionError: monthly accrual 10/yr credited 9.96 by 31 Dec (12 x 0.83): 0.03999999999999915 day(s) of entitlement silently lost |
| AC05 | Defect | D-10 | E   AssertionError: refund of cancelled leave stranded in closed year: CY2026 balance 2.0, carry 8.0->8.0 |
| AC06 | Defect | D-09 | E   AssertionError: ML carry-forward lost: 2026 entitlement never carried because the 2026 account was never opened (carried=0) |
| EX07 | Policy | P-03 | E   AssertionError: POLICY: 8 exam duties overlap the duty holder's regular class/lab (regular classes are not suspended by the system) |
| LV14 | Policy | P-02 | E   AssertionError: POLICY/DEFECT: a materially changed application (1 -> 5.0 days) re-entered at stage 1 and skipped HOD re-approval |
| LV18 | Policy | P-01 | E   AssertionError: POLICY: an HOD approved their own leave application (200); no segregation of duties |
| LV20 | Defect | D-12 | E   AssertionError: holiday declared inside approved leave: application still charges 3.0 day(s) (working days now 2.0); balance 11.0 not reconciled and nothing flagged |
| LV25 | Unsupported | U-02 | E   AssertionError: UNSUPPORTED: no way to extend, shorten or re-date an approved leave (only cancel + re-apply) |
| SB01 | Optimization | O-01 | E   AssertionError: OPTIMIZATION: avoidable uncovered classes (trial,k,covered,maximum,total): [(7, 10, 4, 5, 13), (8, 8, 7, 8, 9)] |
| SB03 | Optimization | O-01 | E   AssertionError: OPTIMIZATION: sequential approval covers 1 of a possible 2 (A->['X'], B->[None]) |
| SB12 | Defect | D-05 | E   AssertionError: substitute became unavailable but the arrangement was not revalidated: app 227 2027-03-10 P0: substitute Teacher 8 is NOT eligible: unavailable slot |
| SB13 | Defect | D-05 | E   AssertionError: substitute now has an exam duty at the same hour; arrangement not reconciled: app 228 2027-03-11 P3: substitute Teacher 8 is NOT eligible: exam duty |
| SB14 | Defect | D-05 | E   AssertionError: cancelled examination still has 2 active duty arrangement(s) |
| SB15 | Defect | D-06 | E   AssertionError: exam planner (re)assigned 2 duty(ies) on 2027-03-15 to a teacher on approved leave |
| SB19 | Defect | D-08 | E   AssertionError: Shared teacher SHd6f51 was made substitute for CSE class while teaching a CSD class at the same hour: [('2027-03-30', 0, 'SHd6f51')] |
| SB20 | Defect | D-08 | E   AssertionError: shared teacher teaches in two departments that day (2 classes) but only 1 affected class(es) were accounted for |
| SIM1 | Defect | D-05 | E   AssertionError: SIM1: 12 steps, blocked 0, transitional violations 8, FINAL violations 1; FINAL categories ['app N : class  has NO arrangement row']; blocked [] |
| SIM2 | Defect | D-05 | E   AssertionError: SIM2: 7 steps, blocked 0, transitional violations 0, FINAL violations 2; FINAL categories ['app N : class  has NO arrangement row', 'app N: arrangement row  for a class that no longer exists in the current time |
| SIM3 | Unsupported | U-01/D-14 | E   AssertionError: SIM3: 5 steps, blocked 1, transitional violations 0, FINAL violations 0; FINAL categories []; blocked ["approved semester-1 leave now displays the NEW semester's classes (1 differ): history shown against the wr |
| SIM6 | Defect | D-12 | E   AssertionError: SIM6: 8 steps, blocked 1, transitional violations 0, FINAL violations 1; FINAL categories ['app N: arrangement row  for a class that no longer exists in the current timetable']; blocked ['calendar exception: sa |
| SIM7 | Defect | D-06 | E   AssertionError: SIM7: 5 steps, blocked 0, transitional violations 20, FINAL violations 1; FINAL categories ["test 'IA-SIMN': [hard:exam_on_leave] Teacher N has an exam duty on DATE but is on approved leave"]; blocked [] |
| SIM8 | Defect | D-05/D-07/D-15 | E   AssertionError: SIM8: 14 steps, blocked 0, transitional violations 54, FINAL violations 4; FINAL categories ['[hard:max_per_day] al:aAN: N sessions on day N, limit N', "test 'IAN': [hard:exam_ghost] IIIB SN on DATE: duty assig |
| TT11 | Defect | D-01 | E   AssertionError: a PARTIAL timetable with 2 class(es) missing (['[hard:missing] al:a1: 2 of 4 required session(s) placed', '[hard:missing] al:a3: 2 of 4 required session(s) placed']) was approved as Final (HTTP 200); publish re |
| TT12 | Defect | D-01 | E   AssertionError: timetable with 2 mandatory-constraint error(s) approved as Final; edit response flagged=False |
| TT13 | Defect | D-02 | E   AssertionError: an editor deleted the approved FINAL timetable (HTTP 200); leave arrangements depend on it |
| TT14 | Defect | D-03 | E   AssertionError: 2 timetables are 'final' in the same term (['Second', 'G']); nothing is superseded, readers pick one by creation order |
| TT15 | Defect | D-04 | E   AssertionError: published timetable edited after publication: public snapshot stays on the old version with no 'outdated' marker, while faculty (/api/my) read the live entries |
| XM01 | Defect | D-05 | E   AssertionError: 5 stale arrangement problem(s) after the Final timetable was replaced, e.g. ["app 251: arrangement row ('2027-04-01', 1) for a class that no longer exists in the current timetable", "app 251: arrangement row (' |
| XM03 | Defect | D-12 | E   AssertionError: 5 class arrangement(s) remain confirmed on a declared holiday |
| XM05 | Defect | D-05 | E   AssertionError: arrangement still names a teacher who has left the term: ['app 258 2027-04-07 P4: substitute T10dd100 is not in the term'] |
| XM06 | Defect | D-13 | E   AssertionError: renaming the OLD term made term 86 drive leave arrangements instead of 87 |
| XM07 | Unsupported | U-01 | E   AssertionError: UNSUPPORTED: no effective-from / effective-to dates on terms or timetables; leave arrangements always use the newest term's Final timetable regardless of the leave date |
| XM08 | Unsupported | U-01 | E   AssertionError: leave for 2027-04-08 (a date in the OLD semester) is arranged from the term 89 (newer) timetable |

## 4. Disaster simulations

| Sim | Steps | Executed without blocking | Transitional violations (summed over steps) | FINAL-state violations | Result |
|---|---|---|---|---|---|
| SIM1 | 12 | yes | 8 | 1 | FAIL |
| SIM2 | 7 | yes | 0 | 2 | FAIL |
| SIM3 | 5 | blocked: 1 | 0 | 0 | FAIL |
| SIM4 | 7 | yes | 4 | 0 | PASS |
| SIM5 | 7 | yes | 0 | 0 | PASS |
| SIM6 | 8 | blocked: 1 | 0 | 1 | FAIL |
| SIM7 | 5 | yes | 20 | 1 | FAIL |
| SIM8 | 14 | yes | 54 | 4 | FAIL |

- **SIM1** final-state categories: {'app N : class  has NO arrangement row': 1}; findings: []
- **SIM2** final-state categories: {'app N : class  has NO arrangement row': 1, 'app N: arrangement row  for a class that no longer exists in the current timetable': 1}; findings: []
- **SIM3** final-state categories: {}; findings: ["approved semester-1 leave now displays the NEW semester's classes (1 differ): history shown against the wrong timetable"]
- **SIM6** final-state categories: {'app N: arrangement row  for a class that no longer exists in the current timetable': 1}; findings: ['calendar exception: sanctioned 3.0 day(s) but only 2 are working days now; the charge was not reconciled']
- **SIM7** final-state categories: {"test 'IA-SIMN': [hard:exam_on_leave] Teacher N has an exam duty on DATE but is on approved leave": 1}; findings: []
- **SIM8** final-state categories: {'[hard:max_per_day] al:aAN: N sessions on day N, limit N': 1, "test 'IAN': [hard:exam_ghost] IIIB SN on DATE: duty assigned to 'TN' who is no longer in the faculty list": 1, "test 'IAN': [hard:exam_ghost] IIIC SN on DATE: duty assigned to 'TN' who is no longer in the faculty list": 2}; findings: []

## 5. Requirements traceability matrix

| Institutional rule / invariant | Test IDs | Status | Remaining gap |
|---|---|---|---|
| Faculty never has overlapping duties (classes, labs, exams, substitutions) | TT01, TT02, TT03, TT12, SB01, SB04, SB13, EX01, EX04, VF02 | FAIL | failing: TT12, SB01, SB13 |
| Sections/batches never double-booked | TT01, TT03, VF03, EX05 | PASS | - |
| Rooms/labs: capacity and sharing restrictions | TT01, TT03, VF04, EX08 | PASS | - |
| Every mandatory subject receives its required periods | TT01, TT05, TT09, TT11, VF05 | FAIL | failing: TT11 |
| Working day / hour / Saturday half-day / Period VII rules | TT04, VF05 | PASS | - |
| Lab duration and continuity | TT04, VF05 | PASS | - |
| Every published timetable satisfies mandatory constraints | TT11, TT12, TT15 | FAIL | failing: TT11, TT12, TT15 |
| Manual edits must not silently invalidate a timetable | TT12, TT20, SIM8 | FAIL | failing: TT12, SIM8 |
| Repair preserves unaffected allocations; failed repair does not corrupt | TT18, TT19, SIM7 | FAIL | failing: SIM7 |
| Impossible configurations never presented as success | TT05, TT06, TT07, TT08, TT09, TT10 | PASS | - |
| Historical timetable versions remain accurate | TT15, XM07, XM08, SIM3 | FAIL | failing: TT15, XM07, XM08, SIM3 |
| Shared resources validated across both departments | SB19, SB20, XM06 | FAIL | failing: SB19, SB20, XM06 |
| Valid approval transitions only; authorized approvers only | LV08, LV09, LV10, LV11, LV16, LV17, AU01, AU02, SIM4 | PASS | - |
| Leave balances mathematically consistent | AC01, AC03, AC04, AC07, AC08, AC09, AC10, LV06, LV07 | PASS | - |
| No duplicate deduction on repeated/simultaneous approval | LV11, LV21, LV22, LV23 | PASS | - |
| No duplicate refund on repeated cancellation | LV12, AC01 | PASS | - |
| Rejected/pending leave not treated as sanctioned | LV09, LV13, LV15 | PASS | - |
| Overlapping / adjacent / half-day applications handled consistently | LV04, LV05 | PASS | - |
| Calendar/leave-policy rules respected (holidays, leave years, notice) | LV01, LV02, LV03, LV20, LV26, LV27, XM03 | FAIL | failing: LV20, XM03 |
| Cancellation reverses consequences (balance and arrangements) | LV12, SB11, AC05 | FAIL | failing: AC05 |
| Historical leave records stay accurate | LV19, AU05, SIM3 | FAIL | failing: SIM3 |
| Absent faculty / on-leave faculty never selected as substitute | SB01, SB05, SB08, SB09 | FAIL | failing: SB01 |
| Substitute has no clashing class/lab/exam/other substitution | SB01, SB09, SB13, SB19 | FAIL | failing: SB01, SB13, SB19 |
| Every affected class accounted for; uncovered classes explicit | SB01, SB05, SB06, SB07, SB20, XM01 | FAIL | failing: SB01, SB20, XM01 |
| Repeated allocation creates no duplicates | SB10 | PASS | - |
| Leave cancellation reconciles arrangements | SB11, SB18 | PASS | - |
| Timetable/exam/data change revalidates arrangements | SB12, SB13, SB14, XM01, XM05 | FAIL | failing: SB12, SB13, SB14, XM01, XM05 |
| Same-section / priority rules honoured | SB17 | PASS | - |
| Maximum achievable coverage (optimisation) | SB01, SB02, SB03, SB04, SB06, SB07 | FAIL | failing: SB01, SB03 |
| Substitute workload restriction | SB16 | PASS | - |
| Examinations: no section/hall/person conflicts, capacity | EX01, EX04, EX05, EX06, EX08 | PASS | - |
| Examinations: unavailable/on-leave faculty receive no duty | SB15, EX03 | FAIL | failing: SB15 |
| Examination changes reconcile affected duties; cancelled exams keep none | SB14, EX09, XM03 | FAIL | failing: SB14, XM03 |
| Every required duty assigned or explicitly uncovered | EX02, EX03 | PASS | - |
| Faculty personal schedule equals the timetable | TT21 | PASS | - |
| Role permissions (Super Admin/HOD/Editor/Viewer/Principal/Faculty) | AU01, AU02, AU03, AU04, AU06, AU07 | PASS | - |
| Authority change during active workflows | LV16, LV17, XM04, SIM4 | PASS | - |
| Simultaneous operations leave consistent records | LV21, LV22, LV23, TT16, TT17, SIM6 | FAIL | failing: SIM6 |
| Semester / academic year transition | SIM3, SIM8, XM07, XM08, AC03 | FAIL | failing: SIM3, SIM8, XM07, XM08 |