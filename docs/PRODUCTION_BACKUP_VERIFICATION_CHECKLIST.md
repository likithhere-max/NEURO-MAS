# PRODUCTION_BACKUP_VERIFICATION_CHECKLIST.md: `neuro-mas` (`cnopzywbjkhkcgqyunpu`)

Prepared 2026-12-22. **No production backup has been taken.** This is the gate before Stage 1: if any box below fails, do not run Stage 1.
Do the Windows rehearsal on the test project first (`WINDOWS_TEST_PROJECT_RUN_INSTRUCTIONS.md`). The production run uses the same tools.
Everything runs on your PC. The connection string and the dump files never go into chat, Git or any AI tool.
⛔ = needs your approval (production access).

## A. Before (read-only captures, ⛔)
In Dashboard > project **neuro-mas** (address bar shows `cnopzywbjkhkcgqyunpu`) > SQL Editor, run each file and save each result as JSON in the backup folder:
- [ ] `backend/scripts/live_package/00_preflight_readonly.sql` → `preflight-before.json`. Confirm `stage` = not migrated and `unknown_policies` = `[]`.
- [ ] `backend/scripts/backup_rehearsal/production_function_capture_READONLY.sql` → `functions-before.json` (the only copy of `match_knowledge_chunks` outside the database).
- [ ] `backend/scripts/backup_rehearsal/backup_expectations_READONLY.sql` → `backup-expectations.json` (counts and object names, no rows). Run it **immediately before** the dump, so the counts match.
- [ ] Settings by hand into `settings.txt` (no secrets): Site URL, redirect URLs, "Confirm email", password rules, SMTP on/off, email templates customised or not, extensions list.

## B. The dump (you, on your PC)
Open PowerShell in an empty folder, e.g. `$HOME\Documents\neuro-mas-prod-backup-<date>`. Type the **production** session-pooler string into a hidden prompt:
```powershell
$sec = Read-Host "neuro-mas session pooler string (hidden)" -AsSecureString
$env:DB_URL = [System.Net.NetworkCredential]::new("", $sec).Password
if ($env:DB_URL -notmatch '^postgres(ql)?://postgres\.cnopzywbjkhkcgqyunpu:.+@[^@/]+\.pooler\.supabase\.com:5432/postgres$') { throw "Not the neuro-mas session pooler (port 5432). Nothing run." }
function Must($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed with exit code $LASTEXITCODE. STOP." } }
supabase db dump --db-url $env:DB_URL -f roles.sql --role-only;  Must "roles dump"
supabase db dump --db-url $env:DB_URL -f schema.sql;             Must "schema dump"
supabase db dump --db-url $env:DB_URL -f data.sql --use-copy --data-only -x storage.buckets_vectors -x storage.vector_indexes;  Must "data dump"
pg_dump $env:DB_URL --format=custom --file neuro-mas-full.dump; Must "pg_dump archive"
Remove-Item Env:DB_URL; Remove-Variable sec
```
- [ ] All four commands ended without the STOP message.
- [ ] `psql --version` and `pg_dump --version` say 17 or higher (older clients can refuse a 17 server).

## C. Completeness (all must pass)
```powershell
$R = "<repo>\backend\scripts\backup_rehearsal"
python -I "$R\make_expectations.py" backup-expectations.json . --require-function match_knowledge_chunks
python -I "$R\analyze_dump.py" . --expected expected_counts.json --objects expected_objects.json --out inspection.json
pg_restore --list neuro-mas-full.dump | Measure-Object -Line
```
- [ ] `make_expectations.py` succeeds. If it says the function is missing, production lost `match_knowledge_chunks`: stop and investigate.
- [ ] Analyzer prints **INSPECTION VERDICT: PASS**. That means:
  - every file is present, non-empty and valid UTF-8;
  - `data.sql` starts with `SET session_replication_role = replica`, and every COPY block is terminated with correct column counts;
  - **every public table** has a COPY block with exactly the expected rows (empty tables included);
  - `auth.users` and `auth.identities` match the captured counts, and every user has a bcrypt-shaped hash (counted, never shown);
  - `storage.buckets` and `storage.objects` match;
  - the five documented excluded tables are absent;
  - `schema.sql` defines every public table, has the expected policy count, the `vector` extension and **`match_knowledge_chunks`**, and no `auth`/`storage` tables.
- [ ] `pg_restore --list` gives hundreds of lines and no error.
- [ ] `functions-before.json` contains a full `CREATE OR REPLACE FUNCTION public.match_knowledge_chunks` text.
- [ ] If `preflight-before.json` shows Storage objects above 0: download those files separately and hash them (`storage-files.sha256`). The app uses no buckets, so 0 is expected.

## D. Checksums and copies
```powershell
Get-ChildItem -File | Where-Object Name -ne SHA256SUMS.txt | ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name } | Set-Content SHA256SUMS.txt -Encoding ascii
Get-ChildItem *.sql, *.dump | ForEach-Object { $_.IsReadOnly = $true }
```
- [ ] `SHA256SUMS.txt` lists every file.
- [ ] Encrypt the folder (7-Zip, AES-256, password kept offline). Make **two** copies: one on this PC, one on an external drive or your own private cloud storage.
- [ ] Verify each copy: extract to a temporary folder and run
  `Get-Content SHA256SUMS.txt | ForEach-Object { $h,$n = $_ -split '  ',2; if ((Get-FileHash $n -Algorithm SHA256).Hash.ToLower() -ne $h) { "MISMATCH $n" } }`. It must print nothing.
- [ ] Note the SHA-256 of the encrypted archive itself in your release log.

## E. Restore test (strongly recommended; ⛔ for the test project's slot)
Proving restorability needs a second project. Your free plan allows 2 active projects, and both slots are taken (`neuro-mas`, `neuro-mas-deployment-rehearsal`). Options:
1. Restore into `neuro-mas-deployment-rehearsal` after emptying it (same guarded procedure as the 20 Dec audit). It loses the rehearsal state; acceptable once the rehearsals are done.
2. Pause the test project, create a temporary one, restore, check, delete it.
3. Skip the restore test and accept the risk: say so in the release log. The content check in C plus the earlier verified restore of the same dump format on the test project are partial evidence only.

If you restore production data anywhere: the copy contains whatever is in production (accounts, records). Treat that project like production and delete it when done.
Restore command and comparison: `PRODUCTION_BACKUP_RUNBOOK.md` step 3.

## F. Go / no-go for Stage 1
Go only if A, B, C and D are all ticked. E done, or its skipping written down. Write the backup folder name and the archive's SHA-256 into the release log.
