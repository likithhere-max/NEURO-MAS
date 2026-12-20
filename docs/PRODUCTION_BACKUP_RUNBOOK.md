# Production backup runbook: Supabase project `neuro-mas`

**Status: PREPARED, NOT EXECUTED.** No backup has been made. Every step below is yours to run, after you approve it.
The backup holds real patient and account data. Treat each file as confidential.

## Facts this runbook is built on
| Fact | Source |
|---|---|
| The organisation is on the **free plan**. | Supabase connector, read 2026-12-20 |
| Free-plan projects get **no automatic backups**. Supabase recommends exporting with `supabase db dump` and keeping copies elsewhere. | Supabase docs, "Database Backups" |
| The project runs **PostgreSQL 17**, so `pg_dump`/`psql` must be **version 17 or newer** (an older `pg_dump` refuses a newer server). | `get_project`, 2026-12-20 |
| A database backup holds Storage **metadata only, not the files**. The app uses no Storage buckets. Step 0 counts buckets and objects; if either count is above 0, also follow step 2c. | Supabase docs; repository |
| Rows on 2026-12-20: 33 patients, 41 workflows, 57 actions, 56 alerts, 8 profiles, 9 sign-in users. | read-only `count(*)` |

## What you need (once)
1. **PostgreSQL 17 client tools on Windows.** Download the installer from postgresql.org/download/windows. Choose only "Command Line Tools" if offered. Then add `C:\Program Files\PostgreSQL\17\bin` to PATH (System Properties > Advanced > Environment Variables > Path). Check with `pg_dump --version`; it must say 17 or higher.
2. **Optional, for route A:** the Supabase CLI and Docker Desktop. The CLI runs `pg_dump` inside Docker.
3. **The connection string.** Open the Supabase dashboard > project `neuro-mas` > **Connect** > **Session pooler**. Use the session pooler: the direct connection needs IPv6.
4. **The database password.** If you don't know it, reset it under Database > Settings. That is a credential change, so do it only if you choose to. The app does not use this password, because the backend uses the API keys. **Never paste the password or connection string into a chat**, including this one.

Put the connection string in your own PowerShell window only:
```powershell
$env:DB_URL = "postgresql://postgres.<ref>:<password>@<pooler-host>:5432/postgres"   # typed by you, never shared
$stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
$dir = "$HOME\Documents\neuro-mas-db-backup-$stamp"; New-Item -ItemType Directory $dir | Out-Null; Set-Location $dir
```
Afterwards, close the window or clear the variable with `Remove-Item Env:DB_URL`.

## Step 0: record what is there (read-only)
In the dashboard, open SQL Editor > New query and paste `backend/scripts/live_package/00_preflight_readonly.sql`. Run it, then save the JSON result as `preflight-before.json` in `$dir`.

It records row counts for all 16 tables, the number of sign-in users, Storage buckets and objects, which stage the database is at, and the current access rules. This is the reference that the restore is checked against.

## Step 1: the backup
### Route A: Supabase's documented method (Supabase CLI and Docker)
```powershell
supabase db dump --db-url "$env:DB_URL" -f roles.sql --role-only
supabase db dump --db-url "$env:DB_URL" -f schema.sql
supabase db dump --db-url "$env:DB_URL" -f data.sql --use-copy --data-only -x "storage.buckets_vectors" -x "storage.vector_indexes"
```
`schema.sql` holds your tables, rules and functions. It leaves out the Supabase-managed schemas (auth, storage). `data.sql` holds the rows, including sign-in accounts. Step 3 proves this by restoring the files and comparing counts.

### Route B: archive copy (only PostgreSQL 17 tools needed; do it in addition to A, or alone if Docker isn't available)
```powershell
pg_dump "$env:DB_URL" --format=custom --file "neuro-mas-full-$stamp.dump"
pg_dump "$env:DB_URL" --schema=public --no-owner --no-privileges --file "public-schema-and-data-$stamp.sql"
pg_dump "$env:DB_URL" --data-only --table=auth.users --table=auth.identities --file "auth-accounts-$stamp.sql"
```
The `.dump` file is the complete archive. `pg_restore` can bring back any single table from it. These commands were rehearsed on plain local PostgreSQL with fictional rows: the restore gave identical counts for all 16 tables, `auth.users` and all 35 policies. They were **not** run against Supabase.

## Step 2: check the backup
a. **The files are not empty, and their checksums are recorded:**
```powershell
Get-ChildItem | Select-Object Name, Length
Get-FileHash * -Algorithm SHA256 | Format-Table Hash, Path -AutoSize | Out-File checksums.txt
pg_restore --list "neuro-mas-full-$stamp.dump" | Measure-Object -Line   # hundreds of entries, no error
Select-String -Path data.sql, "public-schema-and-data-$stamp.sql" -Pattern "COPY public.patients" | Select-Object -First 2
```
b. **Keep two copies.** Encrypt the folder first. For example, 7-Zip > Add to archive > Encryption AES-256, with a password you keep offline. Keep one copy on this PC and one off it (an external drive, or your own cloud storage). Never upload it to an AI tool, a chat or a public place.

c. **Storage objects (only if step 0 reported buckets or objects above 0).** Download every file from the dashboard's Storage section and keep the files with the backup. The app itself uses no buckets, so anything there was added by hand.

d. **Settings the dump does not hold.** Copy these by hand into `settings.txt` (no secrets):
- Authentication > URL Configuration: Site URL and redirect URLs.
- Providers > Email: whether "Confirm email" is on.
- The email templates, rate limits and SMTP settings.
- Database > Extensions in use, including `vector`.

API keys are not part of a database backup, and a new project gets new keys.

## Step 3: restore into a separate TEST project (never into `neuro-mas`)
1. **Approval needed:** create a new free project. In the same region (ap-south-1) is best. Do not reuse or unpause `likithhere-max's Project`.
2. In the test project, open Database > Extensions and enable **`vector`**. The `knowledge_chunks` table needs it.
3. Restore. This is Route A's documented command, with the test project's session-pooler URL in `$env:TEST_DB_URL`:
```powershell
psql --single-transaction --variable ON_ERROR_STOP=1 --file roles.sql --file schema.sql --command "SET session_replication_role = replica" --file data.sql --dbname "$env:TEST_DB_URL"
```
If it fails on `ALTER ... OWNER TO "supabase_admin"` or on a `cli_login_postgres` grant, Supabase's guide says to comment out that one line and run again. Nothing is kept from a failed run, because it is one transaction.

## Step 4: check the restore
1. In the test project's SQL editor, run `00_preflight_readonly.sql` and compare its `row_counts` and `auth_users` with `preflight-before.json`. **Every number must be equal.**
2. Confirm that `stage` says `not migrated` and that `unknown_policies` is `[]`.
3. Sign in to the test project's API with one of your fictional accounts; the password hashes come with the data. The keys differ, so sessions from the live project don't carry over.
4. **Use the test project as the dress rehearsal.** Run stage 1, the security probes, stage 2, the probes again, and both rollbacks there before touching live. See `LIVE_MIGRATION_EXECUTION_PLAN.md`, step T.
5. When done, delete the test project (it contains copies of real records) and note the date in `settings.txt`.

## Account and authentication recovery notes
- Restoring `auth.users` and `auth.identities` brings back the accounts and password hashes. People sign in again; old sessions and refresh tokens are not valid in a new project.
- If the live project itself ever has to be rebuilt from this backup, the project URL and keys change. Render's `SUPABASE_*` variables and the frontend build must then be updated. That is a recovery decision, not part of this migration (see `PRODUCTION_ROLLBACK_RUNBOOK.md`, case F).
- The migrations do not touch `auth` at all. A backup is needed to undo a data mistake, not an auth change.

## Done when
- [ ] Every file from step 1 exists, is non-empty and has a checksum.
- [ ] There are two encrypted copies, one of them off this PC.
- [ ] The test restore's counts equal `preflight-before.json`.
- [ ] Settings are recorded by hand.

Only then is the backup **verified**, and stage 1 may be approved.
