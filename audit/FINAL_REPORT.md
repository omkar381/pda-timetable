# PDA Timetable Management System - Re-test after fixes (v2.7.0, 22 December 2026)

The original defect list (v2.6.0, NOT READY) is kept in BASELINE_REPORT_v2.6.0.md.

## Result: READY FOR CONTROLLED PILOT, once the test data below is removed from the real database

- Audit suite: **171 of 171 passed**, all 8 disaster simulations pass (v2.6.0: 125 of 158, 2 of 8).
- Project's own suite: **90 of 90 passed** (run file by file; one test corrected and re-run after the main run).
- The three new screens (term Dates, Change dates of an approved leave, Deactivate account) were exercised in a browser.

## Second review (22 December): bugs found in the first round of fixes, all fixed

Each has a test in audit/t_review.py. RV02-RV08 and RV10-RV12 failed before the fix; RV01 and RV13 were added with it (RV13 after SIM1 exposed the fault), RV09 was never broken.

- Leave applied for in December but approved in January was refused (balance already lapsed) - RV08.
- Copying a term for the next semester blanked every teacher's My timetable - RV07.
- A deactivated HOD could still approve leave from an old e-mail link - RV03.
- Withdrawing a Final brought back an older superseded timetable - RV13; its public page still said Final - RV11.
- Editing a published timetable: the second edit was refused as "changed by someone else" - RV02.
- A free teacher could be counted as covering a class without being saved - RV04; two leaves approved at once could race for one substitute (now locked).
- A class the HOD left empty on purpose was refilled automatically - RV05.
- Classes were arranged after the term had ended - RV06; days already past could be rearranged - RV01.
- Saving any leave setting could recharge old leave under a newer rule - RV10.
- Deactivated super admins counted as active - RV12. One damaged old term broke My timetable for everybody (found by TT21).

## Tests whose expectation was changed (decisions, new features, not hidden failures)

- LV18: an HOD may approve their own leave (decision of 21 Dec 2026).
- EX07: examinations suspend the regular classes of the semesters that write them (same decision).
- LV25, XM07, XM08: features that did not exist (change dates of approved leave, term dates) are now tested as working features.
- SB03: now tests the joint allotment. SIM3 sets term dates. SIM8 repairs the timetable when a transfer creates a clash.
- LV25 / ledger checks: include the new "recount" and "revise" ledger rows. VF07: the same-day limit is now an error.
- Own suite: test_api publishes the repaired timetable (the broken one must be refused); test_leave looks at the leave's own year; test_substitute gives every teacher an address; test_features sets its own admin user.

## Correction: test data in the real database

`tests/test_substitute.py`, when run on its own, opened the real `data/` folder (4 runs on 21 Dec 18:50-18:53, 3 runs on 22 Dec 07:30-07:42). It ADDED 7 terms "Leave term ...",
55 accounts (7 super admins with a known test password), 60 leave applications and marked all 10 leave types verified and enabled; it overwrote mail.json with test settings. No earlier
record was found deleted. tests/conftest.py now forces a temporary database. **Do not onboard anybody before this test data is removed.** Backup: data/timetable-before-cleanup-2026-12-22.db

## Known limits
- Medical or earned leave of late December applied for only in January: the days are already carried to the new year; the HOD must adjust the balance first.
- A teacher in two departments' terms sees one of the two timetables under My timetable (substitution checks both).

- All 10 leave types are still UNVERIFIED placeholders, kept as they are by decision. Check the numbers against the office circular.
- The hand-typed demo timetable breaks 17 mandatory rules. It stays Final, but once its approval is withdrawn it cannot be approved again until it is corrected.
- After a data change that makes a clash, a Final timetable stays Final with errors shown until the HOD repairs it.
- Two semesters of the same department need term Dates; without them only the newest term counts.
- Not tested: hundreds of leave applications in one database, a real multi-year database, batch-specific leave, real e-mail delivery, the v2.7.0 installer, the online deployment.

# Appendix - generated evidence

## 2. Module-wise results

| Module | Tests | Pass | Fail | Blocked |
|---|---|---|---|---|
| LV Leave workflow & authority | 27 | 27 | 0 | 0 |
| AC Leave accounting (reference model) | 10 | 10 | 0 | 0 |
| SB Substitute allocation | 20 | 20 | 0 | 0 |
| TT Timetable generation / edit / approval | 21 | 21 | 0 | 0 |
| EX Examinations (CIE) | 9 | 9 | 0 | 0 |
| XM Cross-module (3+ modules) | 8 | 8 | 0 | 0 |
| AU Roles & permissions | 44 | 44 | 0 | 0 |
| SIM Disaster simulations | 8 | 8 | 0 | 0 |
| VF Verifier self-test | 8 | 8 | 0 | 0 |
| RC Simultaneous operations | 3 | 3 | 0 | 0 |
| RV Second review (bugs in the fixes) | 13 | 13 | 0 | 0 |

## 3. Failing tests and their classification

| Test | Class | Ref | Message (first line) |
|---|---|---|---|

## 4. Disaster simulations

| Sim | Steps | Executed without blocking | Transitional violations (summed over steps) | FINAL-state violations | Result |
|---|---|---|---|---|---|
| SIM1 | 12 | yes | 6 | 0 | PASS |
| SIM2 | 7 | yes | 0 | 0 | PASS |
| SIM3 | 5 | yes | 0 | 0 | PASS |
| SIM4 | 7 | yes | 0 | 0 | PASS |
| SIM5 | 7 | yes | 0 | 0 | PASS |
| SIM6 | 8 | yes | 0 | 0 | PASS |
| SIM7 | 5 | yes | 18 | 0 | PASS |
| SIM8 | 15 | yes | 0 | 0 | PASS |


## 5. Requirements traceability matrix

| Institutional rule / invariant | Test IDs | Status | Remaining gap |
|---|---|---|---|
| Faculty never has overlapping duties (classes, labs, exams, substitutions) | TT01, TT02, TT03, TT12, SB01, SB04, SB13, EX01, EX04, VF02 | PASS | - |
| Sections/batches never double-booked | TT01, TT03, VF03, EX05 | PASS | - |
| Rooms/labs: capacity and sharing restrictions | TT01, TT03, VF04, EX08 | PASS | - |
| Every mandatory subject receives its required periods | TT01, TT05, TT09, TT11, VF05 | PASS | - |
| Working day / hour / Saturday half-day / Period VII rules | TT04, VF05 | PASS | - |
| Lab duration and continuity | TT04, VF05 | PASS | - |
| Every published timetable satisfies mandatory constraints | TT11, TT12, TT15 | PASS | - |
| Manual edits must not silently invalidate a timetable | TT12, TT20, SIM8 | PASS | - |
| Repair preserves unaffected allocations; failed repair does not corrupt | TT18, TT19, SIM7 | PASS | - |
| Impossible configurations never presented as success | TT05, TT06, TT07, TT08, TT09, TT10 | PASS | - |
| Historical timetable versions remain accurate | TT15, XM07, XM08, SIM3 | PASS | - |
| Shared resources validated across both departments | SB19, SB20, XM06 | PASS | - |
| Valid approval transitions only; authorized approvers only | LV08, LV09, LV10, LV11, LV16, LV17, AU01, AU02, SIM4 | PASS | - |
| Leave balances mathematically consistent | AC01, AC03, AC04, AC07, AC08, AC09, AC10, LV06, LV07 | PASS | - |
| No duplicate deduction on repeated/simultaneous approval | LV11, LV21, LV22, LV23 | PASS | - |
| No duplicate refund on repeated cancellation | LV12, AC01 | PASS | - |
| Rejected/pending leave not treated as sanctioned | LV09, LV13, LV15 | PASS | - |
| Overlapping / adjacent / half-day applications handled consistently | LV04, LV05 | PASS | - |
| Calendar/leave-policy rules respected (holidays, leave years, notice) | LV01, LV02, LV03, LV20, LV26, LV27, XM03 | PASS | - |
| Cancellation reverses consequences (balance and arrangements) | LV12, SB11, AC05 | PASS | - |
| Historical leave records stay accurate | LV19, AU05, SIM3 | PASS | - |
| Absent faculty / on-leave faculty never selected as substitute | SB01, SB05, SB08, SB09 | PASS | - |
| Substitute has no clashing class/lab/exam/other substitution | SB01, SB09, SB13, SB19 | PASS | - |
| Every affected class accounted for; uncovered classes explicit | SB01, SB05, SB06, SB07, SB20, XM01 | PASS | - |
| Repeated allocation creates no duplicates | SB10 | PASS | - |
| Leave cancellation reconciles arrangements | SB11, SB18 | PASS | - |
| Timetable/exam/data change revalidates arrangements | SB12, SB13, SB14, XM01, XM05 | PASS | - |
| Same-section / priority rules honoured | SB17 | PASS | - |
| Maximum achievable coverage (optimisation) | SB01, SB02, SB03, SB04, SB06, SB07 | PASS | - |
| Substitute workload restriction | SB16 | PASS | - |
| Examinations: no section/hall/person conflicts, capacity | EX01, EX04, EX05, EX06, EX08 | PASS | - |
| Examinations: unavailable/on-leave faculty receive no duty | SB15, EX03 | PASS | - |
| Examination changes reconcile affected duties; cancelled exams keep none | SB14, EX09, XM03 | PASS | - |
| Every required duty assigned or explicitly uncovered | EX02, EX03 | PASS | - |
| Faculty personal schedule equals the timetable | TT21 | PASS | - |
| Role permissions (Super Admin/HOD/Editor/Viewer/Principal/Faculty) | AU01, AU02, AU03, AU04, AU06, AU07 | PASS | - |
| Authority change during active workflows | LV16, LV17, XM04, SIM4 | PASS | - |
| Simultaneous operations leave consistent records | LV21, LV22, LV23, TT16, TT17, SIM6 | PASS | - |
| Semester / academic year transition | SIM3, SIM8, XM07, XM08, AC03 | PASS | - |