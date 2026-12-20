"""Browser click-through of the main screens. Start a test server and the frontend (port 3000) first.
    python e2e/run.py                       with e2e/server.py          (in-memory fakes, runs anywhere)
    E2E_DB=<file> python e2e/run.py         with e2e/server_local_db.py (real queries, access rules and sign-in pages)
Set CHROME_PATH if Playwright's own browser is not installed.
"""
import json
import math
import os
import pathlib
import sys

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = "http://localhost:3000"
shots = pathlib.Path(os.environ.get("SHOTS", "/tmp/e2e-shots"))
shots.mkdir(parents=True, exist_ok=True)
results = []
DB = json.loads(pathlib.Path(os.environ["E2E_DB"]).read_text()) if os.environ.get("E2E_DB") else None
PID = DB["patient"] if DB else "p1"
NEW_PID = DB["empty_patient"] if DB else None


def sign_in(page, who, password=None):
    """Against the local database: through the real sign-in page. With fakes: the role is only a browser value."""
    if not DB:
        page.goto(f"{BASE}/login")
        role = "patient" if who == "patient" else "clinician"
        page.evaluate(f"sessionStorage.setItem('neuromas_token','t');sessionStorage.setItem('neuromas_role','{role}')")
        return
    page.goto(f"{BASE}/login")
    page.evaluate("sessionStorage.clear()")
    page.goto(f"{BASE}/login")
    page.get_by_label("Email").fill(f"{who}@example.com")
    page.get_by_label("Password").fill(password or DB["password"])
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.wait_for_url(f"{BASE}/")


def check(name, fn, page):
    try:
        fn()
        results.append((name, "PASS", ""))
    except Exception as exc:  # noqa: BLE001
        results.append((name, "FAIL", str(exc).splitlines()[0]))
    page.screenshot(path=shots / f"{name}.png", full_page=True)


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None,
                                args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    pg = browser.new_page(viewport={"width": 1280, "height": 900})
    pg.set_default_timeout(30000)
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    # A page that the browser's Content-Security-Policy blocked something on is a failure (matters when the build has it on).
    pg.on("console", lambda m: errors.append("CSP: " + m.text[:200]) if ("Content Security Policy" in m.text or m.text.startswith("Refused to")) else None)
    sign_in(pg, "doctor")

    def report():
        pg.goto(f"{BASE}/patient/{PID}/reports")
        pg.set_input_files("input[type=file]", str(ROOT / "backend/data/synthetic/synthetic_report_scan.png"))
        pg.wait_for_selector("table", timeout=90000)
        for box in pg.locator("fieldset input[type=checkbox]").all():
            box.check()
        pg.get_by_role("button", name="Save ticked items").click()
        pg.wait_for_selector("text=/Saved \\d+ values/")

    def assessment():
        pg.goto(f"{BASE}/patient/{PID}/assessment")
        pg.locator("textarea").first.fill("My right hand shakes when I am resting")
        pg.get_by_role("button", name="Analyze Symptoms").click()
        pg.wait_for_selector("text=Assessment complete", timeout=90000)
        pg.wait_for_selector("text=How the agents worked together")
        assert pg.locator("[data-agent][data-status=completed]").count() >= 5, "no per-agent progress rows"

    def nothing_to_go_on():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{NEW_PID}/assessment")
        pg.locator("textarea").first.fill("asdf qwerty zzz")
        pg.get_by_role("button", name="Analyze Symptoms").click()
        pg.wait_for_selector("text=No specific symptom could be read", timeout=90000)
        pg.goto(f"{BASE}/patient/{NEW_PID}")
        pg.wait_for_selector("text=NOT ENOUGH INFORMATION")
        assert pg.get_by_text("LOW", exact=True).count() == 0, "unreadable text shown as low risk"

    def urgent_without_ai():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{NEW_PID}/assessment")
        pg.locator("textarea").first.fill("sudden face drooping and I cannot speak")
        pg.get_by_role("button", name="Update Assessment").click()
        pg.get_by_role("alert").filter(has_text="sign of an emergency").wait_for(timeout=15000)
        pg.wait_for_selector("text=Assessment complete", timeout=90000)
        pg.wait_for_selector("text=could not be read automatically")

    def research_model_run():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/models")
        pg.get_by_role("heading", name="Run a real-data model on a patient").wait_for()
        # No real-data model is installed here, so the screen must say so and offer nothing to run.
        pg.wait_for_selector("text=No research model is installed, so there is nothing to run.")
        assert pg.get_by_label("Research model", exact=True).count() == 0

    def chat():
        pg.goto(f"{BASE}/patient/{PID}/chat")
        pg.get_by_placeholder("Ask about your assessment…").fill("what is parkinson's disease")
        pg.get_by_role("button", name="Send").click()
        pg.wait_for_selector("text=/couldn't reach the language model/")

    def monitoring():
        pg.goto(f"{BASE}/patient/{PID}/longitudinal")
        pg.wait_for_selector("text=/gait/i")
        pg.wait_for_selector("svg[role=img]")  # the chart, not a navigation icon

    def motor():
        pg.goto(f"{BASE}/patient/{PID}/tests")
        pg.wait_for_selector("canvas")

    def cohort():
        pg.goto(f"{BASE}/cohort")
        pg.wait_for_selector("text=Not grouped")

    def risk():
        pg.goto(f"{BASE}/patient/{PID}/risk")
        pg.wait_for_selector("text=Trained models (research only, separate from the rules)")

    def caregiver():
        sign_in(pg, "patient")
        pg.goto(f"{BASE}/patient/{PID}/profile")
        button = pg.get_by_role("button", name="Create invitation")
        assert button.is_disabled(), "invitation allowed without consent"
        pg.get_by_label("Caregiver's email").fill("caregiver@example.com" if DB else "care@example.com")
        pg.get_by_role("checkbox").check()
        button.click()
        code = pg.locator("code").inner_text()
        if DB:
            sign_in(pg, "caregiver")
        pg.goto(f"{BASE}/caregiver")
        pg.get_by_label("Invitation code").fill(code)
        pg.get_by_role("button", name="Accept invitation").click()
        pg.wait_for_selector("text=Test Person A")
        if DB:
            with pg.expect_response(lambda r: "/caregiver/links/" in r.url and r.request.method == "PATCH") as done:
                pg.get_by_label("Notification choice").select_option("off")
            assert done.value.ok, f"notification choice not saved: {done.value.status}"
            sign_in(pg, "patient")
        pg.goto(f"{BASE}/patient/{PID}/profile")
        if DB:
            with pg.expect_response(lambda r: "/caregivers/" in r.url and r.request.method == "PATCH") as done:
                pg.get_by_label("Access level for caregiver@example.com").select_option("monitoring")
            assert done.value.ok, f"access level not saved: {done.value.status}"
        pg.get_by_role("button", name="Remove access").click()
        pg.wait_for_selector("text=/revoked/")
        if DB:
            sign_in(pg, "caregiver")
        pg.goto(f"{BASE}/caregiver")
        pg.wait_for_selector("text=No one is sharing information with you yet.")

    def caregiver_leaves():
        sign_in(pg, "patient")
        pg.goto(f"{BASE}/patient/{PID}/profile")
        pg.get_by_label("Caregiver's email").fill("caregiver@example.com")
        pg.get_by_role("checkbox").check()
        pg.get_by_role("button", name="Create invitation").click()
        code = pg.locator("code").inner_text()
        sign_in(pg, "caregiver")
        pg.goto(f"{BASE}/caregiver")
        pg.get_by_label("Invitation code").fill(code)
        pg.get_by_role("button", name="Accept invitation").click()
        pg.get_by_role("button", name="Stop being a caregiver").click()
        pg.wait_for_selector("text=No one is sharing information with you yet.")

    # -- only against the local database: these need real accounts, rows and rules ------------------------------------
    def register():
        pg.goto(f"{BASE}/login")
        pg.evaluate("sessionStorage.clear()")
        pg.goto(f"{BASE}/login")
        pg.get_by_role("button", name="New here? Create an account").click()
        pg.get_by_label("Full name").fill("New Person")
        pg.get_by_label("Role").select_option("patient")
        pg.get_by_label("Email").fill("new@example.com")
        pg.get_by_label("Password").fill("a-long-password-9")
        pg.get_by_role("button", name="Register & sign in").click()
        pg.wait_for_selector("text=confirm your address")
        pg.get_by_label("Email").fill("new@example.com")
        pg.get_by_label("Password").fill("wrong-password")
        pg.get_by_role("button", name="Sign in", exact=True).click()
        pg.wait_for_selector("text=Email or password is incorrect.")

    def change_password():
        sign_in(pg, "spare")
        pg.goto(f"{BASE}/account")
        pg.get_by_label("Current password").fill(DB["password"])
        pg.get_by_label("New password", exact=True).fill("a-changed-password-1")
        pg.get_by_label("Repeat new password").fill("a-changed-password-1")
        pg.get_by_role("button", name="Change password").click()
        pg.wait_for_selector("text=Password changed.")
        sign_in(pg, "spare", "a-changed-password-1")

    def reset_password():
        pg.goto(f"{BASE}/reset-password#access_token={DB['recovery_token']}&type=recovery")
        pg.get_by_label("New password", exact=True).fill("a-reset-password-1")
        pg.get_by_label("Repeat new password").fill("a-reset-password-1")
        pg.get_by_role("button", name="Set new password").click()
        pg.wait_for_selector("text=You can sign in with it now.")
        sign_in(pg, "spare", "a-reset-password-1")

    def expired_session():
        pg.goto(f"{BASE}/login")
        pg.evaluate(f"sessionStorage.setItem('neuromas_token','{DB['expired_token']}');sessionStorage.setItem('neuromas_role','clinician')")
        pg.goto(f"{BASE}/patients")
        pg.wait_for_url("**/login**")
        pg.wait_for_selector("text=Your session has ended.")

    def allergies():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{PID}/medications")
        section = pg.get_by_role("region", name="Allergies")
        section.get_by_label("Allergy").fill("Testallergen")
        section.get_by_role("button", name="Add allergy").click()
        section.get_by_role("listitem").filter(has_text="Testallergen").wait_for()

    def consent():
        sign_in(pg, "patient")
        pg.goto(f"{BASE}/patient/{PID}/profile")
        pg.wait_for_selector("text=No consent has been recorded.")
        pg.get_by_role("button", name="Record consent").click()
        pg.wait_for_selector("text=/Consent given on/")
        pg.get_by_role("button", name="Withdraw consent").click()
        pg.wait_for_selector("text=/Consent not given \\(recorded on/")

    def export():
        sign_in(pg, "patient")
        pg.goto(f"{BASE}/patient/{PID}/profile")
        with pg.expect_download() as download:
            pg.get_by_role("button", name="Download record").click()
        record = json.loads(pathlib.Path(download.value.path()).read_text())
        assert record["patient"]["id"] == PID and record["records"]["metric_readings"], "export is missing records"

    def pending_review():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/notifications")
        section = pg.get_by_role("region", name="Waiting for your approval")
        section.get_by_role("button", name="Approve").first.wait_for()
        before = section.get_by_role("button", name="Approve").count()
        with pg.expect_response(lambda r: r.url.endswith("/approve")) as done:
            section.get_by_role("button", name="Approve").first.click()
        assert done.value.ok, f"not approved: {done.value.status}"
        pg.wait_for_function("n => document.querySelectorAll('[aria-label=\\'Waiting for your approval\\'] li').length < n", arg=before)

    def readable_timeline():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{PID}")
        pg.get_by_role("button", name="Show analysis pipeline").click()
        pg.wait_for_selector("text=Workflow Timeline")
        card = pg.locator(".card").filter(has=pg.get_by_role("heading", name="Workflow Timeline"))
        card.get_by_text("Assessment started").first.wait_for()
        assert "{" not in card.inner_text(), "raw JSON in the timeline"

    def motion_upload():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{PID}/tests")
        rows = "\n".join(f"{i / 50:.2f},{math.sin(2 * math.pi * 5 * i / 50):.4f},0,9.81" for i in range(600))
        with pg.expect_response(lambda r: "/signals/tremor" in r.url) as done:
            pg.locator("input[type=file]").first.set_input_files(
                files=[{"name": "tremor.csv", "mimeType": "text/csv", "buffer": ("t,x,y,z\n" + rows).encode()}])
        assert done.value.ok, f"motion not analysed: {done.value.status}"

    def voice_recording():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{PID}/tests")
        with pg.expect_response(lambda r: "/voice" in r.url and r.request.method == "POST", timeout=40000) as done:
            pg.get_by_role("button", name="Record").click()
        assert done.value.ok, f"voice not analysed: {done.value.status}"

    def medication_response():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/patient/{PID}/longitudinal")
        pg.get_by_label("Medicine start date").fill("2026-10-01")
        with pg.expect_response(lambda r: "/medication-response" in r.url) as done:
            pg.get_by_role("button", name="Compare").click()
        assert done.value.ok, f"comparison failed: {done.value.status}"

    def ml_lab():
        sign_in(pg, "doctor")
        pg.goto(f"{BASE}/ml-lab")
        pg.get_by_role("button", name="Load real Parkinson's-pattern sample").first.click()
        with pg.expect_response(lambda r: r.url.endswith("/demo/parkinsons-classifier") and r.request.method == "POST") as done:
            pg.get_by_role("button", name="Run classifier").first.click()
        assert done.value.ok, f"classifier failed: {done.value.status}"
        with pg.expect_response(lambda r: r.url.endswith("/demo/parkinsons-risk-classifier") and r.request.method == "POST") as risk:
            pg.get_by_role("button", name="Run classifier").last.click()
        assert risk.value.ok, f"risk classifier failed: {risk.value.status}"

    def models():
        pg.goto(f"{BASE}/models")
        pg.wait_for_selector("text=Research: app-gait")
        pg.wait_for_selector("text=nothing to run")

    def research_sandbox():
        pg.goto(f"{BASE}/models")
        card = pg.get_by_role("article", name="A. Symptom-pattern research model")
        card.get_by_role("button", name="Try a synthetic example").click()
        card.get_by_text("Simulator's own answer").wait_for()
        card.get_by_label("Symptom description").fill("I have had headaches and light sensitivity for three weeks")
        card.get_by_role("button", name="Run text").click()
        card.get_by_role("status").get_by_text("light sensitivity", exact=False).first.wait_for()
        pg.get_by_role("heading", name="Experiment history").wait_for()
        pg.get_by_role("heading", name="Symptom course: model comparison").wait_for()
        card.locator("summary").click()
        card.get_by_role("img", name="Reliability diagram").wait_for()

    def research_panels():
        pg.goto(f"{BASE}/patient/{PID}/analysis")
        pg.wait_for_selector("text=SYNTHETIC · RESEARCH ONLY")
        pg.goto(f"{BASE}/patient/{PID}/longitudinal")
        pg.wait_for_selector("text=SYNTHETIC · RESEARCH ONLY")

    def phone_layout():
        pg.set_viewport_size({"width": 390, "height": 844})
        try:
            wide = []
            for path in ("/", "/models", f"/patient/{PID}/analysis", f"/patient/{PID}/longitudinal"):
                pg.goto(f"{BASE}{path}")
                pg.wait_for_load_state("networkidle")
                pg.screenshot(path=shots / f"phone{path.replace('/', '_')}.png", full_page=True)
                extra = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                if extra > 1:
                    wide.append(f"{path} +{extra}px")
            assert not wide, "page scrolls sideways: " + ", ".join(wide)
        finally:
            pg.set_viewport_size({"width": 1280, "height": 900})

    def create_patient():
        pg.goto(f"{BASE}/patients")
        form = pg.get_by_role("region", name="New patient")
        form.get_by_label("Full name").fill("Test Person C")
        form.get_by_label("Known condition (optional)").select_option(index=1)
        form.get_by_role("button", name="Create patient").click()
        pg.wait_for_selector("text=Test Person C was added.")
        pg.get_by_label("Filter patients by name").fill("person c")
        pg.get_by_role("link", name="Open Test Person C").wait_for()

    def medications():
        pg.goto(f"{BASE}/patient/{PID}/medications")
        pg.get_by_label("Medicine", exact=True).fill("Testdrug 10 mg")
        pg.get_by_role("button", name="Add record").click()
        pg.get_by_label("Stop date for Testdrug 10 mg").fill("2026-12-01")
        pg.get_by_role("listitem").filter(has_text="Testdrug 10 mg").get_by_role("button", name="Record as stopped").click()
        pg.wait_for_selector("text=to 2026-12-01")

    def acknowledge_alert():
        pg.goto(f"{BASE}/notifications")
        buttons = pg.get_by_role("button", name="Acknowledge")
        buttons.first.wait_for()
        before = buttons.count()
        with pg.expect_response(lambda r: r.url.endswith("/acknowledge") and r.request.method == "POST") as done:
            buttons.first.click()
        assert done.value.ok, f"not acknowledged: {done.value.status}"
        pg.wait_for_function(
            "n => [...document.querySelectorAll('button')].filter(b => b.textContent === 'Acknowledge').length < n",
            arg=before)

    def approve_action():
        pg.goto(f"{BASE}/patient/{PID}")
        pg.get_by_role("button", name="Show analysis pipeline").click()
        button = pg.get_by_role("button", name="Approve as clinician").first
        button.wait_for()
        with pg.expect_response(lambda r: "/alerts/actions/" in r.url and r.request.method == "POST") as done:
            button.click()
        assert done.value.ok, f"not approved: {done.value.status}"

    def emergency_contact():
        pg.goto(f"{BASE}/patient/{PID}/profile")
        pg.get_by_placeholder("Name").fill("Contact One")
        pg.get_by_placeholder("Phone number").fill("0000000000")
        pg.get_by_role("button", name="Add contact").click()
        pg.wait_for_selector("text=Contact One")
        pg.get_by_role("button", name="Delete").click()
        pg.wait_for_selector("text=Contact One", state="detached")

    def disease_detail():
        pg.goto(f"{BASE}/patient/{PID}/analysis")
        pg.get_by_role("button", name="Why was this considered?").first.click()
        pg.wait_for_selector("text=Retrieval method:")
        pg.locator("a[href*='/analysis/']").first.click()
        pg.wait_for_url("**/analysis/*")
        pg.wait_for_selector("h1")

    def knowledge_search():
        pg.goto(f"{BASE}/patient/{PID}/evidence")
        pg.get_by_placeholder("Search symptoms or conditions…").fill("tremor")
        pg.get_by_role("button", name="Search", exact=True).click()
        pg.wait_for_selector("text=/Parkinson|Essential tremor/i")

    def readings():
        pg.goto(f"{BASE}/patient/{PID}/longitudinal")
        pg.locator("input.w-32").fill("0.8")
        pg.get_by_role("button", name="Log reading").click()
        pg.wait_for_selector("text=Logged.")
        pg.get_by_label("Baseline value").fill("1.2")
        pg.get_by_label("Current value").fill("0.8")
        with pg.expect_response(lambda r: r.url.endswith("/longitudinal-metrics") and r.request.method == "POST") as saved:
            pg.get_by_role("button", name="Set values").click()
        assert saved.value.ok, f"baseline not saved: {saved.value.status}"

    def spiral():
        pg.goto(f"{BASE}/patient/{PID}/tests")
        area = pg.get_by_label("Spiral drawing area")
        area.scroll_into_view_if_needed()
        box = area.bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        pg.mouse.move(cx, cy)
        pg.mouse.down()
        for i in range(1, 181):
            a, r = i * math.pi / 30, i * box["width"] / 420
            pg.mouse.move(cx + r * math.cos(a), cy + r * math.sin(a))
            pg.wait_for_timeout(25)  # a real drawing takes seconds; an instant one is rejected
        pg.mouse.up()
        pg.get_by_role("button", name="Analyse").click()
        pg.wait_for_selector("text=/Saved to this patient|Not saved|Not measured/")

    def account():
        pg.goto(f"{BASE}/account")
        pg.get_by_label("Current password").fill("old-password-here")
        pg.get_by_label("New password", exact=True).fill("a-long-password-1")
        pg.get_by_label("Repeat new password").fill("a-long-password-2")
        pg.get_by_role("button", name="Change password").click()
        pg.wait_for_selector("text=do not match")

    def forgot_password():
        pg.goto(f"{BASE}/login")
        pg.get_by_role("link", name="Forgot password?").click()
        pg.wait_for_load_state("networkidle")        # typing before the page is live would be thrown away
        pg.get_by_label("Email").fill("someone@example.com")
        pg.get_by_role("button", name="Send reset link").click()
        pg.wait_for_selector("text=If that address has an account")
        pg.goto(f"{BASE}/reset-password")
        pg.wait_for_selector("text=only works from the link")

    for name, fn in [("models", models), ("account", account), ("forgot_password", forgot_password), ("report", report), ("assessment", assessment), ("chat", chat), ("monitoring", monitoring),
                     ("motor", motor), ("cohort", cohort), ("risk", risk),
                     ("create_patient", create_patient), ("medications", medications), ("acknowledge_alert", acknowledge_alert), ("approve_action", approve_action),
                     ("emergency_contact", emergency_contact), ("disease_detail", disease_detail), ("knowledge_search", knowledge_search),
                     ("readings", readings), ("spiral", spiral), ("research_sandbox", research_sandbox),
                     ("research_panels", research_panels), ("phone_layout", phone_layout), ("caregiver", caregiver)] + ([
                     ("caregiver_leaves", caregiver_leaves), ("register", register), ("change_password", change_password),
                     ("reset_password", reset_password), ("expired_session", expired_session), ("allergies", allergies),
                     ("consent", consent), ("export", export), ("pending_review", pending_review),
                     ("readable_timeline", readable_timeline), ("motion_upload", motion_upload),
                     ("voice_recording", voice_recording), ("medication_response", medication_response),
                     ("ml_lab", ml_lab), ("research_model_run", research_model_run),
                     ("nothing_to_go_on", nothing_to_go_on), ("urgent_without_ai", urgent_without_ai)] if DB else []):
        check(name, fn, pg)
    browser.close()

for r in results:
    print(*r)
print("page errors:", errors)
sys.exit(1 if errors or any(r[1] != "PASS" for r in results) else 0)
