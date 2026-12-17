# Security actions only the project owner can do

Status: **none has been done or verified.** Tick a line only after doing it. Never put a key or password in chat, an
issue, a commit, a screenshot or a report.

## What was found (2026-12-12)
* One password, shared by the test accounts, is written into old commits (`9ae34605`, `e7a10307`, 7 files under
  `scripts/`). The repository is public: treat that password as known. It is not in any current tracked file.
* Test accounts named there: `apitest@example.com`, `neuromas.test.user@example.com`,
  `neuromas.test.user2@example.com`. Whether they still exist in Supabase has not been checked.
* Your local `backend/.env` already uses the new key types (publishable, secret, Google auth key). Only the type was
  read, never the value. No current server key is in a tracked file or the frontend settings. No key pattern was found
  in Git history. An earlier version of this file said your keys might be old types; that is not the case.
* Not known: whether the old Supabase `anon` / `service_role` keys are still switched on in the project.

## 1. Test accounts (do first)
Delete all three test accounts in Supabase > Authentication > Users. They use `example.com`, which receives no mail.
Deleting one removes its profile; patients it was clinician for stay but lose that clinician. If you need one of those
records, first reassign the patient, or set a new long password instead of deleting.
- [ ] Test accounts deleted or given new passwords
- [ ] No other account or service of yours uses the old password
- [ ] Signing in with the old password fails
- Keep your own account and any account you recognise. Delete nothing you cannot identify without checking it first.

## 2. Supabase
- [ ] Settings > API Keys > Legacy API keys: **deactivate** `anon` and `service_role` if still active
      (creating new keys does not switch the old ones off), then revoke the legacy JWT secret.
      https://supabase.com/docs/guides/security/rotate-leaked-api-keys
- [ ] Before revoking: Settings > JWT Keys shows an **ES256** signing key (`check_live.py` also checks this)
- [ ] If anyone else has seen your current secret key: create a new one, put it in `backend/.env` and Render, verify,
      then delete the old one
- [ ] `python scripts/check_live.py` in `backend` shows all PASS

## 3. Gemini
Replace the key if it may have been shared (the earlier project audit asked for this).
- [ ] Google AI Studio > API keys: create a new key restricted to the Gemini API
- [ ] Put it in `backend/.env` and Render as `GEMINI_API_KEY`
- [ ] `python scripts/check_live.py --gemini` shows PASS
- [ ] Delete the old key and check the usage page for requests you do not recognise

## 4. Turn on password reset
- [ ] Supabase > Authentication > URL Configuration > Redirect URLs: add `<your site>/reset-password`
      (and `http://localhost:3000/reset-password` for local work)
- [ ] Set `FRONTEND_URL` on Render and in `backend/.env`
- [ ] Set up your own SMTP under Supabase > Authentication (the built-in sender is very limited)
- [ ] Request a reset for your own account, set a new password, sign in (not yet tested against a real project)

## 5. Nothing secret gets committed
- [ ] `git status` shows no `.env` file
- [ ] `python scripts/scan_secrets.py` shows no new findings (the 8 old ones stay unless history is rewritten)
- Rewriting history is optional, needs your approval and does not replace changing the password.

## Covered by engineering
Server-only secret key; offline row-level security checks; password change needs the current password; reset needs a
fresh e-mail-link session; upload limits; rate limits; no exception text in logs; no wildcard CORS; security headers;
`pip-audit` and `npm audit` clean on 2026-12-12. Not done: penetration test, live access-rule test, review of hosting
settings. A stolen sign-in token stays valid until it expires, even after a password change.
