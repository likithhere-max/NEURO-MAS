#!/usr/bin/env bash
# Every offline release check, in order, with evidence files. Fictional data, disposable local services, no external network.
#   POSTGREST_BIN=/path/to/postgrest [CHROME_PATH=/usr/bin/google-chrome] bash scripts/release_check.sh   (from backend/)
set -u
[ -x "${POSTGREST_BIN:-}" ] || { echo "POSTGREST_BIN must point to a PostgREST binary: without it 82 database tests are skipped"; exit 2; }
export HTTPS_PROXY=http://127.0.0.1:1 HTTP_PROXY=http://127.0.0.1:1 NO_PROXY=127.0.0.1,localhost
PY=.venv/bin/python; E=../docs/release/evidence; S=$E/release_check_summary.txt; : > $S
git rev-parse HEAD | sed 's/^/commit /' >> $S; git status --porcelain --untracked-files=no | grep -v evidence | wc -l | sed 's/^/uncommitted code files /' >> $S
step() { n=$1; shift; "$@"; echo "$n exit $?" | tee -a $S; }
step backend      bash -c "$PY -m pytest -q -p no:cacheprovider -rs --junitxml=$E/backend_junit.xml > $E/backend_full.log 2>&1"
step rls          bash -c "$PY scripts/run_rls_matrix_local.py > $E/rls_local.log 2>&1"
step e2e_api      bash -c "$PY scripts/e2e_local_stack.py --json $E/e2e_local_stack.json > $E/e2e_local_stack.log 2>&1"
step gold_offline bash -c "$PY scripts/ai_verification_eval.py --offline --json $E/gold_offline.json > /dev/null 2>&1"
cd ../frontend; E=../docs/release/evidence; S=$E/release_check_summary.txt
step typecheck    bash -c "npx tsc --noEmit > $E/frontend_tsc.log 2>&1"
step vitest       bash -c "npx vitest run --reporter=json --outputFile=$E/frontend_vitest.json > /dev/null 2>&1"
step browser      bash -c "CHROME_PATH=${CHROME_PATH:-/usr/bin/google-chrome} ../backend/.venv/bin/python e2e/fullstack_local.py $E/fullstack_browser.json > $E/fullstack_browser.log 2>&1"
step build        bash -c "NEXT_PUBLIC_API_BASE_URL=https://neuro-mas-api.onrender.com/api/v1 npm run build > $E/frontend_build.log 2>&1"
tail -n 20 $S
