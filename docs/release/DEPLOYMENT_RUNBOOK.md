# Deployment runbook (NOT AUTHORISED: for the owner, after approval)

> **Carried out on 22 Dec 2026, 21:01 IST, with the owner's authorisation:** settings saved on Render without a deploy; one fast-forward push to `phase2/advanced-ml-hardening`; Render and Netlify built it by themselves. **Every push to that branch deploys.** Settings of this release: `AI_PROCESSING_ENABLED=true`, `PROTOTYPE_FICTIONAL_DATA_ONLY=true`, `REQUIRE_PATIENT_CONSENT=false`, `SYMPTOM_READER_FALLBACK=true`, `AI_OUTPUT_VERIFICATION_ENABLED=true`, `AI_RECOVERY_ENABLED=true`, `AI_SYNTHESIS_ENABLED=true`, `AGENT_AI_SUMMARIES_ENABLED=false`, `EXTERNAL_PROCESSING_MODE=redacted`, `KB_INCLUDE_PROPOSALS=false`.

Nothing here has been executed. Every step that reaches GitHub, Render, Netlify or Supabase is the owner's.

## 0. Before anything
1. Review `research/gap-verification-2026-12-22` (everything after `4074c5b`, which is itself not deployed).
2. Clinician sign-off where required (CLINICIAN_REVIEW_PACKAGE.md): at least the emergency rules, the check severities, the fixed patient text (WF-TEMPLATE) and the consent wording (WF-CONSENT).
3. The live Gemini evaluation (LIVE_EVALUATION.md), because consenting patients will get AI-written text.
4. A fresh production backup, as on 22 Dec.

## 1. Database
**No migration is required.** The consent columns exist since the phase 2 privacy migration. If they were missing, consent reads as "unavailable" and nothing is sent.
Optional and separate: `migration_phase13_consent_guard.sql` (PRIVACY_AND_CONSENT_AUDIT.md §1). Tested on a disposable local database only. Try it on the test project first.

## 2. Backend settings (Render, service `neuro-mas-api`)

| Variable | Exact value | Note |
|---|---|---|
| `REQUIRE_PATIENT_CONSENT` | `true` | the new server refuses to start in production with `false` |
| `SYMPTOM_READER_FALLBACK` | `true` | **set both together, never the first alone** |
| `AI_CONSENT_VALID_FROM` | the release time with zone, e.g. `2026-12-23T10:00:00+05:30` | consent recorded under the old wording is asked again. Set it once; do not move it later without a reason |
| `EXTERNAL_PROCESSING_MODE` | `redacted` | the AI check refuses anything else |
| `AI_OUTPUT_VERIFICATION_ENABLED` | `true` | `false` = no second check, so fixed text for everyone |
| `AI_VERIFIER_TIMEOUT_S` | `20` | |
| `KB_INCLUDE_PROPOSALS` | `false` | must stay false |

No new secret. `render.yaml` on this branch holds the same values, except the timeout (20 is the default) and `AI_CONSENT_VALID_FROM`, which is entered by hand.

**Order**
1. In Render, add or change these variables in one edit and choose the option that saves **without** deploying.
2. If `REQUIRE_PATIENT_CONSENT` already exists with `false`, change it. Otherwise the new version will not start.
3. **Pushing deploys.** The live Render service has auto-deploy on for every commit to `phase2/advanced-ml-hardening` (checked 22 Dec 2026; an earlier version of this runbook wrongly said deploys are manual). Netlify may build from the same push.
4. Fast-forward the deploy branch to the approved release commit and push. Wait for `/health`.
5. Only then deploy the website (§3).

**If the first two variables reach the running version `c768b9f` before the new code:** by reading its code, it already understands both. It would stop sending text for patients whose consent flag is not true, and use the built-in reader. That is stricter than today and safe. It would not check who recorded the consent, re-read it before sending, or show the fixed template.

## 3. Website (Netlify `nuromass`)
Build with `NEXT_PUBLIC_API_BASE_URL=https://neuro-mas-api.onrender.com/api/v1`, then deploy.

| In between | What happens |
|---|---|
| New backend, old website | nobody can record consent (the old card does not send the text version, so the server refuses); withdrawing works |
| Old backend, new website | the card says the consent text is missing and offers no way to agree |

Neither sends text without consent under the new policy, but the second still runs the **old backend's** policy. So: backend first.

## 4. Checks after deployment (fictional LIVETEST accounts only)
1. Sign in as `livetest-dijsgm-a@example.com`. The profile page shows the six uses and "no consent" or "no longer counts".
2. Run a symptom assessment. It says AI processing is off, "Rule checks: completed", "AI verification was not completed", and shows "Unreviewed result".
3. Ask a chat question: a fixed answer from the record.
4. Emergency wording ("fever of 40, neck too stiff to bend"): urgent banner, escalation, and the template opens with the emergency message.
5. Agree on the profile page as the patient. A new assessment says "AI review completed", or shows the fixed text with the reason.
6. Withdraw. The next assessment is as in step 2, and the Render log shows no Gemini call for it.
7. Patient B is not visible from account A. After signing out no data is visible.
8. Render logs contain no patient text.

## 5. Stop and roll back if
- the health check fails or assessments return a 5xx;
- an emergency is not escalated;
- a Gemini call appears for a patient without consent;
- "AI review completed" is shown for a patient without consent;
- another account's data is visible.

See ROLLBACK_RUNBOOK.md.
