# Production findings (read-only), preserved

Project `neuro-mas` (`cnopzywbjkhkcgqyunpu`). Nothing was changed by any of these checks.

## 1. Publicly exposed test accounts: query approved by the owner 2026-12-21 23:54 IST, run once, read-only
Query (returns status fields only):
```sql
select u.email, u.banned_until is not null as banned, u.last_sign_in_at::date as last_sign_in, p.role
from auth.users u left join public.profiles p on p.id = u.id
where u.email in ('apitest@example.com','neuromas.test.user@example.com','neuromas.test.user2@example.com')
order by 1;
```
Result, copied from the tool output:

| email | banned | last_sign_in | role |
|---|---|---|---|
| apitest@example.com | false | 2026-09-09 | patient |
| neuromas.test.user@example.com | false | 2026-08-23 | patient |
| neuromas.test.user2@example.com | false | 2026-08-23 | (no profile row) |

**3 of 3 accounts remain. None is banned.** They share one password that is in commits `9ae34605` and `e7a10307` of the public repository. Status: OPEN; fix in `SUPABASE_AUTH_HARDENING_CHECKLIST.md` §1. Not deleted or modified, by instruction.

## 2. Supabase security advisors (2026-12-21, read-only)
- `function_search_path_mutable`: `public.match_knowledge_chunks` (so the function exists on production; definition not captured).
- `extension_in_public`: `vector`.
- `auth_leaked_password_protection`: disabled (Pro-plan feature).

## 3. Render and Netlify (2026-12-21, read-only)
- Render `neuro-mas-api` (`srv-dbdskfrncjis73dca9f0`): live deploy `329b31c` (2026-10-23), branch `phase2/advanced-ml-hardening`, `autoDeploy: yes`, trigger `commit`; blueprint `nuromassbend` (`exs-dbdsjji9lscs73akohe0`) `autoSync: true` on the same branch; region Oregon; plan free; health check `/health`. Variable names present: `CLINICIAN_INVITE_CODE, CORS_ORIGINS, ENVIRONMENT, GEMINI_API_KEY, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, SUPABASE_URL, TRUSTED_PROXY_COUNT`.
- Netlify `nuromass` (`2bcdd608-c6f6-47e1-b4b3-b828fabcc611`): Git-linked, production branch `phase2/advanced-ml-hardening`, current deploy ready, no password protection.
