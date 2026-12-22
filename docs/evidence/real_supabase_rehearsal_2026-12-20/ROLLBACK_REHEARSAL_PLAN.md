# Rollback rehearsal plan: TEST project only (PREPARED, NOT EXECUTED)

Project: `neuro-mas-deployment-rehearsal` (`rtzpezgkjzsrsouihkhf`), fictional data. Production is not touched.
Starting state (read-only check 2026-12-21): Stage 1 + Stage 2 applied, 19 public tables, 37 policies, probes 22/22.
SQL files: the exact package files `80_rollback_stage2.sql`, `90_rollback_stage1.sql`, `10_stage1_alignment_additive.sql`, `20_stage2_lockdown.sql` (comment lines stripped only; verified identical otherwise).

Each ⛔ step is a separate `execute_sql` call that Supabase will show as a confirmation prompt. Accept it only if it names project `rtzpezgkjzsrsouihkhf` / `neuro-mas-deployment-rehearsal`. Anything mentioning `neuro-mas` or `cnopzywbjkhkcgqyunpu` means stop.
The probe and data checks are read-only or rolled back and normally need no prompt.

| # | Step | Expected result | Stop if |
|---|---|---|---|
| 1 | ⛔ Rollback 2 | no error | any `ROLLBACK 2: STOPPED` |
| 2 | Probes | **12 passed, 10 failed**: P01, P04, P05, P08, P09, P10, P11, P13, P19 fail, and P22 "SIGNED-IN USERS MAY CALL IT" | a different set |
| 3 | ⛔ Rollback 1 | no error; its own check confirms the 30 legacy policies are back | any STOPPED |
| 4 | Probes | **9 passed, 13 failed**: the original holes (P01, P04 to P13, P19), plus P22 "SIGNED-IN USERS MAY CALL IT" (Rollback 1 keeps the function; Rollback 2 re-granted it. Checked in the file: Rollback 1 drops no function or table) | a different set |
| 5 | Data check (`compare.py`) | 16/16 tables, every original row identical | any DIFF |
| 6 | ⛔ Stage 1 again | no error (proves re-apply after rollback) | STOPPED |
| 7 | Probes | 12 passed, 10 failed (as step 2) | different |
| 8 | ⛔ Stage 2 again | no error | STOPPED |
| 9 | Probes | **22/22** | anything else |
| 10 | Data check | identical | DIFF |
| 11 | ⛔ Clean-up: `drop schema rehearsal_tmp cascade;` (the probe helper), then re-check 19 tables and 37 policies | done | — |

Four confirmation prompts (five with the clean-up). About 15 minutes. If any step stops, nothing further runs and the project stays in whatever consistent state the last committed step left; each file is one transaction.
Result goes to `probe_reports.txt` and the ledger.
