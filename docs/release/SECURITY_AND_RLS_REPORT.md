# Security and RLS report

> **Update, evening of 22 Dec 2026.** No table, policy or migration changed. One new public address, `GET /api/v1/system/ai`, returns settings only; a test checks that the key never appears. The master switch is read before every external request and before every retry.

Date 22 Dec 2026.
**No production system was used for testing.** The production Supabase, Render and Netlify configuration was not changed.

## 1. Isolated database infrastructure — previously BLOCKED, now available

| Component | How obtained | Version / hash |
|---|---|---|
| PostgreSQL | preinstalled in this environment | 16.15 |
| PostgREST | official GitHub release `postgrest-v12.2.3-linux-static-x64.tar.xz` | 12.2.3, sha256 (first 16 hex) `870a77f49508479b` |
| Auth | local stand-in in `tests/local_db/stack.py` (JWT ES256/JWKS, admin users, password grant, signup, recover, logout) | — |
| Schema | every repository migration in order (`stack.MIGRATIONS`), plus a Supabase-like prelude (roles `anon`, `authenticated`, `service_role`, auth schema, default grants) | — |

Limits:
- The Auth stand-in is not Supabase GoTrue.
- PostgREST 12.2.3 may differ from the hosted version.
- The hosted project's actual policies can drift from the repository's SQL.

A pass here shows that **the repository's SQL and the application code** enforce isolation. It is not proof about the hosted project.

## 2. Results (commands run from `backend/`)

| Suite | Command | Result | Previously |
|---|---|---|---|
| Local DB: access control, server-controlled results, features, email, migrations | `POSTGREST_BIN=<path> pytest tests/local_db` | **82 passed** | 82 skipped |
| RLS matrix and anonymous-access checks | `POSTGREST_BIN=<path> python scripts/run_rls_matrix_local.py` | **45 passed**: 24 RLS matrix + 3 checks of the test's own safety guard + 18 anonymous | 22 + 18 skipped (the guard checks always ran) |

What the RLS matrix covers:
- A clinician reads, updates and deletes only their own patients; child tables are hidden.
- A clinician cannot insert child rows for another clinician's patient.
- An unrelated user sees no patients; anonymous requests get nothing on 14 tables.
- A user cannot escalate their own role or read other profiles.
- An unrelated user cannot write the consent flag.
- **New:** a user cannot create a clinician profile for themselves, and a patient-role user cannot read any patient record that is not theirs.

The anonymous checks cover 17 tables plus the caregiver RPC.

The local-DB suite covers, among other things:
- every patient route is covered for access;
- nobody else reads or changes a record; lists show only your own;
- approvals and acknowledgements cannot be forged;
- access cannot be reassigned;
- the audit log cannot be edited or removed;
- patients cannot change results or decisions; protected rows cannot be created or deleted directly;
- only clinicians decide on their own patients' actions;
- export is restricted and rate-limited;
- tokens from another issuer or key, and expired tokens, are refused;
- the hardening migration can be rerun, rolled back and reapplied.

## 3. Defect found in the RLS matrix itself
The matrix fixture had been written before the access hardening. It let a user insert their own **clinician** profile, and that is exactly what policy `profiles_insert_own` now forbids (`role <> 'clinician'`), so the fixture failed with an RLS error. The fixture now creates clinicians the way the server does (service role after the invite check), and the refusal is asserted as its own test. It had also not included the `conditions.disease_id` NOT NULL column. Both were test-fixture defects, not application defects.

## 4. Application security checks (offline suites, all passing in the full run)
- **JWT:** ES256 and JWKS only; HS256 algorithm confusion rejected; bad and expired tokens rejected.
- **Sessions:** server-side logout ends the session at once; an optional active-session check; fails closed if the auth server is down (unless recently confirmed).
- **Accounts:** clinician sign-up needs an invite code in production; sign-up errors do not leak backend text; an orphan auth user is removed if profile creation fails; no-cache and no-sniff headers; password reset answers identically for any address; reset requires a fresh recovery session and ends sessions.
- **CORS:** credentials are never combined with a wildcard origin.
- **Rate limits:** on auth, workflow and chat.
- **Secret scan:** `tests/test_scan_secrets.py` passes, and the staged diff was grepped for key patterns at every commit.

## 5. Not covered here (BLOCKED or NOT TESTED)
- The hosted Supabase project's live policies. They need the separate test project's credentials (`rtzpezgkjzsrsouihkhf`) and network access to Supabase, which this environment does not have. Run `pytest tests/rls_live` with the variables listed in that file.
- Supabase Storage: the application does not use it.
- Banned users. A ban is enforced by Supabase Auth itself, so it cannot be exercised with the stand-in.
- Email delivery (no SMTP).
- Penetration testing.
