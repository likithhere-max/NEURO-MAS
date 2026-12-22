# Final release status

**22 Dec 2026, 21:35 IST. Interim: the signed-in hosted tests and the demo recording are open.**
Statuses: DONE · PARTIAL · BLOCKED · NOT TESTED. "Tested locally" means a throw-away stack on one machine; "hosted" means the live website.

| Item | Status | Evidence |
|---|---|---|
| Release commit | DONE | `a606f3cb365375292d885defd7103c0fc89dc450` on `phase2/advanced-ml-hardening`, one fast-forward commit on `c768b9f`. Same code as the tested commit `0a8e21e`, without internal reports |
| Full local check of `0a8e21e` | DONE | 2,031 backend tests passed, 0 failed, 49 skipped; RLS matrix, API end to end, type check, frontend tests, browser journey 34/34, build: all exit 0 |
| Render | DONE | live 21:03:36 IST; `/version` returns the commit; `/ready` says ready |
| Netlify | DONE | published 21:02 IST from the same commit |
| Hosted, not signed in | DONE | notice shown; AI settings correct; four private addresses answer 401; API reference is off; database reachable |
| Hosted, signed in (assessment, chat, monitoring, emergency, all pages) | NOT TESTED | the owner's sign-in was refused ("Email or password is incorrect"); waits for a sign-in |
| Live Gemini review and explanation | NOT TESTED | same |
| Master switch off | tested locally | zero requests reached the stand-in AI service; not yet switched on the hosted server |
| Systematic Gemini evaluation | BLOCKED | no development key; API host blocked from the development environment |
| Database | DONE | no migration, no manual change to production records |
| Demo video | PARTIAL | recorder, narration, graphics, music and editing rehearsed on a local stack; the real footage waits for the sign-in |

## The 49 skipped tests
42 are the row-level-security and anonymous-access tests, which run and pass in their own step. 4 need live services, 3 need PyTorch. None was switched off in this release.

## Rollback
Render: redeploy `c768b9f`. Netlify: publish the previous deploy. No database step. `c768b9f` does not know the new switches: with `REQUIRE_PATIENT_CONSENT=false` it sends text by default, as it did before. To stop AI in either version set `EXTERNAL_PROCESSING_MODE=disabled`.

## Not claimed
Clinical validation, diagnostic accuracy, regulatory compliance, approval by any clinician, complete emergency detection.
