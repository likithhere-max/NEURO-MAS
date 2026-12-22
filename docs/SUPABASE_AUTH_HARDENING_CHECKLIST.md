# SUPABASE_AUTH_HARDENING_CHECKLIST.md: production project `neuro-mas` (`cnopzywbjkhkcgqyunpu`)

Prepared 2026-12-22. **Nothing here has been changed.** Every item is a production settings change (⛔ your approval and your hands).
Before each change: open Dashboard > project **neuro-mas** and check that the address bar shows `cnopzywbjkhkcgqyunpu`. The test project is `rtzpezgkjzsrsouihkhf`.
Record each change in the table at the end (time, who, old value, new value).

## 1. Remove the publicly known test accounts (do first)
Finding preserved in `docs/evidence/production_findings_2026-12-21.md`: all three exist, none banned.
1. Authentication > Users > search `apitest@example.com` > row menu > **Delete user**. Repeat for `neuromas.test.user@example.com` and `neuromas.test.user2@example.com`.
   - Deleting removes the profile row (cascade). Before deleting, check in Table Editor > `patients` whether any patient has `user_id` or `clinician_id` equal to one of these accounts. If so, note it: that patient row stays, but loses its owner or clinician. All three are test accounts with `example.com` addresses.
   - Alternative if you must keep a row: set a new long random password instead (Users > row menu), and don't store it anywhere shared.
2. Check (read-only; needs approval to run on production): the query in `DATABASE_MIGRATION_RUNBOOK.md` §1 returns **0 rows**.
3. Optional: try signing in to one of them with the old password from your own copy of the old commit. It must fail. Do not paste that password anywhere.

## 2. Email confirmation
Authentication > **Sign In / Providers** > **Email** > **Confirm email: ON** > Save.
- Why it matters for this app: in production the backend refuses a sign-up that returns a session without confirmation (it deletes the new account and answers 503). With this OFF, sign-up is broken; with it ON, sign-up works and requires the mailbox.
- Check: sign up with a new fictional address you control. The API must answer 202 with `confirmation_required`, and a confirmation mail must arrive.
- Mail sending: Supabase's built-in mail service is rate-limited and meant for testing. For a review day with a few accounts it is enough; for real users configure custom SMTP (Authentication > Emails > SMTP settings).

## 3. Password rules
Authentication > Sign In / Providers > Email:
- **Minimum password length: 8** (matches the API's own rule, `backend/app/schemas/api.py`: min 8, max 128). Without it, someone signing up directly against Supabase with the public key could use a shorter password. Do not set it higher than 8 unless the API rule is raised at the same time, or API sign-ups with 8 to 11 characters would fail with an unclear error.
- Password requirements (character classes): optional. Same caution: keep it consistent with what the sign-up form tells users.
- **Leaked-password protection: needs the Pro plan.** Supabase's documentation states it "is available on the Pro Plan and above" (supabase.com/docs/guides/auth/password-security). This project appears to be on the free plan (no automatic backups). On free: the advisor warning stays, and that is an accepted limitation recorded in `KNOWN_LIMITATIONS.md`. On Pro: Authentication > Sign In / Providers > Email > "Prevent use of leaked passwords" ON.

## 4. URL configuration
Authentication > **URL Configuration** (`/dashboard/project/cnopzywbjkhkcgqyunpu/auth/url-configuration`):
- **Site URL:** `https://nuromass.netlify.app` (sign-up confirmation links land here; the app sends no other redirect for sign-up).
- **Redirect URLs:** add exactly `https://nuromass.netlify.app/reset-password` (the only redirect the backend sends: `backend/app/api/routes/auth.py`, `FRONTEND_URL + "/reset-password"`). Supabase recommends exact paths in production rather than `/**`.
- Remove `http://localhost:*` entries from production if present. Keep them only on the test project.
- Check: request a password reset for a fictional account; the mail link must open `https://nuromass.netlify.app/reset-password`.

## 5. Things to look at, not necessarily change
- Authentication > **Sign In / Providers**: only Email should be enabled (the app has no social login). Turn off anything else that is on and unused.
- **Allow new users to sign up**: must stay ON (patients register themselves). The clinician restriction is in the API (invite code) and, after Stage 1, in the database.
- **Rate limits** (Authentication > Rate Limits): defaults are acceptable; the API adds its own limit of 10 auth requests per minute per client.
- **API keys** (Project Settings > API Keys): if the legacy `anon` and `service_role` keys are still enabled and Render uses only the new `sb_publishable_` / `sb_secret_` keys, disabling the legacy keys is a credential change: ⛔ separately, after go-live, once Render is confirmed working.
- Security Advisor (Advisors > Security) after all changes: expected remaining warnings are `match_knowledge_chunks` search path, `vector` in public, and (on free plan) leaked-password protection.

## 6. After the changes
- [ ] Test-account query returns 0 rows.
- [ ] A fresh fictional sign-up gets a confirmation mail; signing in before confirming fails with "email not confirmed".
- [ ] Password reset link opens `/reset-password` on the Netlify site.
- [ ] Advisor shows only the expected warnings.

| Time (IST) | Item | Old value | New value | By |
|---|---|---|---|---|
| | | | | |
