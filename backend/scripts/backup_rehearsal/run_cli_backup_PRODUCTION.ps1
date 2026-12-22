# PRODUCTION: neuro-mas (cnopzywbjkhkcgqyunpu). Production copy of run_cli_backup.ps1 (same checks, production expectations).
# Runs the documented Supabase CLI backup (roles, schema, data) and inspects it.
#
# Safety rules built in:
#  * The connection string is typed at a hidden prompt. It is never written to disk, never printed,
#    and every line that reaches the screen or the log is passed through a redactor first.
#  * Anything that is not the session pooler (port 5432) of PRODUCTION neuro-mas is refused.
#  * Every external command's exit code is checked immediately. A failed dump stops the run.
#  * A missing or zero-byte dump file stops the run. There is no "continue anyway".
#  * Output says PASS, FAIL or NOT TESTED for each step. OVERALL: PASS only if nothing failed
#    and nothing mandatory was left untested.
param(
  [string]$OutRoot = "$env:USERPROFILE\Downloads\neuro-mas-backups\2026-12-22_production",
  [string]$PythonExe = "python",
  [string]$ConnStringEnvVar = ""   # for the synthetic self-tests only; real runs use the hidden prompt
)
$ErrorActionPreference = "Stop"
$global:LASTEXITCODE = 0
$Ref = "cnopzywbjkhkcgqyunpu"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$OutDir = Join-Path $OutRoot "run-$stamp"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$LogFile = Join-Path $OutDir "cli_backup_run.log"
$script:secrets = @()
$script:results = New-Object System.Collections.ArrayList

function Redact([string]$t) {
  if ($null -eq $t) { return "" }
  foreach ($s in ($script:secrets | Sort-Object { $_.Length } -Descending)) { if ($s) { $t = $t.Replace($s, "***") } }
  return [regex]::Replace($t, 'postgres(ql)?://\S+', 'postgresql://***')
}
function Say([string]$m) { $r = Redact $m; Write-Host $r; Add-Content -Path $LogFile -Value $r -Encoding UTF8 }
function Result([string]$name, [string]$status, [string]$detail = "", [bool]$mandatory = $true) {
  [void]$script:results.Add([pscustomobject]@{ Name = $name; Status = $status; Detail = $detail; Mandatory = $mandatory })
  Say ("[{0,-10}] {1}{2}" -f $status, $name, $(if ($detail) { " - $detail" } else { "" }))
}
function Finish([string]$why = "") {
  if ($why) { Say $why }
  $fails = @($script:results | Where-Object { $_.Status -eq "FAIL" }).Count
  $nt = @($script:results | Where-Object { $_.Status -eq "NOT TESTED" -and $_.Mandatory }).Count
  Say ""; Say "==== SUMMARY ===="
  foreach ($r in $script:results) { Say ("[{0,-10}] {1}" -f $r.Status, $r.Name) }
  if ($fails -gt 0) { $v = "FAIL"; $code = 1 } elseif ($nt -gt 0) { $v = "INCOMPLETE (some steps NOT TESTED)"; $code = 3 } else { $v = "PASS"; $code = 0 }
  Say "OVERALL: $v"
  Say "Send back ONLY: cli_backup_run.log, inspection.json, SHA256SUMS.txt (they hold no connection string and no row data). Never send the .sql files."
  Say "This is the PRODUCTION backup. Next: encrypt the folder (7-Zip AES-256) and copy the archive off this PC."
  Remove-Variable url -ErrorAction SilentlyContinue
  exit $code
}
function Invoke-Native([string]$Exe, [string[]]$ArgList) {
  $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  $code = -1; $text = ""
  try {
    $lines = & $Exe @ArgList 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $text = ($lines -join "`n")
  } catch { $code = -1; $text = "could not start '$Exe': $($_.Exception.Message)" }
  finally { $ErrorActionPreference = $prev }
  if ($null -eq $code) { $code = -1 }
  return [pscustomobject]@{ ExitCode = $code; Output = $text }
}
function Tail([string]$t, [int]$n = 8) { (($t -split "`n") | Select-Object -Last $n) -join "`n" }

Say "NeuroCare PRODUCTION backup ($Ref). Output folder: $OutDir"

# ---- 1. tools -------------------------------------------------------------------------------
foreach ($t in @("supabase", "docker", "psql", "pg_dump")) {
  if (-not (Get-Command $t -ErrorAction SilentlyContinue)) {
    if ($t -eq "pg_dump") { Result "tool: pg_dump" "NOT TESTED" "not installed; only needed for the Route B fallback" $false }
    else { Result "tool: $t" "FAIL" "not found on PATH"; }
  }
}
if (@($script:results | Where-Object { $_.Status -eq "FAIL" }).Count -gt 0) { Finish "STOP: install the missing tool(s) above, then run again." }

$v = Invoke-Native "supabase" @("--version")
if ($v.ExitCode -ne 0) { Result "tool: supabase CLI" "FAIL" "'supabase --version' exit code $($v.ExitCode)"; Finish "STOP." }
Result "tool: supabase CLI" "PASS" ("version " + (Tail $v.Output 1).Trim())

$dk = Invoke-Native "docker" @("version", "--format", "{{.Server.Version}}")
if ($dk.ExitCode -ne 0 -or -not $dk.Output.Trim()) {
  Result "tool: Docker daemon" "FAIL" "Docker Desktop is not running (supabase db dump runs pg_dump inside Docker)"; Finish "STOP: start Docker Desktop and run again."
}
Result "tool: Docker daemon" "PASS" ("server " + (Tail $dk.Output 1).Trim())

foreach ($t in @("psql", "pg_dump")) {
  if (-not (Get-Command $t -ErrorAction SilentlyContinue)) { continue }
  $pv = Invoke-Native $t @("--version")
  $m = [regex]::Match($pv.Output, '(\d+)(\.\d+)*')
  if ($pv.ExitCode -ne 0 -or -not $m.Success) { Result "tool: $t version" "FAIL" "could not read version"; Finish "STOP." }
  $major = [int]$m.Groups[1].Value
  if ($major -lt 17) { Result "tool: $t version" "FAIL" "version $($m.Value) is older than PostgreSQL 17 (the project runs 17; an older client can refuse or mis-read)"; Finish "STOP: install PostgreSQL 17 command-line tools." }
  Result "tool: $t version" "PASS" "version $($m.Value) (>= 17)"
}
$havePython = [bool](Get-Command $PythonExe -ErrorAction SilentlyContinue)
if (-not $havePython) { Result "tool: python" "FAIL" "needed for the dump inspection"; Finish "STOP: install Python 3 or pass -PythonExe." }
$pt = Invoke-Native $PythonExe @("-c", "print(40+2)")
if ($pt.ExitCode -ne 0 -or $pt.Output.Trim() -ne "42") { Result "tool: python" "FAIL" "'$PythonExe' did not run (on Windows this is often the Microsoft Store stub: install Python or pass -PythonExe with the full path)"; Finish "STOP." }
Result "tool: python" "PASS" ""

# ---- 2. connection string (hidden prompt; production only) ---------------------------------
if ($ConnStringEnvVar) { $url = [Environment]::GetEnvironmentVariable($ConnStringEnvVar) }
else {
  $sec = Read-Host "Session pooler connection string of PRODUCTION neuro-mas (input hidden)" -AsSecureString
  $url = [System.Net.NetworkCredential]::new("", $sec).Password
}
$script:secrets += $url
$m = [regex]::Match([string]$url, '^postgres(?:ql)?://([^:@/]+):(.*)@([^@/:]+):(\d+)/(\w+)(\?.*)?$')
if ($m.Success) { $script:secrets += $m.Groups[2].Value; try { $script:secrets += [uri]::UnescapeDataString($m.Groups[2].Value) } catch {} }
if (-not $m.Success) { Result "connection string: shape" "FAIL" "not a postgresql://user:password@host:port/db string (value not shown)"; Finish "STOP: nothing was run." }
if ($m.Groups[1].Value -ne "postgres.$Ref") { Result "connection string: project" "FAIL" "user is not postgres.cnopzywbjkhkcgqyunpu; this script only accepts production neuro-mas"; Finish "STOP: nothing was run." }
if ($m.Groups[3].Value -notlike "*.pooler.supabase.com") { Result "connection string: host" "FAIL" "host is not a Supabase session pooler"; Finish "STOP: nothing was run." }
if ($m.Groups[4].Value -ne "5432") { Result "connection string: port" "FAIL" "port is not 5432 (session pooler). 6543 is the transaction pooler and cannot be used for dumps"; Finish "STOP: nothing was run." }
Result "connection string: production session pooler" "PASS" "user, host and port checked (value not shown)"

# ---- 3. dumps: every exit code and every file is checked ------------------------------------
$dumps = @(
  @{ Name = "roles.sql";  Args = @("--role-only") },
  @{ Name = "schema.sql"; Args = @() },
  @{ Name = "data.sql";   Args = @("--use-copy", "--data-only", "-x", "storage.buckets_vectors", "-x", "storage.vector_indexes") }
)
foreach ($d in $dumps) {
  $path = Join-Path $OutDir $d.Name
  $argList = @("db", "dump", "--db-url", $url, "-f", $path) + $d.Args
  $r = Invoke-Native "supabase" $argList
  $code = $r.ExitCode
  Add-Content -Path $LogFile -Value (Redact (Tail $r.Output 15)) -Encoding UTF8
  if ($code -ne 0) { Result "dump $($d.Name): exit code" "FAIL" "supabase exited with code $code. Last lines of its output are in the log (redacted)"; Say (Redact (Tail $r.Output 6)); Finish "STOP: dump failed; later dumps were NOT run." }
  Result "dump $($d.Name): exit code" "PASS" "0"
  if (-not (Test-Path -LiteralPath $path)) { Result "dump $($d.Name): file created" "FAIL" "the CLI exited 0 but produced no file"; Finish "STOP." }
  $len = (Get-Item -LiteralPath $path).Length
  if ($len -le 0) { Result "dump $($d.Name): file created" "FAIL" "file is 0 bytes"; Finish "STOP." }
  Result "dump $($d.Name): file created" "PASS" "$len bytes"
}
foreach ($n in @("roles.sql", "schema.sql", "data.sql")) {
  if (-not (Test-Path -LiteralPath (Join-Path $OutDir $n)) -or (Get-Item -LiteralPath (Join-Path $OutDir $n)).Length -le 0) { Result "all three dump files present and non-empty" "FAIL" "$n missing or empty"; Finish "STOP." }
}
Result "all three dump files present and non-empty" "PASS" ""

# ---- 4. live row counts for comparison ---------------------------------------------------------
$expectedFile = Join-Path $here "production\expected_counts.json"
$expectedNames = (Get-Content $expectedFile -Raw | ConvertFrom-Json).PSObject.Properties.Name
$live = [ordered]@{}; $liveOk = $true
foreach ($t in $expectedNames) {
  if ($t -notmatch '^[a-z_]+\.[a-z_]+$') { $liveOk = $false; continue }
  $r = Invoke-Native "psql" @($url, "-X", "-At", "-v", "ON_ERROR_STOP=1", "-c", "select count(*) from $t")
  $val = $r.Output.Trim()
  if ($r.ExitCode -ne 0 -or $val -notmatch '^\d+$') { $liveOk = $false; Result "psql count $t" "FAIL" "exit code $($r.ExitCode)"; continue }
  $live[$t] = [int]$val
}
$liveFile = Join-Path $OutDir "live_counts.json"
if ($liveOk) { ($live | ConvertTo-Json) | Set-Content -Path $liveFile -Encoding ASCII; Result "live row counts via psql" "PASS" "$($live.Count) tables counted" }
else { Result "live row counts via psql" "FAIL" "one or more counts failed; the dump is still inspected below" }

# ---- 5. checksums (and re-read) ----------------------------------------------------------------
$sumFile = Join-Path $OutDir "SHA256SUMS.txt"
$lines = foreach ($n in @("roles.sql", "schema.sql", "data.sql")) { "{0}  {1}" -f (Get-FileHash (Join-Path $OutDir $n) -Algorithm SHA256).Hash.ToLower(), $n }
$lines | Set-Content -Path $sumFile -Encoding ASCII
$bad = 0
foreach ($l in (Get-Content $sumFile)) { $h, $n = $l -split "  ", 2; if ((Get-FileHash (Join-Path $OutDir $n) -Algorithm SHA256).Hash.ToLower() -ne $h) { $bad++ } }
if ($bad -eq 0) { Result "checksums recorded and re-verified" "PASS" "SHA256SUMS.txt" } else { Result "checksums recorded and re-verified" "FAIL" "$bad file(s) changed while hashing" }
foreach ($n in @("roles.sql", "schema.sql", "data.sql")) { (Get-Item (Join-Path $OutDir $n)).IsReadOnly = $true }

# ---- 6. inspection ---------------------------------------------------------------------------------
$pyArgs = @("-I", (Join-Path $here "analyze_dump.py"), $OutDir, "--expected", $expectedFile, "--objects", (Join-Path $here "production\expected_objects.json"), "--out", (Join-Path $OutDir "inspection.json"))
if ($liveOk) { $pyArgs += @("--live", $liveFile) }
$r = Invoke-Native $PythonExe $pyArgs
Say $r.Output
if ($r.ExitCode -eq 0) { Result "dump inspection (all mandatory checks)" "PASS" "see inspection.json" }
else { Result "dump inspection (all mandatory checks)" "FAIL" "analyzer exit code $($r.ExitCode); failing checks are listed above" }

Result "restore into a second project" "NOT TESTED" "outside this script" $false
Result "real Auth sign-in / Storage files" "NOT TESTED" "run auth_storage_rehearsal.py separately" $false
Finish
