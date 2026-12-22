# Windows run instructions: real CLI backup, Auth and Storage rehearsal (TEST project only)

Test project: `neuro-mas-deployment-rehearsal`, ID `rtzpezgkjzsrsouihkhf`. **Never use the production project's strings or keys here.** The scripts refuse a connection string that is not this project's session pooler, and refuse keys from another project where they can tell.

You type every secret into a **hidden prompt** in your own window. Never paste a connection string, password or key into chat. Never put one in a file or in Git.

**Updated 2026-12-22.** The test project now holds the final migrated state after the rollback rehearsal: 19 public tables, 37 policies, the four fictional accounts and fictional rows. `expected_counts.json` and `expected_objects.json` match that state (checked against a read-only query). The scripts in the folder below were refreshed on 2026-12-22. If your copy says 16 tables or 35 policies, it is stale.
The data is synthetic or fictional only. Nothing here touches `neuro-mas`.

Order of the rehearsal (about 30 minutes):
1. Tool checks (sections 1 to 3).
2. CLI backup with automatic inspection (section 4). Expect `OVERALL: PASS`.
3. **Production dress rehearsal** (section 4b): the exact flow of `PRODUCTION_BACKUP_VERIFICATION_CHECKLIST.md`, against the test project.
4. Auth and Storage rehearsal (section 6).
5. Send back the result files (section 7).

Open **Windows PowerShell** (or PowerShell 7). Every command below can be pasted as-is. The scripts are in:
```powershell
$Rehearsal = "C:\Users\likit\Downloads\neuro-mas-ai-always-on\neuro-mas-backups\2026-12-20_deploy-prep\backup_rehearsal"
Set-Location $Rehearsal
Get-ChildItem -Recurse | Unblock-File          # the files came from outside; this removes the "downloaded" mark
```
If PowerShell says scripts are disabled, use `powershell -ExecutionPolicy Bypass -File ...` exactly as shown below. That affects only that one command.

## Before you start: the test project's database password
The backup needs the test project's **database password**. I created that project for you, so you may not know it. If you don't: Dashboard > project `neuro-mas-deployment-rehearsal` > Database > Settings > **Reset database password**, choose one, and keep it in your password manager. This is a change to the TEST project only. Do **not** do this in `neuro-mas`.

Get the connection string: Dashboard > the test project > **Connect** > **Session pooler**. It looks like `postgresql://postgres.rtzpezgkjzsrsouihkhf:[YOUR-PASSWORD]@aws-0-<region>.pooler.supabase.com:5432/postgres`. Replace `[YOUR-PASSWORD]` with the password. If the password contains `@ : / ? # %` etc., replace each such character with its percent code (for example `@` becomes `%40`).

## 1. Check the Supabase CLI
```powershell
supabase --version
```
Expected: a version number. If "not recognized": `scoop install supabase`, or `npm install -g supabase`, then open a new window and retry.

## 2. Check Docker Desktop
```powershell
docker version --format "{{.Server.Version}}"
```
Expected: a version number. If it shows "Cannot connect" or "error during connect": start Docker Desktop, wait until it says it is running, retry. `supabase db dump` runs `pg_dump` inside Docker, so this must work.

## 3. Check the PostgreSQL 17 tools
```powershell
psql --version
pg_dump --version
```
Expected: both say **17** or higher. If older, or not found: install the PostgreSQL 17 "Command Line Tools" from postgresql.org/download/windows and add `C:\Program Files\PostgreSQL\17\bin` to PATH, then open a new window.

Also check Python (the inspector needs it):
```powershell
python -c "print(40+2)"
```
Expected: `42`. If the Microsoft Store opens, install Python from python.org (or pass `-PythonExe "C:\full\path\python.exe"` in step 4).

## 4. Run the test-project CLI backup
```powershell
powershell -ExecutionPolicy Bypass -File .\run_cli_backup.ps1
```
It checks the tools again, then shows a **hidden** prompt: paste the session pooler string there and press Enter. Nothing is echoed. It then runs the three dumps, checks every exit code and every file, counts rows with `psql`, writes checksums, and runs the inspector. Read the last lines: `OVERALL: PASS`, `OVERALL: FAIL` or `OVERALL: INCOMPLETE`. Only PASS means every mandatory step passed. Even a PASS only describes this one run on the test project.

Output goes to `%USERPROFILE%\Downloads\neuro-mas-backups\2026-12-20_cli-backup-test\run-<date-time>\`. Treat that folder as private. It holds dump files (fictional data here, but practise as if real). **Do not send the `.sql` files anywhere.**

## 4b. Production dress rehearsal (same steps as the production checklist, on the test project)
This checks the expectation flow you will use on production, where no hand-made expectation files exist.
1. Dashboard > project **neuro-mas-deployment-rehearsal** (address bar shows `rtzpezgkjzsrsouihkhf`) > SQL Editor > New query. Paste `backup_expectations_READONLY.sql` from the folder > Run. Copy the result cell and save it as `backup-expectations.json` in the newest `run-...` folder from step 4.
2. Then:
```powershell
$run = Get-ChildItem "$env:USERPROFILE\Downloads\neuro-mas-backups\2026-12-20_cli-backup-test" -Directory | Sort-Object Name | Select-Object -Last 1
python -I .\make_expectations.py "$($run.FullName)\backup-expectations.json" "$($run.FullName)\generated"
python -I .\analyze_dump.py $run.FullName --expected "$($run.FullName)\generated\expected_counts.json" --objects "$($run.FullName)\generated\expected_objects.json" --out "$($run.FullName)\inspection-generated.json"
```
Expected: `INSPECTION VERDICT: PASS`. The generated files also require a COPY block for the three empty tables (`notifications`, `caregiver_links`, `emergency_contacts`). If those are reported missing, the CLI leaves empty tables out: tell me and I adjust the check. Don't edit it yourself.
3. Practise the checksum copy check from the production checklist, section D, on this folder: copy it elsewhere and run the verification line. It must print nothing.

## 5. Run the dump analyzer again on its own (optional, any time)
```powershell
$run = Get-ChildItem "$env:USERPROFILE\Downloads\neuro-mas-backups\2026-12-20_cli-backup-test" -Directory | Sort-Object Name | Select-Object -Last 1
python -I .\analyze_dump.py $run.FullName --expected .\expected_counts.json --objects .\expected_objects.json --live "$($run.FullName)\live_counts.json" --out "$($run.FullName)\inspection-rerun.json"
```
Expected: lines starting `[PASS]` and `INSPECTION VERDICT: PASS`. Exit code is 0 only if every mandatory check passed (`$LASTEXITCODE` shows it).

## 6. Run the Auth and Storage rehearsal
Do this **after** step 4 (it uses the `$run` variable from the first line of step 5; run that line if you skipped step 5), because signing in creates sessions and updates sign-in times in the test project's data.

Where to get the two keys: Dashboard > the test project > **Project Settings > API Keys**. The **publishable** key (`sb_publishable_...` or the legacy `anon` key) is the first prompt. The **secret / service_role** key is the second prompt; it can read and write everything in the test project, so it is used only for the Storage upload, download and cleanup tests. Leave the second prompt empty to skip those tests (they are then reported NOT TESTED).
```powershell
python -I .\auth_storage_rehearsal.py --accounts "..\fictional_accounts.local.json" --out "$($run.FullName)\auth_storage_results.json"
```
It signs in with the four fictional accounts, checks wrong passwords, the unconfirmed account, session, refresh, sign-out, then uploads a small fictional file, downloads it, compares SHA-256, checks metadata, checks the private bucket refuses outsiders, and deletes the file. It waits about 15 seconds once (the refresh-token reuse test). Look for `OVERALL: PASS`. If it prints `LEFTOVER OBJECT: ...`, delete that object by hand in Dashboard > Storage > `rehearsal-reports`.

`..\fictional_accounts.local.json` is the fictional-accounts file I placed one folder above this one. Do not commit it.

## 7. What to send back
Only these (they contain no connection string, key, password, token or row data):
- `cli_backup_run.log`
- `inspection.json`
- `SHA256SUMS.txt`
- `auth_storage_results.json`
- `inspection-generated.json` (from section 4b)

If anything printed FAIL, send those files too. A FAIL is useful information, not a problem to hide.

## Optional: run the scripts' own self-tests (synthetic data, no Supabase)
```powershell
python -m pip install pytest
python -I -m pytest .\tests -q
```
Tests that need PowerShell 7 (`pwsh`) are skipped if it is not installed.
