# Expo demo

The real NeuroCare AI app, running on your laptop with invented patients. No Supabase, no Gemini, no internet after setup.

## Run it (Windows)
1. **Once, with internet:** double-click `SETUP_DEMO.bat` in the project folder. Needs Python 3.12 or newer and Node.js 20.9 or newer.
2. **Every demo:** double-click `START_DEMO.bat`. Wait about a minute. The browser opens at `http://localhost:3000`.
3. Stop with `Ctrl+C` in that window. All demo data resets.

macOS / Linux: `python demo/start.py setup`, then `python demo/start.py`.

Tested on Linux. **Not yet run on your Windows laptop**, so run both steps well before the Expo.

## Accounts
The sign-in page has one-click buttons: **Patient: Asha** and **Clinician: Dr. Demo**. Each browser tab keeps its own
sign-in, so use one tab for each.

## What is real and what is not
| Real | Demo stand-in |
|---|---|
| The web app, the API, its permission checks in code | Database: held in memory, imitates Supabase |
| Orchestrator, agents, statuses and timings | Sign-in: fixed demo accounts |
| Medication rules, emergency rules, trend statistics | Symptom reading: built-in phrase list, not a language model |
| | Patients, readings, medicines: invented |

The yellow **DEMO MODE** bar stays on every screen. Do not hide it. The database access rules (row-level security) are
**not** exercised in demo mode.

## Check it before you present
With the demo running: `pip install playwright`, set `CHROME_PATH` to your Chrome, then
`python demo/walkthrough.py`. It clicks through nine steps and prints PASS or FAIL.

## If something breaks
| Problem | Fix |
|---|---|
| "run SETUP_DEMO.bat first" or "packages are missing" | Run `SETUP_DEMO.bat` with internet |
| "something is already running on port 8000/3000" | Close the other server window |
| Page looks old | `Ctrl+F5` |
| Data looks changed after practising | Stop and start again |
