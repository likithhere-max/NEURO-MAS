# DASHBOARD_SAFETY_SWITCHES.md: stop accidental deploys before release day

Prepared 2026-12-22. **Not done yet.** These are production settings changes: ⛔ you do them, in this order, before anything is pushed.
They change no code, data or secrets, and they don't change what is live now (Render keeps running `329b31c`; Netlify keeps the current deploy). They only stop **new** deploys happening by themselves.
Wording verified against the providers' documentation on 2026-12-21/22 (render.com/docs/infrastructure-as-code, render.com/docs/deploys, docs.netlify.com/deploy/manage-deploys). Dashboards change; if a label differs, look for the same option nearby and note the difference.

## Why the order matters
The blueprint `nuromassbend` reads `render.yaml` from `phase2/advanced-ml-hardening`. That file has **no `autoDeploy` key**, so Render's default (auto-deploy on) applies. If the blueprint syncs again, it can switch the service's auto-deploy back on. Therefore Auto Sync goes off first.

## 1. Render: blueprint Auto Sync OFF
1. Open dashboard.render.com, the workspace that holds `neuro-mas-api`.
2. Left menu **Blueprints** > open **nuromassbend** (ID `exs-dbdsjji9lscs73akohe0`; repo `likithhere-max/NEURO-MAS`, branch `phase2/advanced-ml-hardening`).
3. Open the Blueprint's **Settings** page > **Auto Sync** > set to **No** > save.
4. Check: the Blueprint page should no longer show automatic syncing (Render describes the status as paused when Auto Sync is off).
5. **Do not click "Manual sync"** on this blueprint during the release: it would re-apply the old branch's `render.yaml`.

## 2. Render: service Auto-Deploy OFF
1. Dashboard > **neuro-mas-api** (`srv-dbdskfrncjis73dca9f0`) > **Settings**.
2. Find **Auto-Deploy** (in the build and deploy settings) > choose **Off** (other options are "On Commit", the current value, and "After CI Checks Pass") > save.
3. Check: the service still shows the same live deploy (`329b31c`), status Live; `https://neuro-mas-api.onrender.com/health` still answers.
4. Expected effect: a push to `phase2/advanced-ml-hardening` no longer deploys. Deploys happen only via **Manual Deploy**.

## 3. Netlify: stop auto publishing
1. app.netlify.com > site **nuromass** > **Deploys**.
2. Click **Stop auto publishing** (in newer layouts: open the current production deploy and choose **Lock to stop auto publishing**).
3. Check: the published deploy shows a lock; the site at `https://nuromass.netlify.app` is unchanged.
4. Expected effect: Git pushes still **build** (they use build minutes) but don't go live. Deploying later with `netlify deploy --prod` asks to unlock: answer yes only at the planned deploy step. To stop builds entirely as well (optional): Site configuration > Build & deploy > Continuous deployment > **Stop builds**.

## 4. Verify all three (2 minutes)
- [ ] Render Blueprint `nuromassbend`: Auto Sync **No**.
- [ ] Render `neuro-mas-api`: Auto-Deploy **Off**; live deploy still `329b31c`.
- [ ] Netlify `nuromass`: Deploys page shows **locked / auto publishing stopped**.
- [ ] Optionally I can re-read Render's settings read-only afterwards and confirm `autoDeploy: no` and `autoSync: false`.

## Undo (if needed)
Render: set Auto-Deploy back to On Commit; Blueprint Auto Sync back to Yes. Netlify: **Start auto publishing** / **Unlock to start auto publishing** (earlier builds are not auto-published; publish one manually).
