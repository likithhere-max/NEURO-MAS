# SQL security validation: before and after the live migration

**Status: PREPARED.** The probes ran only on the local schema-only copy of the live project, with fictional data. They have **not** run on the live project; running them there needs your approval.

## Three layers of checking
| Layer | File | Changes anything? | When |
|---|---|---|---|
| Database rules, as each role | `backend/scripts/live_package/40_security_probes_rollback_only.sql` | **No.** It ends by raising its report as an error, so every row it made is rolled back; each attempt is also undone right after it is measured. | before stage 1, after stage 2, and on the test project |
| Rules and rights, summarised | `00_preflight_readonly.sql` / `30_postcheck_readonly.sql` | No (one SELECT) | before and after each stage |
| The real system through its API | `backend/scripts/live_validation.py` | creates fictional patients named `VALIDATION-…` | after go-live |

## How the probe script works
- **Accounts.** You create three fictional accounts in the app: patients A and B, and clinician C (made with the invite code). You paste their user ids into its first lines. It checks their roles and does not touch `auth.users`.
- **Fictional data.** As the database owner, it creates two fictional patient records (A, assigned to C; B, unassigned), a completed result for each, a pending action for each, and an open alert on A.
- **Roles.** It then switches to the same database roles the API uses: `authenticated` with A's or C's id, `anon`, and `service_role` (the backend's key). Under each role it attempts the operations below.
- **Report.** It finishes with `PROBE REPORT … N passed, M failed`, one line per probe. In the SQL editor the report appears in the error panel; that is expected.

## Probes, with results on the live-shaped copy
| # | Check | Live today | After stage 1 | After stage 2 |
|---|---|---|---|---|
| P01 | patient cannot insert an assessment result (`workflows`) | **FAIL** (allowed) | **FAIL** | PASS (refused) |
| P02 | patient cannot modify a protected workflow | PASS (no rule lets it) | PASS | PASS (refused) |
| P03 | patient cannot delete a workflow | PASS | PASS | PASS (refused) |
| P04 | patient cannot insert a risk log (`agent_event_log`) | **FAIL** | **FAIL** | PASS |
| P05 | patient cannot insert an alert | **FAIL** | **FAIL** | PASS |
| P06 | patient cannot modify an alert | **FAIL** (changed) | PASS | PASS |
| P07 | patient cannot modify or approve an action | **FAIL** (changed) | PASS | PASS |
| P08 | patient cannot insert an action | **FAIL** | **FAIL** | PASS |
| P09 | patient cannot insert an audit entry | **FAIL** | **FAIL** | PASS |
| P10 | patient cannot insert a symptom assessment directly | **FAIL** | **FAIL** | PASS |
| P11 | patient cannot insert an assistant reply (`chat_messages`) | **FAIL** | **FAIL** | PASS |
| P12 | patient cannot change their own role | **FAIL** (became clinician) | PASS | PASS |
| P13 | patient cannot assign themself as their clinician | **FAIL** (changed) | **FAIL** | PASS (refused) |
| P14 | patient reads only their own record and result | PASS | PASS | PASS |
| P15 | clinician sees only assigned patients | PASS | PASS | PASS |
| P16 | clinician cannot approve an unassigned patient's action | PASS | PASS | PASS |
| P17 | treating clinician can approve their patient's action | PASS | PASS | PASS |
| P18 | treating clinician can acknowledge their patient's alert | PASS | PASS | PASS |
| P19 | clinician cannot insert a result directly either | **FAIL** | **FAIL** | PASS |
| P20 | anonymous caller sees no patient | PASS | PASS | PASS |
| P21 | server-side writes still work (service role) | PASS | PASS | PASS |
| P22 | `persist_workflow_atomic` callable by the server only | **FAIL** (absent) | **FAIL** (users may call it) | PASS |
| | **Total** | 9 pass, 13 fail | 12 pass, 10 fail | **22 pass, 0 fail** |

After every run, the row counts of `patients` and `workflows` and every profile role were unchanged, which shows the probes keep nothing.

## What the post-check must show after stage 2
- `stage`: `stage 2 applied`
- `write_policies_on_protected_tables`: only `actions:actions_update_clinician UPDATE` and `alerts:alerts_update_clinician UPDATE`
- `signed_in_write_rights`: only `actions UPDATE` and `alerts UPDATE` (the policies limit these to the treating clinician)
- `profile_update_rules`: `[]`
- `row_counts` and `auth_users`: identical to the pre-flight
- `unknown_policies`: `[]`

## Through the API (after go-live)
`live_validation.py` covers the same ground from outside, as a browser would:
- CORS for `https://nuromass.netlify.app` (and refusal of other origins), anonymous refusals and sign-in;
- creating a record and isolation between two patients;
- an assessment with every agent logged;
- the six direct-write forgeries through the database API, a role change and self-assignment as clinician;
- chat (including whether Gemini answered or the fallback did), monitoring, a report upload and the approval path.

Against the local stand-in it passed 43 checks; 2 failed as expected locally (no Supabase health route, no Gemini) and 3 were not tested. **Against the real system it is NOT TESTED.**

## Limits
- The copy holds the live **schema and rules**, not the live data, and runs on PostgreSQL 16 without Supabase's own extensions and hooks. Step T of the execution plan repeats all of this on a restored real Supabase project.
- A probe can only show what it tries. It covers the tables named above, not Storage (unused) or `knowledge_chunks` (readable by any signed-in user, unchanged on purpose).
