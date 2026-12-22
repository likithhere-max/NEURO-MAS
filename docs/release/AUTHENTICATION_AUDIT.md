# Authentication audit

Date 22 Dec 2026. Evidence from tests that ran in the full suite (offline; mocked Supabase Auth responses) and on the disposable local stack (real API + real database + Auth stand-in). Hosted Supabase Auth was not exercised.

| Area | Behaviour | Evidence | Kind |
|---|---|---|---|
| Login | `POST /auth/login` → Supabase password grant; a user with no profile gets a clean 403, not a 500 | test_security, browser journey "login with a real API and database" | mocked + local stack |
| Logout | server-side sign-out; the token stops working at once; reports honestly if the server session could not be ended | test_session_revocation (`test_logout_ends_the_session…`, `…reports_honestly…`) | mocked |
| Stale data after logout | no patient data visible and no token in sessionStorage after sign-out | browser journey (2 checks) | local stack |
| Token validation | ES256 via JWKS; HS256 algorithm confusion rejected; wrong issuer or key rejected; expired token → 401 | test_auth_jwt; local_db test_features `test_tokens_from_another_issuer_or_key_are_refused`, expired-token parametrised test | mocked + local stack |
| Revoked sessions | optional active-session check; a signed-out session is refused; auth server down → fail closed unless recently confirmed | test_session_revocation | mocked |
| Refresh tokens | not used by the frontend (token held in memory and sessionStorage; re-login on expiry) | code reading (`frontend/lib/api.ts`) | static |
| Sign-up | patient sign-up never needs an invite; clinician sign-up needs a matching invite code in production; owner setting `ALLOW_UNVERIFIED_EMAIL_SIGNUP` allows unverified **patient** sign-up only and does not open clinician sign-up | test_security, test_deployment_hardening | mocked |
| Unverified email | default requires confirmation and issues no token; a project with confirmation disabled is refused in production unless the owner setting is on | test_deployment_hardening | mocked |
| Password reset | same answer for any address; requires a fresh recovery session; ends existing sessions; change needs the current password | test_passwords | mocked |
| Role escalation | a user cannot create a clinician profile or change their own role | RLS matrix (new + existing) | local stack |
| Clinician approval of actions | only a clinician, only for their own patients, only pending actions | test_security, local_db test_server_controlled | mocked + local stack |
| Banned users | enforced by Supabase Auth; 3 test accounts in production are banned until 2999 (done earlier, not touched now) | not testable with the stand-in | NOT TESTED here |
| Rate limiting | auth, workflow and chat endpoints | test_security `test_auth_endpoints_are_rate_limited` | mocked |
| Clinician account in production | owner-side task (needs an invite code and a real person) | — | BLOCKED (owner) |

Findings: no new authentication defect was found today. The only change was test-side (RLS fixture, SECURITY_AND_RLS_REPORT.md §3).
