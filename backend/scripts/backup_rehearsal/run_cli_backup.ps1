# TEST PROJECT ONLY: neuro-mas-deployment-rehearsal (rtzpezgkjzsrsouihkhf).
# Runs the documented Supabase CLI backup (roles, schema, data) and inspects it.
# The connection string is typed into a hidden prompt: never pasted into chat, never
# written to disk, never printed. The script refuses any string that is not this project.
param([string]$OutDir = "$env:USERPROFILE\Downloads\neuro-mas-backups\2026-12-20_cli-backup-test")
$ErrorActionPreference = "Continue"
$Ref = "rtzpezgkjzsrsouihkhf"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$log = Join-Path $OutDir "cli_backup_run.log"
function Log($m) { $m | Tee-Object -FilePath $log -Append }

Log "== tool check =="
foreach ($t in @("supabase","psql","pg_dump","python","docker")) {
  $c = Get-Command $t -ErrorAction SilentlyContinue
  if ($c) { Log ("{0}: FOUND  {1}" -f $t, ((& $t --version 2>&1 | Select-Object -First 1) -join "")) }
  else    { Log ("{0}: NOT FOUND" -f $t) }
}
if (-not (Get-Command supabase -ErrorAction SilentlyContinue)) { Log "STOP: supabase CLI missing (npm i -g supabase, or scoop install supabase)."; exit 1 }

$sec = Read-Host "Session pooler connection string for the TEST project (hidden)" -AsSecureString
$url = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
if ($url -notmatch '^postgres(ql)?://postgres\.' + $Ref + ':' -or $url -notmatch 'pooler\.supabase\.com') {
  Log "STOP: connection string is not the session pooler of the test project $Ref. Nothing was run."; exit 2 }
Log "connection string accepted for project $Ref (value not logged)"

function RunCli($label, $cliArgs, $file) {
  Log "== $label =="
  $out = & supabase db dump --db-url $url -f (Join-Path $OutDir $file) @cliArgs 2>&1
  $code = $LASTEXITCODE
  ($out | Out-String).Replace($url, "***") | Tee-Object -FilePath $log -Append | Out-Null
  Log ("exit code {0}; file {1}: {2}" -f $code, $file, $(if (Test-Path (Join-Path $OutDir $file)) { "{0} bytes" -f (Get-Item (Join-Path $OutDir $file)).Length } else { "NOT CREATED" }))
}
RunCli "roles"  @("--role-only")               "roles.sql"
RunCli "schema" @()                            "schema.sql"
RunCli "data"   @("--data-only","--use-copy")  "data.sql"

Log "== live row counts (psql, for comparison) =="
$exp = Join-Path $OutDir "expected_counts.json"
if (Get-Command psql -ErrorAction SilentlyContinue) {
  $tables = (Get-Content (Join-Path $here "expected_counts.json") -Raw | ConvertFrom-Json).PSObject.Properties.Name
  $live = @{}
  foreach ($t in $tables) { $live[$t] = (& psql $url -At -c "select count(*) from $t" 2>&1 | Out-String).Trim() }
  ($live | ConvertTo-Json) | Tee-Object -FilePath $log -Append
} else { Log "psql not found: live counts NOT TESTED" }

Log "== checksums =="
Get-ChildItem $OutDir -Filter *.sql | ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name } | Tee-Object -FilePath (Join-Path $OutDir "SHA256SUMS.txt") | Tee-Object -FilePath $log -Append
Get-ChildItem $OutDir -Filter *.sql | ForEach-Object { $_.IsReadOnly = $true }

Log "== inspection =="
if (Get-Command python -ErrorAction SilentlyContinue) {
  python -I (Join-Path $here "analyze_dump.py") $OutDir (Join-Path $here "expected_counts.json") 2>&1 | Tee-Object -FilePath (Join-Path $OutDir "inspection.json") | Tee-Object -FilePath $log -Append
} else { Log "python not found: inspection NOT TESTED" }
Remove-Variable url, sec
Log "Done. Send back only: cli_backup_run.log, inspection.json, SHA256SUMS.txt (they contain no row data or connection string). Do NOT send the .sql files."
