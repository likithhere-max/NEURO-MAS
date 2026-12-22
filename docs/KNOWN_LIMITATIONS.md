# KNOWN_LIMITATIONS.md

## Clinical (applies to everything)
- **Not clinically validated.** All testing used synthetic or fictional data. No clinician, pharmacist or ethics review has happened (`CLINICAL_VALIDATION_PLAN.md`: draft, not started). The system must be presented as a research prototype of decision support, not for diagnosis, triage or prescribing, and only with fictional or consenting demo users.
- Features that need clinician validation before any real-patient use:
  - emergency text rules and escalation thresholds;
  - risk stratification and its provisional thresholds (`METRIC_*` settings are conventions, not clinical standards);
  - the diagnosis support model and knowledge retrieval ranking;
  - medication safety checks (interactions, dose reference);
  - longitudinal change classification and medication-response analysis;
  - report reading (OCR);
  - every patient-facing wording, including chat replies.
- The two shipped demo models were evaluated only technically, on held-out subjects of one dataset.

## Functional
- **Without AI consent the app is weaker, and says so:** symptoms are read by a phrase list, conditions found by matching words, text and chat answers are fixed sentences, and no second AI check runs. Emergency checks are the same.
- Consent is enforced by the application. A clinician using the database API directly could forge a consent record until `migration_phase13_consent_guard.sql` is applied.
- **No outbound alerts.** `NOTIFICATION_CHANNEL` is `none`: emergency escalations and clinician alerts appear inside the app only. No e-mail or SMS reaches anyone. SMTP delivery exists in code and tests but is not configured.
- `patient_copilot_agent` was removed from the agent registry on 22 Dec 2026 (never scheduled, no tests, output not verified): `release/COPILOT_DECISION.md`.
- Knowledge retrieval needs Gemini embeddings plus production's `match_knowledge_chunks`. If either fails, it falls back to keyword matching (lower quality, still works). The function's definition is not in the repository, and its search path is mutable.
- Workflows written by the October backend can stay in state `persisting`. They remain readable; nothing repairs them automatically.
- Free Render plan: the instance sleeps after about 15 minutes; the first request after that takes 30 to 60 s.
- Render runs in Oregon and Supabase in Mumbai: every database call crosses the Pacific (adds latency per request; not measured).
- Rate limits are kept in memory: correct for one instance; they reset when the instance restarts.
- Clinician verification is one shared invite code, with no per-person check or approval.
- Leaked-password protection (HaveIBeenPwned check) needs the Supabase Pro plan; on the free plan it stays off.
- Supabase's built-in e-mail sender is rate-limited and meant for testing; real use needs custom SMTP.

## Verification gaps (not failures: things never executed)
- Real `supabase db dump` backup and restore from it; restore into a fresh project.
- (Rollbacks on real Supabase: now DONE, 2026-12-22, test project.)
- Real sign-in, refresh, sign-out and Storage through the Supabase API (scripts ready).
- First Docker build on Render; a real Netlify deploy of this build; the site in a real browser against the deployed API.
- `live_validation.py` against production.
- Memory: about 225 MB peak locally with all models loaded; not measured inside the container on Render (free plan limit 512 MB).
- No load or performance test.
