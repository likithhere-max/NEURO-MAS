# NeuroCare AI: Expo final status

Last updated: 17 December 2026, about 16:30 IST. Target: release candidate on 23 December.

## 1. Where it stands
- **Windows validation is NOT complete.** The one-click test was started on your laptop at 15:57 and stopped during
  package download because its window was closed. No Windows step has passed or failed yet.
- The demo works on a Linux test machine with the final code.
- Your work is now backed up and committed locally. Nothing was pushed, merged or deployed, and nothing on
  Supabase, Render or GitHub was changed.
- Phase 0 (security) is **still open**.

**Your next action (about 15 minutes, on good internet):** open
`Downloads\neuro-mas-ai-always-on\neuro-mas`, double-click `VALIDATE_WINDOWS.bat`, leave the black window open
(minimising is fine) until it says `FINISHED`.

## 2. Completed
- Offline demo mode with invented patients, a permanent DEMO MODE bar and one-click sign-in.
- Agent pipeline view, result screen, medication safety, risk and trend, proposed next steps, clinician approval.
- `SETUP_DEMO.bat`, `START_DEMO.bat` and `VALIDATE_WINDOWS.bat`.
- Clicked through 24 patient and 41 clinician screens: no page errors. Buttons on the demo path are exercised by the
  walkthrough and browser tests; not every other button was pressed.

## 3. Changed today
**Windows fixes (found by reading the code, still to be proven on Windows)**
- Data files are now read as UTF-8. Windows would otherwise use a different encoding.
- The demo uses `127.0.0.1` instead of `localhost`.
- The web app is rebuilt only when something changed, so repeat starts are faster.
- The test window now shows progress every 30 seconds.

**Screens**
- Monitoring chart: the trend line no longer runs off the top; labels show real readings only; a forecast is not
  drawn when it did no better than "no change" on past readings.
- A patient's menu no longer shows research screens.
- A patient with one record goes straight to it from the menu.
- Added a browser tab icon; the demo bar no longer covers the sidebar note.

## 4. Test results (Linux test machine, final code)
| Check | Passed | Failed | Skipped |
|---|---|---|---|
| Backend tests | 1267 | 0 | 84 |
| Local real database tests (part of the 84 above, run separately) | 37 | 0 | 0 |
| Web unit tests | 90 | 0 | 0 |
| Type check and production build | pass | 0 | |
| Browser tests on a local real database with access rules | 40 | 0 | 0 |
| Demo walkthrough | 9 | 0 | 0 |

The other 47 skipped tests need a live Supabase or Gemini setup (44) or the `torch` library (3).

Speed on the test machine (2 processor threads): demo ready in 6 to 15 s after the build, sign-in under 10 ms,
assessment typically under 50 ms, about 380 MB of memory for the demo servers.

**Not tested:** Windows, the live site, live database rules, live Gemini calls, real email.

## 5. Windows validation status
| Step | Status |
|---|---|
| Files copied to the laptop and checked | done |
| `VALIDATE_WINDOWS.bat` | started, stopped during download, **not passed** |
| `SETUP_DEMO.bat`, `START_DEMO.bat` by double-click | not tested |
| Demo in your own browser | not tested |

What the laptop reported: Windows 11, 16 processor threads, 32 GB, Node 24.15, project environment on Python 3.13.1.

## 6. Remaining blockers
1. Windows test has not finished.
2. The download on your laptop is slow. Set up the demo before the Expo, not at the venue. After setup the demo
   needs no internet.

## 7. Actions that need your approval (nothing done)
| Change | Why |
|---|---|
| Ban or reset the three test accounts | Their password is public on GitHub `main` |
| Set `ENVIRONMENT=production`, a new clinician invite code and `CORS_ORIGINS` on Render | Stop unwanted clinician sign-up and calls from other websites |
| Turn on email confirmation in Supabase | Anyone can register with an address they do not own |
| Apply the missing database migrations, after a backup | Caregiver and notification tables are absent live |
| Copy backups to another device | Everything is on one laptop |
| Merge the password cleanup into `main`, rotate keys | Public and shared secrets |
| Push and deploy this work | The live site does not have it |

## Where your work is saved
- Git branch `expo/ready-2026-12-23` (now checked out). First commit: your work as it was before today's demo
  changes. Later commits: the demo changes. Your earlier branches are unchanged.
- `neuro-mas-backups\2026-12-17_expo`: a copy of the project without keys or installed packages, a Git bundle of all
  branches, and the earlier versions of the files changed today. Your 13 December backups were not touched.
- List of changed files: `git log --stat` on this branch.

## Honest limits to say out loud at the Expo
- Patients and readings are invented.
- The demo calls no AI language model; symptoms are read by a built-in phrase list.
- Match scores and risk levels are rules of thumb, not probabilities or validated medical scores.
- Not reviewed by a clinician. It is not a diagnostic device.
