> **Superseded on 2026-12-20 (later the same day)** by `LIVE_MIGRATION_EXECUTION_PLAN.md` and the staged package in `backend/scripts/live_package/`. Differences: the alignment no longer creates `workflows_update`, `agent_event_log_delete` or `actions_delete`; each stage is one transaction with checks; the stage-2 rollback returns to the stage-1 state. Kept for history.

# Live database plan: `neuro-mas` (Supabase) -- read 2026-12-20, nothing applied

**Status: PLAN ONLY. No SQL has been run against the live project except read-only SELECT queries. Every change below needs your explicit approval.**

## 1. What the live project is (read-only inspection)
| Item | Finding |
|---|---|
| Project | `neuro-mas`, region ap-south-1, Postgres 17, ACTIVE_HEALTHY, created 2026-08-23. A second project (`likithhere-max's Project`) is INACTIVE and untouched. |
| Which one the backend uses | The URL host shape in `backend/.env` matches `neuro-mas` (inferred from a masked host). Confirm in the Render dashboard. |
| Production or development? | The project is not marked. It holds **33 patients, 41 workflows, 57 actions, 56 alerts, 8 profiles and 9 sign-in users**. Treat it as holding real data. (`list_tables` reported 0 rows; that figure was stale; direct `count(*)` is authoritative.) |
| Migration history | Supabase's migration history is **empty**. The SQL files were run by hand (SQL editor) or not at all, so state is read from the schema itself. |
| Row-level security | On for all 16 public tables. |
| Applied from the repo | `migration_symptom_assessments_chat_messages` (14/14). Partly: `schema_reconstructed` (57/90), `phase10` (8/12). **Not applied:** phase 2 privacy, persistence, notifications; phase 7; phase 8; phase 9; **phase 12**. |
| Email confirmation | Not readable with the connector. Check Authentication > Providers > Email > "Confirm email". `scripts/check_live.py` reads it with your keys. The backend also refuses to sign in unconfirmed accounts in code. NOT TESTED. |
| Backup | Not verifiable with the connector. NOT TESTED. Free plans have no point-in-time recovery. Take a manual dump first. |
| Advisor warnings | `match_knowledge_chunks` mutable search_path; `vector` extension in `public`; **leaked-password protection is OFF**. |

## 2. Why Phase 12 cannot simply be applied
1. **It would fail.** Phase 12 calls `public.is_treating_clinician()`. The live database has no such function (nor `can_access`, `owns_patient`, `persist_workflow_atomic`, `stamp_*`). The transaction would roll back and change nothing, but it would not help either.
2. **The live database is the original hand-made schema**, not `schema_reconstructed.sql`. Its policies have other names (`patient or clinician can insert own workflows` ...). Phases 7, 8, 9 and 10 assume the reconstructed baseline.
3. **Two live rules are weaker than the repository's baseline.** Proven on a schema-only copy of the live database (`prove_holes.py`, section 8):
   * Any signed-in user can change their own `profiles.role` to `clinician` (policy "Users can update own profile") and can insert a profile with that role.
   * Any signed-in user can set `patients.clinician_id` to themself on their own record, becoming their own treating clinician (no guard trigger; that is phase 9).
4. **The patient direct-write problem you named is real on the live project.** A signed-in patient can INSERT a result row (`workflows`), a risk alert (`alerts`), audit entries and agent-log rows for their own patient through the database API. They **cannot** rewrite an existing completed `workflows` row (there is no UPDATE policy on it), but they can change `actions` and `alerts` rows they can see (the live UPDATE policies allow it).
5. **`audit_events.workflow_id` is NOT NULL on live.** The app writes many audit events that belong to no assessment (consent, caregiver, export, erasure). Those inserts fail on live today, so the audit trail silently loses them.

## 3. The SQL, in order (all files are in `backend/scripts/`)
All are wrapped in `begin; ... commit;`, delete no table, column or row, and can be repeated.

| Step | File | What it does |
|---|---|---|
| 0 | -- | **Backup** (section 5). Run `preflight_live_readonly.sql` (SELECT only) and keep the output. |
| 1 | `migration_live_baseline_alignment.sql` (new) | Creates `can_access`, `is_treating_clinician`. Replaces 30 legacy policies by exact name with the baseline equivalents (same people may read and write), **removes** the profile-role update and clinician-insert holes, adds `medications.created_at`, `observations.created_at`, and relaxes `audit_events.workflow_id` to NULLable. |
| 2 | `migration_phase2_privacy.sql` | Adds three consent columns to `patients` (default false). |
| 3 | `migration_phase2_persistence.sql` | Adds `workflows.idempotency_key` + unique index, and the `persist_workflow_atomic()` function. |
| 4 | `migration_phase2_notifications.sql` | New table `notifications` (RLS on, no policy: server only). |
| 5 | `migration_phase7_history.sql` | Medication start/stop dates; update/delete rights the app needs. |
| 6 | `migration_phase8_caregivers.sql` | New tables `caregiver_links`, `emergency_contacts`, their rules and audit triggers. |
| 7 | `migration_phase10_performance.sql` | Indexes and a faster form of the same read rule. |
| -- | **deploy the new backend on Render now (section 6)** | The old backend writes with the user's login and would be refused by step 8. |
| 8 | `migration_phase9_access_hardening.sql` | Guard trigger on `patients.clinician_id/user_id`, actor stamping, delete rules. **Run steps 8 and 9 back to back.** |
| 9 | `migration_phase12_server_controlled_results.sql` | Removes every INSERT/UPDATE/DELETE policy on 7 tables, revokes the matching rights from `anon`/`authenticated`, recreates the clinician-only approve/acknowledge updates, locks `persist_workflow_atomic` to the server role. |

Rehearsal result (copy of the live schema, section 8): every step applies cleanly; `check_schema.py` afterwards reports every migration "applied"; what remains different is cosmetic (live columns that are stricter `NOT NULL`, equivalent constraints on other referenced tables, a few extra or differently named indexes).

### Risks of each statement class
* **Dropping legacy policies (step 1):** between the DROP and the CREATE inside one transaction nobody sees a gap. Policy names are listed exactly; nothing is dropped by pattern in step 1. If the live project has an extra policy I did not see, it stays. Re-run `preflight_live_readonly.sql` first; it lists them.
* **Phase 12 drops by pattern** every INSERT/UPDATE/DELETE/ALL policy on the 7 tables whatever its name. That is its purpose (a patient policy under any name would defeat it). It also revokes table rights from `anon`/`authenticated`: a **backend older than this branch will stop being able to save results** as soon as it runs. This is why the backend is deployed first.
* **Phase 9 + the old backend:** phase 9 tightens inserts on `actions`/`alerts`. Do not run it until the new backend is live.
* **`audit_events.workflow_id` relaxed:** cannot fail on existing data. Rolling it back (re-adding NOT NULL) fails once any audit row without a workflow exists. Leave it relaxed.
* **Index creation (phase 10)** briefly blocks writes to a table; the tables are small (tens of rows).
* **Not changed on purpose:** the `knowledge_chunks` read policy, the `vector` extension schema, `match_knowledge_chunks` search_path (advisor warnings; separate low-risk fix), and leaked-password protection (a dashboard switch, see `SUPABASE_PRODUCTION_CHECKLIST.md`).

## 4. Rollback SQL
* Step 1: `rollback_live_baseline_alignment.sql` re-creates the 30 legacy policies verbatim from the live definitions read on 2026-12-20. It reopens the weaker rules (so prefer fixing forward).
* Phase 9: `rollback_phase9_access_hardening.sql`. Phase 10: `rollback_phase10_performance.sql`. Phase 12: `rollback_phase12_server_controlled_results.sql` (reopens patient writes; use only if the backend cannot write with its own key).
* Steps 2-4, 6, 7 add objects only. Leaving them in place is harmless; no rollback is supplied (dropping `caregiver_links` etc. would delete data).
* If a step fails, its own transaction rolls back and nothing of that step is kept.

## 5. Backup (not verified; needs you)
* Supabase dashboard > Database > Backups, or from your computer: `pg_dump "<connection string>" --schema=public --data-only -f neuromas_before_2026-12-20.sql` plus a schema dump. Store a copy **off this computer**.
* Verify by restoring into a new empty (free) test project and comparing counts: patients 33, workflows 41, actions 57, alerts 56.
* No backup exists that I can see. **Do not run step 1 or later without one.**

## 6. Order of the whole deployment
1. Approve and take the backup. 2. Steps 1-7 (database, additive plus the alignment). 3. Set the Render variables (`RENDER_DEPLOYMENT.md`), point the service at `deploy/prep-2026-12-20` (push needs your approval), deploy. 4. Check `/health`, `/ready`, `/version`; run `verify_deployment.py`. 5. Steps 8 + 9 back to back. 6. `preflight_live_readonly.sql` again (expect: 2 write policies, only UPDATE on `actions`/`alerts` for signed-in users, `persist_workflow_atomic` not executable by them). 7. Netlify upload (`NETLIFY_DEPLOYMENT.md`), then `live_validation.py`.

## 7. Validation with fictional accounts only
`backend/scripts/live_validation.py` (45 checks; it prints PASS / FAIL / NOT TESTED and never prints passwords). Create three fictional accounts in the app (two patients, one clinician made with the invite code), then follow the header of the script. Two checks stay NOT TESTED until you assign a patient to the validation clinician by hand and approve an action in the app. Sign-up with email confirmation needs `--signup-check`. Real Gemini answers need the live key; the script fails the "used Gemini" check if the fallback warning appears.

## 8. Evidence
* `tools/live_clone.py` (kept outside the repository) rebuilds the live schema, policies and defaults from the read-only introspection, without data. Defaults and a few NOT NULL defaults for test seeding were added to the copy.
* Probes on the copy, as a fictional patient through the database API:

| Attempt | Live today | After steps 1-9 |
|---|---|---|
| create a result row | allowed (201) | refused (403) |
| add a risk alert / audit / agent log row | allowed | refused |
| change own profile role to clinician | **role changed to clinician** | unchanged (patient) |
| make self the treating clinician | **set** | refused |
| read own data | works | works |

* `pytest tests/local_db` on that copy with the alignment and the chain applied: 81 passed, 1 not applicable (a test that forges a half-filled `actions` row; the live schema's NOT NULL columns reject it before the rules do).
