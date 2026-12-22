"""Full-stack browser journey on a DISPOSABLE local stack (no mocks between the layers):
Chrome (Playwright) -> production Next.js build -> real FastAPI app -> real PostgreSQL 16 with every migration + RLS ->
PostgREST -> local Auth stand-in. Synthetic accounts created for this run only; nothing outside 127.0.0.1 is contacted;
no model is configured (built-in reader, lexical retrieval, rule-based verification).

    POSTGREST_BIN=/path/to/postgrest CHROME_PATH=/usr/bin/google-chrome python3 e2e/fullstack_local.py [out.json]

The frontend is rebuilt with NEXT_PUBLIC_API_BASE_URL pointing at the local API; rebuild for the real API afterwards.
Not covered: hosted Supabase Auth, email delivery, Render, Netlify, Gemini."""
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1]
BACKEND = FRONTEND.parent / "backend"
sys.path.insert(0, str(BACKEND))

from playwright.sync_api import sync_playwright  # noqa: E402

from tests.local_db import stack as S  # noqa: E402

API_PORT, WEB_PORT = 8765, 3101
results = []


def check(name, cond, detail=""):
    results.append({"check": name, "pass": bool(cond), "detail": "" if cond else str(detail)[:300]})
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


def wait_http(url, tries=200):
    import httpx
    for _ in range(tries):
        try:
            if httpx.get(url, timeout=1, trust_env=False).status_code < 500:
                return True
        except Exception:
            time.sleep(0.3)
    return False


def main():
    missing = S.missing_requirement()
    if missing:
        print(json.dumps({"fullstack": "BLOCKED", "reason": missing}))
        return 2
    st = S.LocalStack().start()
    procs = []
    clean_env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
    try:
        pw = "local-" + secrets.token_hex(8)        # throw-away password for a user that exists only in this temp DB
        doc = st.create_user("doc.a@example.com", pw, role="clinician", name="Dr A")
        doc_b = st.create_user("doc.b@example.com", pw, role="clinician", name="Dr B")
        pid_a, pid_b = str(uuid.uuid4()), str(uuid.uuid4())
        st.sql(f"""insert into patients (id, full_name, clinician_id) values ('{pid_a}', 'Journey Patient Alpha', '{doc}'),
                   ('{pid_b}', 'Journey Patient Beta', '{doc_b}');""")
        api_env = {**clean_env, **S.app_environment(st), "ENVIRONMENT": "development", "GEMINI_API_KEY": "",
                   "SYMPTOM_READER_FALLBACK": "true", "NOTIFICATION_CHANNEL": "none", "RATE_LIMIT_REDIS_URL": "",
                   "AUTH_RATE_LIMIT_PER_MINUTE": "10000", "SERVER_CONTROLLED_RESULTS": "true",
                   "CORS_ORIGINS": json.dumps([f"http://localhost:{WEB_PORT}", f"http://127.0.0.1:{WEB_PORT}"]),
                   "FRONTEND_URL": f"http://localhost:{WEB_PORT}", "NO_PROXY": "127.0.0.1,localhost"}
        log_api = open("/tmp/fullstack-api.log", "w")
        procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port",
                                       str(API_PORT)], cwd=BACKEND, env=api_env, stdout=log_api, stderr=subprocess.STDOUT))
        assert wait_http(f"http://127.0.0.1:{API_PORT}/health"), "API did not start"
        build = subprocess.run(["npm", "run", "build"], cwd=FRONTEND, capture_output=True, text=True,
                               env={**clean_env, "NEXT_PUBLIC_API_BASE_URL": f"http://127.0.0.1:{API_PORT}/api/v1"})
        assert build.returncode == 0, build.stdout[-2000:] + build.stderr[-2000:]
        procs.append(subprocess.Popen(["npx", "next", "start", "-p", str(WEB_PORT)], cwd=FRONTEND, env=clean_env,
                                      stdout=open("/tmp/fullstack-web.log", "w"), stderr=subprocess.STDOUT))
        base = f"http://localhost:{WEB_PORT}"
        assert wait_http(base + "/login"), "web did not start"

        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"], executable_path=os.environ.get("CHROME_PATH") or None)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            page.goto(base + "/login", wait_until="networkidle")
            page.wait_for_timeout(500)
            page.get_by_label("Email").fill("doc.a@example.com")
            page.get_by_label("Password").fill(pw)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(base + "/", timeout=15000)
            check("login with a real API and database", page.url.rstrip("/") == base)

            page.goto(base + "/patients", wait_until="networkidle")
            page.wait_for_timeout(1000)
            body = page.content()
            check("patient list shows own patient", "Journey Patient Alpha" in body)
            check("patient list hides another clinician's patient", "Journey Patient Beta" not in body)

            page.goto(f"{base}/patient/{pid_a}/assessment", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.locator("textarea").first.fill("My left hand shakes when it is resting, for about two months. No headache.")
            page.get_by_role("button", name="Analyze Symptoms").click()
            page.get_by_text("Rule checks:", exact=False).first.wait_for(timeout=60000)
            txt = page.inner_text("body")
            check("assessment completes through the UI", "Rule checks: completed" in txt, txt[:400])
            check("AI review shown as not run without consent (never as completed)",
                  "not consented" in txt and "AI review completed" not in txt, txt[:400])
            check("reported shaking is considered: MEDIUM everywhere on the screen, never LOW", page.locator('[data-risk="LOW"]').count() == 0
                  and page.locator('[data-risk="MEDIUM"]').count() > 0 and page.locator('[data-risk="UNASSESSABLE"]').count() == 0, txt[:600])
            check("the symptom screen says AI processing is off and what that means",
                  "AI processing is off" in txt and "can miss things" in txt, txt[:600])
            tpl = page.get_by_label("Unreviewed result").inner_text()
            check("fixed template shown without consent, with the patient's own words and no claim of being checked",
                  "AI verification was not completed" in tpl and "shakes" in tpl and "not a diagnosis" in tpl
                  and "does not mean the result is right, complete or safe" in tpl, tpl[:600])

            check("the template shows no score beside a condition", not re.search(r"\b0\.\d\d\b", tpl), tpl[:600])
            page.get_by_role("button", name="View Analysis").click()
            page.get_by_text("Possible neurological conditions considered").wait_for(timeout=15000)
            txt = page.inner_text("body")
            check("analysis page: scores labelled as similarity, not probability", "similarity score" in txt.lower()
                  and "probability of" not in txt.lower(), txt[:600])
            check("analysis page: template shown, detail marked as not checked", "AI verification was not completed" in txt
                  and "not checked by AI verification" in txt, txt[:600])
            page.goto(f"{base}/patient/{pid_a}/chat", wait_until="networkidle")
            page.get_by_placeholder("Ask about your assessment").fill("What did the assessment find?")
            page.get_by_role("button", name="Send").click()
            page.get_by_text("not a diagnosis", exact=False).first.wait_for(timeout=20000)
            check("chat without consent: says AI is off and answers from the record", "AI processing is off" in page.inner_text("body")
                  and "fixed sentences" in page.inner_text("body"))
            page.goto(f"{base}/patient/{pid_a}/assessment", wait_until="networkidle")
            page.wait_for_timeout(800)

            page.locator("textarea").first.fill("His seizure is not stopping, it has lasted 10 minutes.")
            page.get_by_role("button", name="Analyze Symptoms").click()
            page.wait_for_timeout(1500)
            page.get_by_text("Rule checks:", exact=False).first.wait_for(timeout=60000)
            page.wait_for_timeout(1500)
            txt = page.inner_text("body").lower()
            check("emergency is shown prominently", any(w in txt for w in ("emergency", "urgent", "112", "999", "911")), txt[:500])

            first = page.get_by_label("Unreviewed result").inner_text().strip()
            check("the template opens with the emergency message", first.startswith("What was described can be a sign of an emergency"), first[:300])

            # ---- owner request 23 Dec 2026: one status, separate entries, two tabs gone, the work behind them still there
            page.goto(f"{base}/patient/{pid_a}", wait_until="networkidle")
            page.get_by_role("list", name="Saved assessments").wait_for(timeout=15000)
            shown = [x.get_attribute("data-risk") for x in page.locator("[data-risk]").all()]
            check("an emergency is the only status in the header and the summary", shown[:2] == ["EMERGENCY", "EMERGENCY"]
                  and "Rule-based risk" not in page.inner_text("body"), str(shown))
            entries = page.get_by_role("list", name="Saved assessments").get_by_role("listitem").all_inner_texts()
            check("two reports on one day are two entries, newest first, each with its own words", len(entries) == 2
                  and "seizure is not stopping" in entries[0] and "left hand shakes" not in entries[0]
                  and "left hand shakes" in entries[1] and "EMERGENCY" not in entries[1], str(entries))
            page.get_by_role("link", name="Open assessment 1").click()
            page.get_by_label("What was reported").wait_for(timeout=15000)
            page.get_by_text("Rule checks:", exact=False).first.wait_for(timeout=15000)
            txt = page.inner_text("main")
            check("an old entry opens with its own words, agents and checks", "left hand shakes" in txt and "seizure is not stopping" not in txt
                  and "Longitudinal / Biomarker Agent" in txt and "Rule checks: completed" in txt, txt[:600])
            menu = page.inner_text("aside") + page.get_by_role("navigation", name="Patient sections").inner_text()
            check("Monitoring and Assessment are in no menu", not re.search(r"\bMonitoring\b|\bAssess(ment)?s?\b", menu), menu)
            for gone in ("longitudinal", "tests"):
                page.goto(f"{base}/patient/{pid_a}/{gone}", wait_until="networkidle")
                page.get_by_role("link", name="Report New Symptoms").wait_for(timeout=15000)
                check(f"the old address /{gone} opens the overview", page.url.endswith(f"/patient/{pid_a}"), page.url)
            page.get_by_role("link", name="Report New Symptoms").click()
            page.get_by_role("heading", name="Report new symptoms").wait_for(timeout=15000)
            check("Report New Symptoms opens an empty form", page.locator("textarea").input_value() == "" and "minutes" not in page.inner_text("main"))

            page.goto(f"{base}/patient/{pid_a}/profile", wait_until="networkidle")
            give = page.get_by_role("button", name="Record the patient's agreement")
            give.wait_for(timeout=15000)
            card = page.locator("#ai-consent").inner_text()
            check("consent card lists all uses, limits and withdrawal", all(t in card for t in (
                "Reading your symptoms", "Searching for matching conditions", "Writing summaries", "Answering your chat questions",
                "Checking for missed symptoms", "Checking the result", "not anonymous", "withdraw at any time",
                "signing in does not count", "Writing the final explanation", "Helping a search that found nothing")), card[:600])
            check("agreement cannot be recorded without the confirmation", give.is_disabled())
            page.get_by_role("checkbox", name="I am a clinician").check()
            give.click()
            page.get_by_role("button", name="Withdraw consent").wait_for(timeout=15000)
            check("consent recorded through the UI", "Consent given" in page.locator("#ai-consent").inner_text())
            page.get_by_role("button", name="Withdraw consent").click()
            give.wait_for(timeout=15000)
            check("consent withdrawn through the UI", "Consent not given" in page.locator("#ai-consent").inner_text())

            page.goto(f"{base}/patient/{pid_b}", wait_until="networkidle")
            page.wait_for_timeout(1500)
            check("another clinician's patient is not shown", "Journey Patient Beta" not in page.content())

            page.goto(base + "/account", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.get_by_role("button", name="Sign out").click()
            page.wait_for_timeout(2000)
            page.goto(f"{base}/patient/{pid_a}", wait_until="networkidle")
            page.wait_for_timeout(2000)
            check("after sign-out the patient's data is not shown", "Journey Patient Alpha" not in page.content(), page.url)
            token = page.evaluate("() => sessionStorage.getItem('neuromas_token')")
            check("after sign-out no token remains in the browser", not token)
            check("no uncaught page errors", not errors, "; ".join(errors[:3]))

            # ---- the hosted prototype's settings: AI on by default, a LOCAL STAND-IN for the AI service (no model quality here)
            from tests.local_db.test_consent_end_to_end import FakeGemini
            fake = FakeGemini()
            procs[0].terminate()
            procs[0].wait(timeout=10)
            proto = {**api_env, "GEMINI_API_KEY": "local-fake", "GOOGLE_GEMINI_BASE_URL": fake.url, "REQUIRE_PATIENT_CONSENT": "false",
                     "PROTOTYPE_FICTIONAL_DATA_ONLY": "true", "AGENT_AI_SUMMARIES_ENABLED": "false"}
            start = lambda env: subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(API_PORT)],
                                                 cwd=BACKEND, env=env, stdout=log_api, stderr=subprocess.STDOUT)
            procs[0] = start(proto)
            assert wait_http(f"http://127.0.0.1:{API_PORT}/health"), "prototype API did not start"
            pid_c = str(uuid.uuid4())
            st.sql(f"insert into patients (id, full_name, clinician_id) values ('{pid_c}', 'Journey Patient Gamma', '{doc}')")
            page = browser.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base + "/login", wait_until="networkidle")
            check("no notice bar above the page", page.get_by_label("About this prototype").count() == 0)
            page.get_by_role("button", name="Create an account").click()
            check("sign-up asks for invented information only and names the AI service",
                  "Google Gemini" in page.get_by_text("I will use an invented name").inner_text())
            page.get_by_role("button", name="Already have an account").click()
            page.get_by_label("Email").fill("doc.a@example.com")
            page.get_by_label("Password").fill(pw)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(base + "/", timeout=15000)
            page.goto(f"{base}/patient/{pid_c}/assessment", wait_until="networkidle")
            page.locator("textarea").first.fill("My left hand shakes when it is resting. No headache.")
            page.get_by_role("button", name="Analyze Symptoms").click()
            page.get_by_label("Final explanation").wait_for(timeout=60000)
            txt = page.get_by_label("Final explanation").inner_text()
            check("final AI explanation is shown, labelled as AI wording and as no diagnosis",
                  "Written by AI" in txt and "not a diagnosis" in txt and "left hand that shakes" in txt, txt[:500])
            stages = page.get_by_label("Steps of this run").inner_text()
            check("each step of the run is shown with what happened", "Independent AI review" in stages and "Final AI explanation" in stages
                  and "waiting" not in stages, stages)
            page.get_by_role("button", name="Clinician view").click()
            page.get_by_role("button", name="Show what each sentence rests on").click()
            check("a sentence can be traced to the patient's words", "My left hand shakes" in page.get_by_label("Final explanation").inner_text())
            check("the review ran before the explanation", fake.kinds().index("verifier") < fake.kinds().index("explanation"), str(fake.kinds()))
            page.goto(f"{base}/patient/{pid_c}/analysis", wait_until="networkidle")
            page.get_by_label("Final explanation").wait_for(timeout=15000)
            check("the AI review and explanation are still there after a reload", "AI review completed" in page.inner_text("body"))
            page.goto(f"{base}/patient/{pid_c}/profile", wait_until="networkidle")
            page.get_by_role("button", name="Turn AI off for this patient").click()
            page.get_by_text("AI processing was turned off for this patient").wait_for(timeout=15000)
            fake.reset()
            page.goto(f"{base}/patient/{pid_c}/assessment", wait_until="networkidle")
            page.locator("textarea").first.fill("My left hand also shakes in the evening.")
            page.get_by_role("button", name="Analyze Symptoms").click()
            page.get_by_text("turned off for this patient", exact=False).first.wait_for(timeout=60000)
            page.get_by_label("Unreviewed result").wait_for(timeout=60000)
            check("after turning AI off for the patient nothing is sent and fixed text is shown", fake.requests == [], str(fake.kinds()))
            procs[0].terminate()
            procs[0].wait(timeout=10)
            procs[0] = start({**proto, "AI_PROCESSING_ENABLED": "false"})
            assert wait_http(f"http://127.0.0.1:{API_PORT}/health"), "API with AI off did not start"
            pid_d = str(uuid.uuid4())
            st.sql(f"insert into patients (id, full_name, clinician_id) values ('{pid_d}', 'Journey Patient Delta', '{doc}')")
            page.goto(f"{base}/patient/{pid_d}/assessment", wait_until="networkidle")
            page.locator("textarea").first.fill("My left hand shakes when it is resting. No headache.")
            page.get_by_role("button", name="Analyze Symptoms").click()
            page.get_by_label("Unreviewed result").wait_for(timeout=60000)
            body = page.inner_text("body")
            check("master switch off: the screens say so, the assessment works, nothing is sent",
                  "AI processing is switched off" in body and "Essential tremor" in body + " " and fake.requests == [], body[:500])
            for width, height in ((390, 844), (820, 1180), (1440, 900)):
                page.set_viewport_size({"width": width, "height": height})
                page.goto(f"{base}/patient/{pid_c}/analysis", wait_until="networkidle")
                over = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                for sub in ("", "/history", "/assessment", "/risk", "/chat"):
                    page.goto(f"{base}/patient/{pid_c}{sub}", wait_until="networkidle")
                    wide = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                    check(f"{sub or 'overview'} has no sideways scrolling at {width} px", wide <= 1, str(wide))
                check(f"analysis page has no sideways scrolling at {width} px", over <= 1, str(over))
            check("no uncaught page errors with the prototype settings", not errors, "; ".join(errors[:3]))
            fake.server.shutdown()
            browser.close()
    finally:
        for pr in procs:
            pr.terminate()
            try:
                pr.wait(timeout=10)
            except Exception:
                pr.kill()
        st.stop()
    failed = [r for r in results if not r["pass"]]
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps({"date": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "environment":
                                                 "disposable local stack + production Next.js build + Chrome",
                                                 "results": results}, indent=1))
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
