# Auth/Storage rehearsal 2026-12-22 (run-20261222-113338): failure investigation

Test project only (`rtzpezgkjzsrsouihkhf`). Read-only investigation: Supabase gateway logs, a read-only `auth.users` status query, key metadata, local file comparison. Nothing was changed in Supabase.

## Observed (from `auth_storage_results.json`)
- 7 Auth checks FAIL with HTTP 400 and **no Supabase error code**, including `GET /auth/v1/health`, which carries no account data.
- 4 NOT TESTED (follow-on tests that need a session).
- 5 Storage checks PASS (service-role key).

## Evidence
1. **Gateway logs, 05:50 to 06:35 UTC (11:20 to 12:05 IST):** the only requests from the run (client IP `49.238.50.20`, user agent `Python-urllib/3.13`) are the five Storage calls with an `sb_secret_` key (200, 200, 200, 200, then 400 "not found" after delete). **No request made with the publishable key reached Supabase's gateway**: not the health check, not the logins, not the anonymous Storage checks. No Auth service log entries exist in the window.
2. **Test project keys:** legacy `anon` (enabled) and one `sb_publishable_` key (enabled). The project URL is `https://rtzpezgkjzsrsouihkhf.supabase.co`.
3. **Accounts:** all four exist, `email` identity, expected confirmed/unconfirmed states, not banned or deleted; `last_sign_in_at` still the seed time 2026-12-19 (no login reached Auth). The stored hash md5 equals the untouched backup for all four. Every password in `fictional_accounts.local.json` verifies with bcrypt locally; the PC copy is identical (sha256 prefix `f2db0fa1bfe430be`).
4. **Script path:** both key types are sent the same way (`apikey` header only for `sb_` keys; legacy JWT keys also as `Authorization: Bearer`). The script checks that the first key is *not* a secret key and not from another project. It does **not** check that it *is* a valid publishable/anon key, so any malformed value is accepted and used.

## Conclusion
The Auth failures are an **input/transport problem with the publishable key value the script received**, not an Auth, account, password or project configuration problem. Rejection happened before Supabase's gateway (no gateway log, a 400 with no Supabase JSON error), which fits an invalid HTTP header value. The most likely cause is a control character in the value: on Windows, Python's hidden prompt reads raw keystrokes, so a paste that the console does not translate can arrive as a control character (Ctrl+V = `\x16`), which `strip()` does not remove. The secret key was evidently entered correctly. Not yet proven: the value itself was never logged (by design).

## Consequence for the Storage results
- Valid: upload, download with identical SHA-256 and length, metadata, cleanup. These used only the secret key.
- **Not valid as evidence:** "private bucket does not return the bytes to anon / public URL / signed-in patients" reported PASS, but the anonymous requests never reached Supabase, and no patient was signed in, so those reads were never made. The "signed-in patient upload is refused" check silently did not run. Status: **NOT TESTED**, not PASS. A script defect: a check that ran no probes must not report PASS.
