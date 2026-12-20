# Backup and restore verification report: real Supabase test project

**Date:** 20 Dec 2026.
**Test project:** `neuro-mas-deployment-rehearsal` (`rtzpezgkjzsrsouihkhf`), ap-south-1, PostgreSQL 17.12, free plan.

**Production:** not connected to and not modified. No production SQL ran (not even a read), nothing was pushed, deployed or rotated.

**Data:** fictional only. The accounts are `rehearsal-*@example.com`. Every clinical row is labelled `REHEARSAL`, using the symptoms headache, fever, cough, fatigue, dizziness, tremor and difficulty walking.

Statuses: **PASS** = tested here with evidence. **FAIL** = tested and broken. **NOT TESTED** = not exercised. **BLOCKED** = could not be exercised here, for the reason given.

## 1. Answers

| # | Question | Status | Evidence |
|---|---|---|---|
| 1 | Can all `auth.users` records be backed up and restored? | **PASS** | 4 of 4 rows exported, then restored identical (row fingerprint `584ec4f4da` before and after). `postgres` can read and insert this table and bypasses row-level security. |
| 2 | Can `auth.identities` be backed up and restored? | **PASS** | 4 of 4, identical (`abb9e8ca76`). The generated `email` column is recomputed correctly. |
| 3 | Are password hashes preserved and restorable? | **PASS** at the data level; **NOT TESTED** for a real sign-in | All 4 bcrypt hashes are byte-identical after restore. Each accepts its correct fictional password and rejects a wrong one (checked with bcrypt). A sign-in through Supabase Auth was **not** tested: no tool here can reach `*.supabase.co`. |
| 4 | Do account metadata and settings survive? | **PASS** for per-user data; **NOT IN BACKUP** for project settings | `raw_user_meta_data`, `raw_app_meta_data`, confirmation state (including the unconfirmed account), sign-in times and the generated `confirmed_at` are identical. The project's Auth settings (Site URL, redirect URLs, "Confirm email", SMTP, email templates, providers, rate limits, signing keys) are **not stored in any database table**; checked in the `auth` schema. |
| 5 | Do public tables and RLS policies restore correctly? | **PASS** (with one gap) | 16/16 tables and 18/18 non-empty data sets are identical. Also identical: 35 policies, 40 constraints, 34 indexes, 114 columns, 336 grants and RLS on all 16 tables. **Gap:** production's one function `match_knowledge_chunks` was not part of this schema (its body was never read), so **function restore is NOT TESTED**. |
| 6 | Are Storage metadata and files backed up separately? | Metadata **PASS**; files **cannot be in any database backup** | The bucket and object rows were restored identical. No `storage` table has a binary column, so the database never holds the files themselves. Restoring the database brings back records that point to files that don't exist. Files must be downloaded separately. |
| 7 | Do Supabase-managed functions, extensions and roles need special handling? | **PASS** (findings below) | `vector` must exist before the data loads. Production has it in `public`, so a schema dump creates it, but it must be available in the new project (0.8.2 is). The app's SQL creates **no custom roles**. Managed schemas (`auth`, `storage` structure) are left out by design and come with every new project. Storage rows can't be deleted through SQL without one session setting (`storage.allow_delete_query`). |
| 8 | Is restoring into a new project supported by the proposed procedure? | **PASS** for every permission it depends on; **BLOCKED** as an end-to-end CLI run | On real Supabase, the restore role may set `session_replication_role = replica` and insert into `auth.users`, `auth.identities`, `storage.buckets` and `storage.objects`; the dump role can read everything. Running the actual `supabase db dump` / `psql` commands was **BLOCKED**: neither this environment nor your PC's shell can reach a Supabase database host. A second empty project was also **BLOCKED** by the free plan's limit of two active projects. |

## 2. The runbook "inconsistency", resolved
Both statements are true. They describe two different files, so there is no contradiction.

The evidence is the Supabase CLI source (`supabase/cli`, develop branch, commit `7337ebe`, 20 Dec 2026, `apps/cli/src/command-internal/supabase-managed.ts` and `pg-dump.scripts.ts`):

| File | What it contains |
|---|---|
| `roles.sql` (`--role-only`) | Custom roles. NeuroCare has none. |
| `schema.sql` (default) | Your tables, policies, functions, indexes, grants and extensions. Leaves out the managed schemas `auth`, `storage`, `realtime`, `vault`, `extensions`, `graphql`, `supabase_migrations` and others. The platform creates those in every new project. |
| `data.sql` (`--data-only`) | **Rows of every schema except a fixed list.** It deliberately **keeps** `auth`, `storage`, `cron`, `net`, `pgmq`, `pgroonga`, `dbdev` and `supabase_functions`, so users, identities, sessions, refresh tokens, MFA factors, buckets and object records are included. It skips only `auth.schema_migrations`, `storage.migrations`, `supabase_functions.migrations`, `storage.buckets_vectors` and `storage.vector_indexes`. It starts with `SET session_replication_role = replica;`. |

This matches the test project exactly: the four storage and auth tables the dump skips are the only ones `postgres` cannot insert into.

## 3. What was done
1. **Created the test project** (no cost). Checked the role the SQL runs as: `postgres`, not a superuser, the same role a backup connection uses.
2. **Built the original:**
   - production's table shapes, 35 policies, constraints, indexes, column defaults and grants (from the read-only inspection of 20 Dec);
   - the `vector` extension in `public`;
   - 4 fictional accounts. The bcrypt hashes were made locally, so the passwords never left this machine;
   - fictional clinical rows;
   - 1 bucket and 1 object record.
3. **Recorded the original:** a row count and content fingerprint (md5 of every row) for all 49 tables in the dump's scope, plus the full schema catalogue.
4. **Backup:** exported every non-empty table (20 tables, 64 rows) out of Supabase to a local file. SHA-256 `fe30ffa0…a604e0`. A read-only untouched copy was kept.
5. **Emptied the project to new-project state.** Each step was guarded to abort unless only the fictional rows were present:
   - deleted 1 object and 1 bucket;
   - dropped the 16 tables by name (no `CASCADE`, no `DROP SCHEMA`);
   - dropped `vector`;
   - deleted the 4 accounts by id.
6. **Restored the schema,** then **the data** in one transaction, starting with the CLI's `SET session_replication_role = replica`. Original ids, timestamps and hashes were kept; the three generated columns were recomputed.
7. **Compared** everything again (section 5).

## 4. Original counts (fictional)
| Table | Rows | | Table | Rows |
|---|---|---|---|---|
| auth.users | 4 | | public.metric_readings | 10 |
| auth.identities | 4 | | public.agent_event_log | 9 |
| storage.buckets | 1 | | public.symptom_assessments | 7 |
| storage.objects | 1 | | public.chat_messages | 4 |
| public.profiles | 4 | | public.audit_events | 3 |
| public.patients | 2 | | public.actions, alerts, medications, observations, knowledge_chunks | 2 each |
| public.workflows | 2 | | public.conditions, allergies, longitudinal_metrics | 1 each |

The other 29 tables in scope were empty: the remaining auth tables (sessions, MFA, SSO, OAuth and others) and the other storage tables.

## 5. Restored versus original
- **Data:** all 20 non-empty tables **SAME**, with identical row count and identical content fingerprint. The 29 empty tables are still empty, and no table is missing.
- **Schema:** policies 35/35, constraints 40/40, indexes 34/34, columns 114/114, grants 336/336, RLS flags 16/16, extensions 6/6: all **SAME**.
- **Discrepancies: none.**

## 6. Failed or blocked operations (all in the test project)
| What | Result | Effect |
|---|---|---|
| First restore attempt | **FAIL**: "expected 768 dimensions, not 789" | My mistake copying the 768-number embedding into the request. The whole transaction rolled back (verified: 0 rows anywhere). The retry rebuilt that embedding with the same deterministic expression, whose fingerprint (`b72241e6…`) matches the backed-up value exactly. |
| Deleting a storage object with plain SQL | Blocked by Supabase (`storage.protect_delete`) | Needs `set local storage.allow_delete_query = 'true'`. This is a safety feature, not a restore problem. |
| A second, empty project to restore into | **BLOCKED**: free plan limit of 2 active projects | Restored into the same project after emptying it. Equivalent for data and permissions; a truly fresh project was not used. |
| `pg_dump` / `supabase db dump` / `psql` | **BLOCKED**: no network path to the database from this environment or your PC's shell | The backup and restore went through Supabase's own SQL interface, as the same `postgres` role. The CLI's file formats were not produced here. |
| Sign-in through Supabase Auth | **NOT TESTED** | No tool here can reach `*.supabase.co`. |
| Downloading a restored file through the Storage API | **NOT TESTED** | Same reason. It would fail anyway: the file bytes were never in the database. |

## 7. Exact recovery limitations
1. **Storage files are never in a database backup.** Download them separately; production currently uses no buckets. A restored object record without its file is a broken link.
2. **Auth project settings are not in the database:** Site URL, redirect URLs, "Confirm email", SMTP, templates, providers, rate limits and the JWT signing keys. Record them by hand. A new project gets new API keys, so Render's `SUPABASE_*` values and the frontend build must change if production is ever rebuilt.
3. **Sessions and refresh tokens are in `data.sql`.** Old access tokens stop working in a new project (different signing keys). Restored refresh tokens are plain database values, so they may still be exchangeable there; **not tested**. After a restore into a new project, consider deleting `auth.sessions` and `auth.refresh_tokens` so everyone signs in again.
4. **Functions:** `match_knowledge_chunks` exists in production and is in `schema.sql` by design, but its restore was **not tested** here.
5. **`vector` must be available** in the target project before the data loads (it is: 0.8.2).
6. **Free plan:** there are no automatic backups, and only two active projects. A restore test while production is running uses the only free slot. This test project now occupies it.
7. **The real CLI run is still unverified.** Run it yourself against **this test project, not production**, from a computer that can reach Supabase:
   ```powershell
   $env:TEST_DB_URL = "<session pooler URL of neuro-mas-deployment-rehearsal>"   # typed by you, never shared
   supabase db dump --db-url "$env:TEST_DB_URL" -f roles.sql --role-only
   supabase db dump --db-url "$env:TEST_DB_URL" -f schema.sql
   supabase db dump --db-url "$env:TEST_DB_URL" -f data.sql --use-copy --data-only -x "storage.buckets_vectors" -x "storage.vector_indexes"
   Select-String -Path data.sql -Pattern 'COPY "auth"."users"', 'COPY "storage"."objects"', 'COPY "public"."patients"'
   ```
   The last line must find all three. That proves on your machine that the data file holds accounts, file records and app data.

## 8. Changes recommended for `PRODUCTION_BACKUP_RUNBOOK.md` (not yet made)
- Explain which file holds what (the table in section 2), so the two statements no longer look contradictory.
- Add limitation 3 (sessions and refresh tokens) and the step to clear them after a restore into a new project.
- Add the `storage.allow_delete_query` note for any storage cleanup.
- Note that a restore test needs a free project slot.

## 9. Evidence (kept, not in Git)
| File | SHA-256 (first 16) |
|---|---|
| `backup_export.UNTOUCHED.json` (fictional rows and hashes) | `fe30ffa0ca0b1473` |
| `original_snapshot.UNTOUCHED.json` | `78008362e866be11` |
| `prod_shape_schema.sql` (schema used) | `006ca24fff6c0c4d` |
| `restored_snapshot.json`, `comparison.txt`, `hash_check.txt`, `restore_data.sql` | in the evidence archive |

The fictional passwords stay in a local-only file and are not in the archive or this report.

**The test project still holds the restored fictional data and the production-shaped legacy schema.** It is ready for the migration rehearsal, or you can delete it in the dashboard to free the slot.
