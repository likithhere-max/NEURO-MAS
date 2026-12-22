# Exhibition release: status on 22 Dec 2026, 19:10 IST

**The live site still runs the old version `c768b9f`. The release `14fa6dd` is approved and tested, but not pushed.** GitHub, Render and the PC's repository all confirm this. Until it is pushed, production sends masked patient text to Gemini without consent.

| # | Item | Status |
|---|---|---|
| 1 | Production commit | `c768b9f` (Render live, website built from `6d1c8b2`) |
| 2 | Released commit | none yet. Approved: `14fa6dd`, one commit on top of `c768b9f` |
| 3 | Research branch | intact, local only, `ced96c6`; exhibition work on `release/exhibition-2026-12-23` (`cc10821`) |
| 4 | Render settings (7) | DONE: saved. They take effect with the next deploy, not before |
| 5 | Push, backend deploy, website deploy | BLOCKED: `PUSH_RELEASE.ps1` has not run through on the owner's PC; this session may not push |
| 6 | Hosted smoke test, consent and withdrawal on the live site | NOT TESTED: waits for 5 |
| 7 | Live Gemini evaluation | BLOCKED: no development key, API host refused here |
| 8 | Database | DONE (read only): healthy, row-level security on every table, consent columns present, no migration needed. Phase 13 guard tested locally only, not applied |
| 9 | Backup | today 12:29, verified; the owner accepted it for this release |
| 10 | Offline demo on the new code | DONE on Linux: 12/12 steps, all pages on desktop and phone. NOT TESTED on the owner's Windows laptop |
| 11 | Clinician review | not done; the owner accepted showing it as an unreviewed prototype with invented patients |

## Tests on the released code (`cc10821`; `14fa6dd` is the same without internal reports)
Backend 1,947 passed, 0 failed, 49 skipped · database rules 45 passed · frontend 122/122 · end to end 12/12 and 7/7 · browser 22/22 · build OK.

## Found and fixed in this sprint
1. The runbook said deploys are manual. Render deploys on every push.
2. The hosted server sleeps after 15 minutes, and the first sign-in looked frozen: added a "server is starting" notice and `KEEP_AWAKE.bat`.
3. Trend text showed code (`['gait_speed_m_s']`) to every patient without consent.
4. The profile page scrolled sideways on a phone.
5. The chat listed one source twice with the same name.
6. The offline demo did not follow the consent rule and said consent cannot be recorded.

## The seven agents (run for real on the demo server: `demo/verify_agents.py`)
| Agent | Status | What ran |
|---|---|---|
| Data Collection | DONE | phrase list; Gemini reading not tested here |
| Diagnosis | DONE | word search and knowledge base; embeddings not tested here |
| Monitoring | DONE | statistics |
| Treatment | DONE | rule table |
| Notifier | DONE, in-app only | e-mail and SMS are switched off |
| Orchestrator | DONE | nine internal agents (one skipped: no signal data) |
| Chat | DONE | fixed text; Gemini chat not tested here |
Both scikit-learn models loaded and gave a prediction. They are research demos and touch no patient result. Production logs of today show that Gemini text and embedding calls work on the old version, with some 503 answers that were retried.
