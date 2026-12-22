# Live Gemini evaluation: package and exact steps

**Status: BLOCKED. No live call has been made and no live number exists.** Checked again on 22 Dec 2026:

| Environment | Result |
|---|---|
| Cloud workspace | no key; proxy: `403 request blocked: no rule allows host "generativelanguage.googleapis.com"` |
| Sandbox on the owner's computer | proxy refuses the host (403); no key in its shell. A file `neuro-mas/backend/.env` exists; it was **not** opened, because it cannot be told from outside whether its key is the production key |

## Run it (Windows PowerShell on your computer, outside the sandbox)
Use a **development** key that production does not use. Never paste it into a chat. All text sent is fictional; no patient record, database or production setting is used.
```powershell
# 1. unzip neuro-mas-live-eval.zip into a new folder, then, in that folder:
cd backend
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
# 2. see what will be sent (sends nothing)
.venv\Scripts\python scripts\live_eval.py --plan
# 3. enter the key for this window only (it is not shown)
$k = Read-Host "Development key" -AsSecureString
$env:GEMINI_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($k))
# 4. run; set --rpm to your key's requests-per-minute limit
.venv\Scripts\python scripts\live_eval.py --run --rpm 10 --out live_results.json
Remove-Item Env:GEMINI_API_KEY
```
At most 192 verifier requests, 50 extractions and about 260 embeddings: roughly 50 minutes at 10 requests a minute. Partial results are saved after each part. To run one part only, add for example `--parts verifier`. It refuses to run in a shell with production-like settings.

## What it measures
| Part | Measures |
|---|---|
| verifier | the AI layer alone and both layers together, on the gold set, the first holdout and the **second holdout, which nobody has opened**: detection per category, false positives, misses, rejected findings, latency, tokens |
| extraction | on 50 blind-written cases: symptoms found, right side, quoted from the text, taken from a denied or past statement |
| retrieval | embeddings alone, then after the support filter, on both retrieval holdouts, including how often the filter removes the right condition |

**Not covered by this package:**
- **The gap-recognition model pass.** Nothing measures how many missed symptoms it finds or invents.
- **The quality of agent summaries and chat answers.** Nothing measures whether they are correct, complete or well worded.

So even a good result says nothing about those two. Agent summaries are at least withheld when the AI review does not complete. Chat answers have no second check and are labelled that way.

Retrieval is measured in memory, with the same text and support filter as the app. No development database is needed, and the hosted vector search itself is not exercised.

## Rules
- Scoring and case mapping were committed before any live run (`scripts/live_eval.py`).
- `python scripts/live_eval.py --self-test` checks the script with a fake model. Its output is marked `SELF_TEST_NOT_A_RESULT`.
- After changing a prompt or rule because of a result, the same cases are no longer an independent test.

## Afterwards
`live_results.json` holds counts and statuses for fictional cases, no key. Attach it in the chat, or run the script again with the same file name in a new folder; do not edit it. Until it exists, every live figure stays BLOCKED in the reports.
