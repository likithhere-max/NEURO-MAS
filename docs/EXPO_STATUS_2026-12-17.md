# NeuroCare AI: Expo readiness, 17 December 2026

## Where it stands
The offline Expo demo works end to end on a test machine. **It has not been run on your Windows laptop.**
Nothing was deployed, pushed, merged or changed on Supabase, Render or GitHub. Phase 0 (security) is **still open**.

## Do these yourself (in this order)
1. Run `SETUP_DEMO.bat` (internet, once), then `START_DEMO.bat`. Practise with `docs/EXPO_DEMO_SCRIPT.md`.
2. After exams, close Phase 0: see "Needs your approval".

## Completed
- One-command offline demo with invented patients, a permanent DEMO MODE bar and one-click sign-in.
- Agent pipeline view with real statuses and times, plus a labelled slow replay.
- Result screen: candidate conditions, medication safety, risk and trend, proposed next steps.
- Built-in symptom reader so an assessment still runs without a language model (off by default).
- Patient screens use plainer wording; patients no longer see "Add patient".
- Chat says whether the language model is switched off or unreachable.
- Fixed: `wordfreq` was missing from `backend/requirements.lock.txt`, so a clean install from it could not start.
- Fixed: a test-data name clash and outdated selectors in the browser test.

## Testing evidence (test machine, Linux)
| Check | Passed | Failed | Skipped |
|---|---|---|---|
| Backend tests, including 37 on a local real database | 1304 | 0 | 47 |
| Web unit tests | 90 | 0 | 0 |
| Type check and production build | pass | | |
| Browser click-through on a local real database with access rules | 40 | 0 | 0 |
| Expo demo walkthrough | 9 | 0 | 0 |

The 47 skipped backend tests: 44 need a live Supabase or Gemini setup (including the live access-rule tests), 3 need
the optional `torch` library.
**Not tested:** the live site, live database rules, live Gemini calls, real email, Windows.

## Feature status
1 works (tested locally) · 2 partly · 3 screen only · 4 stand-in · 5 broken · 6 not built

| Feature | Class | Note |
|---|---|---|
| Sign-in, register, password change and reset | 1 locally, 2 live | Live project has email confirmation switched off |
| Patient records, medicines, allergies, history | 1 | |
| Patient data separation and clinician permissions | 1 locally | Live database rules not verified |
| Symptom assessment | 1 | With rules and the built-in reader |
| Symptom reading and wording by Gemini | 2 | Code and tests exist; no live call made this week |
| Orchestrator and agent execution | 1 | |
| Neuro-diagnostic matching | 2 | 16 curated conditions, symptom overlap, clinician review pending |
| Drug interaction and allergy check | 2 | 5 interaction rules; no licensed database |
| Monitoring and trends | 1 | On entered readings; no wearable connection |
| Signal analysis | 2 | Threshold checks only; skipped when there is no data |
| Care plan (treatment) | 2 | Proposes monitoring steps for approval; recommends no treatment |
| Notifier (email or SMS) | 6 | No channel connected; alerts show in the app only |
| Patient chat | 2 | Without Gemini it only returns stored facts |
| Knowledge search (RAG) | 2 | Keyword search tested; meaning-based search needs Gemini |
| Emergency warning | 1 | Fixed English phrases; missed phrases are possible |
| Report upload (OCR) | 1 | Synthetic scan; needs Tesseract installed |
| ML Lab and research models | 2 | Research only; not clinically validated |
| Caregiver sharing | 1 locally, 5 live | Live database is missing its tables |
| Demo mode database and sign-in | 4 | Labelled on screen |

A crawl of the sidebar and patient pages found no page errors. Not every button was clicked.

## Needs your approval (nothing done)
| Change | Why | Risk |
|---|---|---|
| Ban or reset the three test accounts | Their password is public on GitHub `main` | Scripts that use them stop working |
| Set `ENVIRONMENT=production`, a new clinician invite code and `CORS_ORIGINS` on Render | Stop unwanted clinician sign-up and other websites calling the API | A wrong value can stop the server |
| Turn on email confirmation in Supabase (new finding today) | Anyone can register with an address they do not own | Needs working email, or new sign-ups stall |
| Apply the missing database migrations, after a backup | `caregiver_links`, `notifications`, `notification_preferences` are absent live | Changes the production database |
| Copy backups to another device | Everything is on one laptop | None |
| Merge the password cleanup into `main`; rotate keys | Public and shared secrets | Deployed settings must be updated together |
| Push and deploy this work | The live site does not have it | Test on a preview first |

Step-by-step instructions for the first items are in the Phase 0 audit of 17 December.

## Known limitations
- Demo mode imitates access rules; it does not test them. Caregiver features are not available in it.
- No language model in the demo. The built-in reader knows a limited list of phrases.
- Match scores and risk levels are rules of thumb, not probabilities or validated scores.
- The knowledge base has not been reviewed by a clinician.
- Demo data resets when the server stops.
- The work on your laptop is still not committed to git.

## Plan to 23 December
1. **18 Dec:** run the demo on your laptop and report anything that fails.
2. **19 to 20 Dec:** Phase 0 items (about an hour of your time).
3. **21 Dec:** commit the work, rehearse twice, take backup screenshots.
4. **22 Dec:** freeze. Only fix things that break the demo.

## Later
Clinician review of the knowledge base; a licensed interaction database; live database access tests; a real
notification channel; consent screen; validation on real data with a clinician's guidance.
