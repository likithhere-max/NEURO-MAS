# Supabase production checklist

Status: **nothing here has been done on a live project.** Tick a line only after doing it. Never put a key or password in chat,
a commit, an issue, a screenshot or a report. Steps marked **(approval)** change live settings or data and wait for your yes.

## A. Exposed passwords and test accounts (do before real patient data)
- [ ] **(approval)** The three test accounts named in `docs/SECURITY_ACTIONS.md` are deleted in Authentication > Users (or given new long
      random passwords you do not reuse). Check first that nothing you need is attached to them.
- [ ] The old shared password is not used by anything else of yours.
- [ ] Signing in with the old password fails.
- The repository history still contains that password. **Changing it makes it harmless; it does not remove it.** Rewriting
  history is optional, needs your approval, breaks every clone, and is not done here.

## B. Keys
- [ ] **(approval)** Create a new secret key for production (`sb_secret_...`) and a new Gemini key restricted to the Gemini API. Put them only in Render.
- [ ] Settings > JWT Keys shows an ES256 signing key, then **(approval)** deactivate the legacy `anon` and `service_role` keys and revoke the legacy JWT secret.
- [ ] Delete the old keys after the new ones work. Check Google AI Studio usage for requests you do not recognise.
- [ ] `python scripts/check_live.py` (from `backend/`, with a local `.env`) shows all PASS. It never prints keys.

## C. Authentication settings
- [ ] Authentication > Providers > Email: **Confirm email = ON**. (The server now also refuses sign-ups if Supabase returns a session straight away, but turn it on at the source.)
- [ ] Authentication > URL Configuration: **Site URL** = your Netlify address; **Redirect URLs** = `https://<site>/reset-password` only (add `http://localhost:3000/reset-password` only on a test project).
- [ ] Your own SMTP is set under Authentication (the built-in sender is very limited).
- [ ] Password rules: minimum length at least 12 if available on your plan.
- [ ] Anonymous sign-ins are off. No social providers are enabled (the app has none).
- [ ] Clinician registration needs `CLINICIAN_INVITE_CODE` (set only on Render); in production the server refuses open clinician sign-up.
- [ ] Request a password reset for your own account and complete it (not yet tested against a real project).

## D. Backup (before any change to the live database)
- [ ] **(approval)** Take a backup: Database > Backups, or `pg_dump` from your computer. Free plans have no point-in-time recovery, so a manual dump is the safe copy.
- [ ] Store the dump **off this computer as well** (the existing backups in `neuro-mas-backups/` are on the same machine).
- [ ] Verify it: restore into a new empty test project and count rows in `patients`, `workflows`, `alerts`.

## E. Migrations: test first, then live
1. **(approval)** Create a separate **test** Supabase project (free). Apply, in this order, only the files it does not have yet
   (compare with `python scripts/check_schema.py --live live_schema.json`, which is read-only; see its header):
   `schema_reconstructed.sql` (empty projects only), `migration_symptom_assessments_chat_messages`, `migration_phase2_privacy`,
   `migration_phase2_persistence`, `migration_phase2_notifications`, `migration_phase7_history`, `migration_phase8_caregivers`,
   `migration_phase9_access_hardening`, `migration_phase10_performance`, then **`migration_phase12_server_controlled_results`**.
2. Deploy the new backend against the **test** project, run `scripts/verify_deployment.py` and `scripts/smoke_deployed.py` with fictional accounts.
3. Direct-write proof on the test project: with a fictional patient's token, `POST /rest/v1/workflows` (or any table in section F)
   must return 401 or 403. (Local equivalent already passes: `tests/local_db/test_server_controlled.py`, 28 insert cases.)
4. Only then, **(approval)**, apply the same files to the live project, **after** the new backend is running there.
5. Run `check_schema.py` again. It must say nothing is missing.
6. Never re-run phase 9 alone afterwards. If you must, run phase 12 straight after it (safe to repeat).
7. The migrations delete no data. Rollback files: `rollback_phase9_access_hardening.sql`, `rollback_phase10_performance.sql`,
   `rollback_phase12_server_controlled_results.sql` (rolling back 12 re-opens patient writes, so use it only if the backend cannot write with its own key).

## F. What row-level security must enforce (and how it was checked locally)
| Table(s) | Rule | Checked by |
|---|---|---|
| `patients`, `conditions`, `allergies`, `medications`, readings, history | A patient sees only their own record; a clinician only their own patients; a caregiver only what the link allows. | `tests/local_db/test_access.py`, `rls_checks*.sql` |
| `workflows`, `agent_event_log`, `audit_events`, `symptom_assessments`, `chat_messages` | Read by people with access; **no insert, update or delete by any signed-in user.** | `test_server_controlled.py`, `rls_checks_server_controlled.sql` |
| `actions`, `alerts` | Read by people with access; only the treating clinician may change status (approve/acknowledge); nobody inserts or deletes. | same |
| `persist_workflow_atomic()` | Callable only by the server role. | `rls_checks_server_controlled.sql` |
| `notifications` | Written by the server; each user reads their own. | pre-existing |
| Storage | No buckets are used. If one is ever added, keep it private. | n/a |

## G. After go-live (monitor)
- [ ] Authentication > Logs: no sign-ins from accounts you do not recognise.
- [ ] Database > Advisors (security): no "RLS disabled" table in `public`.
- [ ] Spending/usage page: nothing unexpected; Gemini usage page: no unknown traffic.

## H. Known limits
No live access-rule test has been run; no penetration test; clinician and pharmacist review has not happened (use fictional
patients only); a stolen sign-in token stays valid until it expires even after a password change.
