# Phase 2A.1: script audit and hardening report

Date: 2026-12-20. Scope: the local rehearsal scripts in `backend/scripts/backup_rehearsal/` for the test project `neuro-mas-deployment-rehearsal` (`rtzpezgkjzsrsouihkhf`).
Not done, by instruction: no Stage 1 or 2, no production connection, no push, no deploy, no credential change, test project not deleted. The only Supabase calls made were read-only catalog queries on the **test** project, to syntax-check the production capture query.

## 1. Bottom line

The three scripts were rewritten after a line-by-line review, and tested against synthetic fixtures: **36 of 36 self-tests pass**, and deliberately breaking the scripts makes the matching tests fail (section 4). That shows the scripts' *logic*. It proves **nothing** about real Supabase, the real CLI's output format, Docker on your PC, or Windows PowerShell 5.1. The first real run may still produce a FAIL caused by an assumption of mine about the CLI's output. If so, send me the four result files and I will adjust; I will not loosen a check to get a pass.

## 2. What I found and changed

### `run_cli_backup.ps1` (PowerShell)
| Before | After |
|---|---|
| Exit codes of the three dumps were never checked; the script went on regardless. | Every external command goes through one wrapper that captures the exit code **immediately**. A non-zero exit prints FAIL and stops. Later dumps are not attempted (tested: after a failed schema dump, the data dump is never called). |
| A missing or zero-byte file was not detected. | Each file is checked right after its dump (exists, size above 0), and all three again before moving on. FAIL and stop otherwise. |
| `data.sql` exclusions were not in the command. | `-x storage.buckets_vectors -x storage.vector_indexes` are in the data dump command (checked in the self-test by reading the fake CLI's recorded arguments). |
| No client version check. | `psql` and `pg_dump` must report major version 17 or higher; older is FAIL. Docker daemon must answer. The CLI, Python (the Microsoft Store stub is detected by running a real command) must work. |
| Connection string was checked for the project only. | Still checks the project (`postgres.<ref>` user), and now also requires a Supabase pooler host, port **5432**, and the right overall shape. Port 6543 (transaction pooler) is refused because it cannot dump. Checked before any command runs. |
| Output could contain the connection string (CLI error text). | Everything printed or logged goes through a redactor (the whole string, the password raw and URL-decoded, and any `postgres://...` pattern). Tested with a fake CLI that prints the string in its error. |
| Always ended with a summary that looked like success. | Each step prints `[PASS]`, `[FAIL]` or `[NOT TESTED]`. `OVERALL: PASS` only if nothing failed and no mandatory step is untested; otherwise `FAIL` (exit 1) or `INCOMPLETE` (exit 3). |
| Output folder reused between runs. | Each run gets its own timestamped folder; dump files are made read-only after checksums are re-verified. |
| `-Encoding UTF8` writes a byte-order mark in Windows PowerShell 5.1, which would break Python's JSON read. | JSON/checksum files are written as ASCII, and the Python side also accepts a BOM. (Fix made from knowledge of 5.1; **not run on Windows**.) |

### `analyze_dump.py`
| Before | After |
|---|---|
| Printed a report and always exited 0. | Exits **0 only if every mandatory check passes**; 1 otherwise; prints `INSPECTION VERDICT: PASS/FAIL`. |
| A missing or empty file was skipped silently. | Missing, empty, unreadable, non-UTF-8 files are each a FAIL. A data file with no COPY blocks (for example only an error message) is a FAIL. |
| No structural checks. | COPY blocks must be terminated (a truncated file fails), every row must have the right column count, and no table may appear twice. |
| Expected counts were an optional input. | All 20 expected tables must exist with the exact counts; `auth.users` and `auth.identities` present and equal; `storage.buckets` and `storage.objects` present and equal. |
| Hashes only counted. | Still never shown. Every user must have a non-empty hash and every hash must be bcrypt-shaped (60 characters, `$2a$/$2b$/$2y$`). |
| Exclusions listed, not enforced. | None of the five documented excluded tables may appear in `data.sql`. |
| `schema.sql` only loosely checked. | 16 public tables, exactly 35 policies, the `vector` extension, no `auth`/`storage` table definitions (documented exclusion). Advisory (reported, not blocking): `pgcrypto`, `uuid-ossp`, RLS statements, roles. |
| Optional live comparison silently absent. | If the PowerShell script supplies live `psql` counts, the dump must equal them; a difference is FAIL. |
| Function check absent. | Required functions: none for the test project. `match_knowledge_chunks` is reported as a **known gap** ("absent, as expected for the test project"), never hidden. If the production profile is used later it can be made required in `expected_objects.json`. |

### `auth_storage_rehearsal.py`
These were real defects in my Phase 2A version, found by reading it line by line:
1. **Wrong claim:** it said a successful login by the unconfirmed account would mean "Confirm email is OFF". That is not true: the server refuses unconfirmed accounts either way. The check now only asserts what it can: the unconfirmed account is refused with `email_not_confirmed`. The project's "Confirm email" switch for new sign-ups is marked **NOT TESTED** (it needs a real sign-up, which creates a user and sends mail; check it in the dashboard).
2. **Test order flaw:** the sign-out test reused the session that the refresh-reuse test had already damaged (replaying an old refresh token can revoke the whole token family), so "refresh refused after sign-out" could have passed for the wrong reason. Sign-out tests now use **fresh logins**, and there is a separate global sign-out test (a second session of the same user must also end).
3. **Reuse assumptions:** an immediate replay is only **INFO** (it depends on the project's reuse interval, default 10 s). The assertion is only that an old token is refused after a wait (`--reuse-wait`, default 15 s); if it fails, the message tells you to check the reuse interval instead of silently changing the expectation. The state of the newest token after a replay is INFO, not asserted.
4. **Weak Storage test:** "anonymous download refused" used a path that does not exist, so it would pass regardless of permissions. It now uploads a real test object and checks that the anon key, the public URL, and signed-in patients **do not get the bytes**. A signed-in upload with no policy must be refused; if it succeeds, that is a FAIL and the object is cleaned up.
5. **Verification and cleanup:** upload, then download must match by SHA-256 and length, metadata size and type must match. The test file is deleted in a `finally` block, then checked to be no longer downloadable. If delete or the check fails, the script prints `LEFTOVER OBJECT: <bucket/path>`, records a FAIL and exits non-zero.
6. **Network failure** is now `BLOCKED` (not a confusing FAIL), and any BLOCKED or FAIL gives exit code 1.
7. **Credential exposure:** passwords (including the wrong-password attempts), keys and tokens are registered as secrets and masked in everything printed or written. The self-test (s9) uses a server that echoes keys and passwords back in its error text, and checks they are masked. That test found one real leak in my fix-in-progress: the attempted wrong password was not registered, so its suffix would have shown. Fixed. Keys must be the right kind (a service key typed into the publishable prompt is refused before any request); if a key's embedded project reference is not the test project, it is refused. The new-style `sb_` keys are sent only in the `apikey` header, as they are not JWTs.
8. Results go to an explicit `--out` file as statuses only; accounts file is read with BOM tolerance.

## 3. Synthetic test results (36 of 36 passed)
Full list: `docs/PHASE_2A1_SYNTHETIC_TEST_RESULTS.txt`. Environment: PowerShell **7.4.6 on Linux**, Python 3.13, fake `supabase`/`docker`/`psql`/`pg_dump` programs, a mock Auth+Storage API on 127.0.0.1. No Supabase service was contacted.

| Scenario you asked for | Tests | Result |
|---|---|---|
| Successful dump analysis | a1 (analyzer), p1 (whole PowerShell run, 20 of 20 mandatory checks) | PASS |
| Missing dump file | a2 (3 variants), p3 (CLI exits 0 but writes no data file) | script reports FAIL, exit 1 |
| Zero-byte dump file | a3 (2 variants), p3 (zero-byte data file) | script reports FAIL |
| Incorrect table counts | a4, a11 (dump vs live), p6 (whole run) | FAIL, names the table |
| Missing auth data | a5 (users and identities absent), a5b (bad hash shape) | FAIL |
| Missing storage metadata | a6 | FAIL |
| Failed command exit code | p2 (schema and data dump), p5 (old psql 16, Docker down) | FAIL and stops; later dump not run; no connection string in output |
| Invalid project connection string | p4: another project, port 6543, direct connection, garbage | refused before any command; the fake CLI is never called |
| Extra | a7 excluded table present, a8 truncated file, a9 wrong policy count and managed tables, a10 garbage and error-message files, a12 known-gap reporting, s1 to s9 Auth/Storage logic | all behave as intended |

**Mutation check** (did the tests actually test?): I broke the scripts on purpose, one behaviour at a time, and re-ran the tests. Killed (a test failed, as it should): ignore dump exit code; accept zero-byte dump; accept old psql; accept port 6543; disable redaction entirely; ignore policy count; ignore storage tables; make reuse check always pass; hide cleanup failure; make the Storage leak verdict always pass; disable secret scrubbing. Three first survived: a single redaction layer (a second layer covered it, so I disabled both), one leak route (two other routes covered it, so I broke the verdict), and the key scrubber (no test existed; I added s9, which also found the real leak above). Final state: all 36 pass with the real scripts, and every mutant above is killed.

**What these tests do not show**
- Nothing about the **real Supabase CLI**: its exact output, flags on your version, or Docker behaviour. Dump format assumptions (COPY header shape, `CREATE EXTENSION` lines, 35 policies, no managed-schema tables) come from my reading of the CLI and the earlier test-project facts. A wrong assumption would show up as a FAIL on the first real run.
- Nothing about **Windows PowerShell 5.1** or the Windows Python launcher. Compatibility fixes are made but not run.
- Nothing about **real Auth/Storage** responses. The mock encodes my understanding of the API (400 `invalid_credentials`, `email_not_confirmed`, 204 on logout, and so on). The real server may differ; the script reports what it sees.

## 4. `match_knowledge_chunks` (handled separately)
- Not invented. The test database lacks it; its original text is not in the repo; the only source is production.
- **Prepared, not run:** `backend/scripts/backup_rehearsal/production_function_capture_READONLY.sql`. It starts with `begin read only` and ends with `rollback`, only reads system catalogs (definition via `pg_get_functiondef`, owner, SECURITY mode, `search_path` setting, execute grants for `anon`/`authenticated`/`service_role`, extensions, the table's columns and indexes, its RLS policy, and a row count). It reads no patient data and no row contents.
- **It requires your explicit approval before it is run on production** (`neuro-mas`, `cnopzywbjkhkcgqyunpu`). The file's header says so. I did not connect to or query production. I syntax-checked its statements on the **test** project: they ran without error and returned nothing for the function (expected) and the table's real columns (for example `embedding vector(768)`).
- The extension-owned pgvector functions were first flooding the "other functions" listing; the query now excludes them.

## 5. Windows instructions
`docs/WINDOWS_TEST_PROJECT_RUN_INSTRUCTIONS.md` has the exact PowerShell commands for: Supabase CLI check, Docker check, PostgreSQL 17 tools check, the CLI backup, the analyzer, and the Auth and Storage rehearsal; where to find each connection string and key; and which four files to send back. All secrets go into hidden prompts.

## 6. Remaining blockers
1. **You must run the real test.** CLI backup, Auth and Storage tests are still unexecuted (no network path from my environment to Supabase).
2. **Unknown on your PC:** whether the Supabase CLI, Docker Desktop, PostgreSQL 17 tools and Python are installed. The script reports each.
3. **Test project database password.** You may need to reset it (test project only) to build the connection string.
4. **First-run risk:** a FAIL caused by a wrong assumption about the real CLI output. Send `inspection.json` and I will diagnose without loosening checks.
5. **Windows PowerShell 5.1 / Windows Python:** fixes made but never run there.
6. **`match_knowledge_chunks` original definition:** needs your approval to run the read-only query on production.
7. **A real restore into a fresh project** is still not possible on the free plan (2 active projects) unless you free a slot.
8. **"Confirm email" for new sign-ups:** NOT TESTED by design; check in the dashboard.
9. **Refresh-token reuse interval:** project setting; the test assumes the default (10 s) and waits 15 s.
10. **Stage 1 and Stage 2** migrations are not started. They stay blocked until you review these results.

## 7. Files and commits
Scripts: `run_cli_backup.ps1`, `analyze_dump.py`, `auth_storage_rehearsal.py`, `expected_counts.json`, `expected_objects.json`, `production_function_capture_READONLY.sql`, `tests/test_rehearsal_scripts.py`. Docs: this report, `WINDOWS_TEST_PROJECT_RUN_INSTRUCTIONS.md`, `PHASE_2A1_SYNTHETIC_TEST_RESULTS.txt`; runbook cross-references updated. Everything is committed locally on `deploy/prep-2026-12-20`; nothing is pushed.
