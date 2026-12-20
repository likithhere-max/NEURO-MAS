# Rollback, backup and recovery plan

Status: written, **not rehearsed on a live system.** Local rehearsal of the database rollbacks is covered by tests.

## Principles
* Deploys are manual (`autoDeploy: false`), so there is always a known last good deploy.
* Migrations in this project add things or tighten rules; none deletes data. Roll back **code first**, data only if it was damaged.
* Take a backup before every live database change (`SUPABASE_PRODUCTION_CHECKLIST.md` section D). Never overwrite an existing backup.

## 1. Frontend (Netlify)
Netlify > Deploys > the last good deploy > **Publish deploy**. Takes seconds. Nothing in the database changes.

## 2. Backend (Render)
Render > service > Deploys > the last good deploy > **Rollback**. Then check `/health`, `/version` (shows the commit) and run `verify_deployment.py`.

## 3. Database
| Situation | Action |
|---|---|
| Phase 12 applied, but the **old** backend is running (sign-in works, saving results fails) | Redeploy the new backend. Do not roll back the database unless that is impossible. |
| Phase 12 must be undone (the new backend cannot write with its own key) | Run `rollback_phase12_server_controlled_results.sql` **and** roll the backend back to the previous deploy (the new backend refuses to start in production with `SERVER_CONTROLLED_RESULTS=false`). **This re-opens the patient write hole.** Use it only briefly, with fictional data only, and tell me. |
| Performance migration problem | `rollback_phase10_performance.sql` (drops indexes only). |
| Access-hardening problem | `rollback_phase9_access_hardening.sql` (weaker rules; not recommended). |
| Data damage | Restore from the verified backup into a **new** project first, compare, then decide. Do not restore over the live project without your approval. |

Always apply a rollback to the **test** project first when time allows.

## 4. Keys and accounts
* If a key leaked: create a new one, put it in Render, verify, delete the old one (`SECURITY_ACTIONS.md`).
* If an account is misused: Authentication > Users > ban or delete (your decision).

## 5. Backups
| What | Where | Note |
|---|---|---|
| Database | Supabase backups and a manual dump you take before changes | Keep a copy **off** this computer. Test a restore into a fresh project once. |
| Code | Git, plus the bundles in `neuro-mas-backups/` | The bundles are on the same machine; copy one off-device. |
| Environment values | Your password manager | Never in Git. |

## 6. Recovery checklist after an incident
1. Stop the damage (roll back the deploy or disable the key).
2. Record what happened (time, what was affected) without patient text.
3. Restore or repair; verify with `verify_deployment.py` and `smoke_deployed.py` using fictional accounts.
4. Tell the people affected if real data was involved (your legal duty depends on where patients are; not decided here).
