# Real Supabase backup: gap-closure report (Phase 2A)

Date: 2026-12-20. Scope: the test project `neuro-mas-deployment-rehearsal` (`rtzpezgkjzsrsouihkhf`) only.
Production was not contacted. Nothing was pushed, deployed or rotated. The test project was not deleted.

## Honest summary

**Of the 6 gaps, none was fully closed by the assistant alone.** Two network-dependent areas (the real CLI backup, and the Auth and Storage API tests) were **BLOCKED** from every environment the assistant has. I wrote scripts for you to run on your own PC against the test project, and those results are still to come. The function check produced a definite finding: `match_knowledge_chunks` is **missing from the test database and its original definition does not exist anywhere in the repository**.

| # | Gap | Result |
|---|---|---|
| 1 | Actual Supabase CLI backup (roles, schema, data) | **BLOCKED** (script ready) |
| 1a | Tool check on your Windows PC | **NOT TESTED** |
| 2a | `match_knowledge_chunks`: original definition | **BLOCKED** (needs a read of production, which is forbidden here) |
| 2b | Function exists in the restored test database | **FAIL** (absent; by design of the earlier test schema, not a restore bug) |
| 2c | Function grants and execution | **NOT TESTED** (nothing to test) |
| 2d | Dependencies and extensions | **PASS** (what the function's table needs) |
| 3 | Auth: correct and wrong logins, confirmation, session, refresh, sign-out | **BLOCKED** (script ready) |
| 4a | Storage: upload, download | **BLOCKED** (script ready) |
| 4b | Storage: object metadata in the database | **PASS** |
| 4c | Storage: bytes are not in a database backup | **PASS** (at schema level) |
| 5 | Runbook updated | **PASS** (edited; not yet exercised on production) |

## Evidence

### Gap 1: CLI backup. BLOCKED
- The PC shell this session reaches is a Linux VM (`uname`: Linux x86_64), not Windows. It cannot see your Windows tools. `which supabase psql pg_dump` returned nothing; PowerShell is not available there. So **whether the Supabase CLI and PostgreSQL client are installed on your PC is unknown**.
- Exact errors from that VM: `aws-0-ap-south-1.pooler.supabase.com: Temporary failure in name resolution`; `curl` to the test project's HTTPS endpoint: `Received HTTP code 403 from proxy after CONNECT`. Earlier, the cloud workspace had the same block.
- **Not claiming a pass.** Nothing about `supabase db dump` behaviour is newly proven.
- Ready to run on your PC: `backend/scripts/backup_rehearsal/run_cli_backup.ps1` plus `analyze_dump.py` and `expected_counts.json` (the 20 non-empty tables and counts from the earlier verified backup). The script reads the connection string from a hidden prompt, refuses any string that is not the test project's session pooler, logs with the string redacted, runs roles/schema/data dumps, writes SHA-256 sums and read-only copies, runs `psql` live counts, and prints a sanitized inspection. Tested here only on a synthetic dump (it counted COPY rows and bcrypt-looking hashes correctly, and flagged mismatches). It has **not** been run against Supabase.
- Known risk to check: `supabase db dump` runs `pg_dump` in Docker, so it fails if Docker Desktop is not running. If it fails, send me `cli_backup_run.log` and use Route B (`pg_dump`) from the runbook.

### Gap 2: `match_knowledge_chunks`
- Test database: `select ... from pg_proc where proname ilike '%knowledge%' or '%match%chunk%'` returns **no rows** (FAIL). The restored schema was built without it.
- Only known facts from the earlier read-only look at production (`live_schema.json`): signature `match_knowledge_chunks(query_embedding vector, match_count integer)`, security invoker. The body, grants and `search_path` were not captured. The repo has no migration defining it (the code calls it via `rpc`; a comment refers to a "Step 16 migration" that is not in the repo). **I did not write a replacement.**
- Dependencies that exist in the test project: extension `vector` 0.8.2 (schema `public`), table `public.knowledge_chunks` (columns include `embedding vector`, `content`, `disease_id`), 2 rows, one RLS policy "Anyone authenticated can read knowledge chunks" (SELECT). A direct `embedding <=> embedding` nearest-neighbour query over both rows succeeded (2/2). That proves the pgvector operator works there; it does **not** test the function.
- To close: run the Step 0 query in the runbook on production (read-only, needs your approval) to save the definition, then restore into the test project and run the checks in runbook step 3b.

### Gap 3: Auth. BLOCKED
- No Auth call can leave this environment (same 403/DNS blocks). Not tested: correct login, wrong password, unconfirmed account, session, refresh, re-use, sign-out.
- Earlier verified (database level only, not through the Auth API): all 4 password hashes byte-identical after restore; bcrypt accepts the right password and rejects a wrong one; account `d` is unconfirmed (`email_confirmed_at` is null).
- Ready to run: `backend/scripts/backup_rehearsal/auth_storage_rehearsal.py`. It uses only the standard library, the hard-coded test project URL, the local fictional accounts file, and hidden prompts for keys. It never prints tokens or passwords and writes statuses only to `results.json`. Not yet run.

### Gap 4: Storage
- **PASS (database level):** the restored project has bucket `rehearsal-reports` (private) and one `storage.objects` row (`size` 2048 in metadata). `storage.objects` has columns `id, bucket_id, name, owner, metadata, ...` and **no `bytea`/`oid` column; there are 0 large objects**, so file bytes cannot be in a database backup. There are no policies on `storage.objects`, so signed-in users cannot upload (expected to be refused; the script checks this).
- **BLOCKED:** actual upload, download, hash comparison and bucket-permission calls. The 2048-byte object is a metadata row only; no real file exists behind it, so restoring it demonstrates the limitation rather than a working download.

### Gap 5: runbook
`docs/PRODUCTION_BACKUP_RUNBOOK.md` now has: a status line that says what is and is not proven; an exact file-coverage table; a read-only function and extension capture in step 0; what the real CLI run must show; the Storage file backup procedure; required extensions; session and refresh-token handling; a restore validation checklist; fresh-project limits. The evidence archive and checksums from the earlier stage are unchanged.

## Things to know
- I printed the four fictional rehearsal passwords into this session's tool output by mistake (a display filter missed the `pw` key). They exist only in the test project, were not written into any report or commit. If you want to be tidy, delete the test project when finished.
- The `fictional_accounts.local.json` file (fictional passwords, test project only) is not in the repo or any archive. I placed a copy on your PC in `neuro-mas-backups\2026-12-20_deploy-prep\`, outside the git repo, for the Auth script to read. Do not commit it.
- On your PC the `deploy/prep-2026-12-20` branch is now at `eb138ec`. A leftover branch `deploy/prep-2026-12-20-new` (same commit) could not be deleted because deletion in that folder needs approval; it is harmless.

## What you need to do (when ready)
1. Install Supabase CLI, Docker Desktop and PostgreSQL 17 client tools if missing; run `run_cli_backup.ps1` and type the test project's session pooler string at the hidden prompt. Send back only `cli_backup_run.log`, `inspection.json`, `SHA256SUMS.txt`.
2. Run `auth_storage_rehearsal.py` with the fictional accounts file, and send back `results.json`.
3. Approve a read-only capture of the production function definition, if you want gap 2 closed.

Stage 1 and Stage 2 have not been started.
