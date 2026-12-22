"""Clicks through the Expo demo in a real browser and fails on anything broken. Needs: both demo servers running,
`pip install playwright`, and Chrome (CHROME_PATH) or `playwright install chromium`.

    python demo/walkthrough.py [screenshot-folder]
"""
import os
import pathlib
import sys

from playwright.sync_api import expect, sync_playwright

WEB = os.environ.get("DEMO_WEB_ORIGIN", "http://127.0.0.1:3000")
shots = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "demo-shots")
shots.mkdir(parents=True, exist_ok=True)
problems: list[str] = []
results: list[tuple[str, str]] = []
outside: set[str] = set()      # addresses the pages tried to reach beyond this computer (blocked, as with no internet)


def open_browser(p):
    """An installed browser if there is one (Windows always has Edge), else Playwright's own."""
    if os.environ.get("CHROME_PATH"):
        return p.chromium.launch(executable_path=os.environ["CHROME_PATH"])
    for channel in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=channel)
        except Exception:  # noqa: BLE001 -- not installed: try the next one
            pass
    return p.chromium.launch()


def step(name, fn):
    try:
        fn()
        results.append(("PASS", name))
    except Exception as exc:  # noqa: BLE001 -- report every step
        results.append(("FAIL", f"{name}: {str(exc).splitlines()[0][:200]}"))


with sync_playwright() as p:
    browser = open_browser(p)

    def offline(route):
        url = route.request.url
        if url.startswith(("http://127.0.0.1:", "http://localhost:", "data:", "blob:")):
            return route.continue_()
        outside.add(url.split("?")[0][:120])
        return route.abort()

    def new_page():
        video = {"record_video_dir": os.environ["DEMO_VIDEO"], "record_video_size": {"width": 1366, "height": 860}} if os.environ.get("DEMO_VIDEO") else {}
        context = browser.new_context(viewport={"width": 1366, "height": 860}, **video)
        context.route("**/*", offline)
        page = context.new_page()
        page.set_default_timeout(15000)
        page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
        page.on("response", lambda r: r.status >= 400 and problems.append(f"{r.status} {r.url}"))
        page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text[:200]}"))
        return page

    def shot(page, name, full=True):
        page.wait_for_timeout(700)
        page.screenshot(path=str(shots / f"{name}.png"), full_page=full)

    patient = new_page()

    def patient_login():
        patient.goto(f"{WEB}/login")
        expect(patient.get_by_text("Offline demo")).to_be_visible()
        shot(patient, "01-login")
        patient.get_by_role("button", name="Patient: Asha").click()
        patient.wait_for_url(f"{WEB}/")
        shot(patient, "02-patient-home")

    def assess():
        patient.get_by_role("link", name="Report new symptoms").first.click()
        patient.get_by_role("button", name="Use the demo example").click()
        patient.get_by_role("button", name="Analyze Symptoms").click()
        expect(patient.get_by_text("Conditions a clinician could consider")).to_be_visible()
        expect(patient.get_by_text("AI verification was not completed").first).to_be_visible()      # fixed text, never presented as AI-checked
        expect(patient.locator('[data-agent="medication_safety_agent"]')).to_have_attribute("data-status", "completed")
        expect(patient.get_by_text("built-in phrase reader")).to_be_visible()
        expect(patient.get_by_text("not a validated medical measure").or_(patient.get_by_text("Risk could not be assessed"))).to_be_visible()
        shot(patient, "03-result")

    def replay():
        patient.get_by_role("button", name="Replay step by step").click()
        expect(patient.get_by_text("Replay, slowed down")).to_be_visible()
        expect(patient.locator('[data-agent="personalization_agent"]')).to_have_attribute("data-status", "waiting")
        expect(patient.locator('[data-agent="personalization_agent"]')).to_have_attribute("data-status", "completed")

    def history():
        patient.get_by_role("button", name="Back to overview").click()
        shot(patient, "04-patient-record")
        patient.get_by_role("navigation", name="Patient sections").get_by_role("link", name="Records").click()
        expect(patient.get_by_text("right hand shakes").first).to_be_visible()
        shot(patient, "05-history")

    doctor = new_page()

    def doctor_login():
        doctor.goto(f"{WEB}/login")
        doctor.get_by_role("button", name="Clinician: Dr. Demo").click()
        doctor.wait_for_url(f"{WEB}/")
        expect(doctor.get_by_label("Showing patient")).to_be_visible()
        shot(doctor, "06-clinician-home")

    def doctor_case():
        doctor.get_by_role("link", name="Open patient record").click()
        expect(doctor.get_by_text("Asha Demo (synthetic)").first).to_be_visible()
        shot(doctor, "07-clinician-case")

    def doctor_approves():
        doctor.get_by_role("link", name="Notifications").first.click()
        doctor.get_by_role("button", name="Approve").first.click()
        expect(doctor.get_by_text("Nothing is waiting")).to_be_visible()
        shot(doctor, "07b-approved")
        doctor.go_back()
        expect(doctor.get_by_role("link", name="Medications").first).to_be_visible()

    def emergency():
        patient.goto(f"{WEB}/")
        patient.get_by_role("link", name="Report new symptoms").first.click()
        patient.get_by_role("textbox").first.fill("My face is drooping and I cannot speak properly")
        patient.get_by_role("button", name="Analyze Symptoms").click()
        expect(patient.get_by_role("alert").filter(has_text="emergency").first).to_be_visible()
        expect(patient.get_by_text("What was described can be a sign of an emergency").first).to_be_visible()
        shot(patient, "09-emergency")

    def chat():
        patient.goto(f"{WEB}/")
        patient.get_by_role("link", name="AI assistant").first.click()
        patient.get_by_placeholder("Ask about your assessment").fill("What did the assessment find?")
        patient.get_by_role("button", name="Send").click()
        expect(patient.get_by_text("not a diagnosis").first).to_be_visible()
        shot(patient, "10-chat")

    def saved_entry():
        doctor.get_by_role("link", name="Open patient record").or_(doctor.get_by_role("link", name="Overview")).first.click()
        doctor.get_by_role("link", name="Open assessment").first.click()
        expect(doctor.get_by_role("region", name="What was reported")).to_be_visible()
        expect(doctor.get_by_text("Longitudinal / Biomarker Agent")).to_be_visible()      # the Monitoring agent still runs
        expect(doctor.get_by_role("link", name="Monitoring", exact=True)).to_have_count(0)
        shot(doctor, "11-saved-assessment")


    def consent():
        patient.goto(f"{WEB}/")
        patient.get_by_role("link", name="Report new symptoms").first.click()
        patient.get_by_role("link", name="AI settings").click()
        expect(patient.get_by_text("That is a server setting, not consent.")).to_be_visible()
        expect(patient.get_by_text("External AI is switched off on this server.")).to_be_visible()
        shot(patient, "12-consent")

    def doctor_tabs():
        doctor.get_by_role("link", name="Medications").first.click()
        expect(doctor.get_by_text("levodopa").first).to_be_visible()
        shot(doctor, "08-medications")

    for name, fn in [("patient signs in with one click", patient_login), ("symptoms run through the agents", assess),
                     ("pipeline replays stage by stage", replay), ("result is kept in the record", history),
                     ("clinician signs in", doctor_login), ("clinician opens the case", doctor_case),
                     ("clinician approves the proposed step", doctor_approves),
                     ("clinician sees medications", doctor_tabs),
                     ("clinician opens one saved assessment", saved_entry), ("chat answers from the record", chat),
                     ("the consent choice is explained", consent),
                     ("stroke warning signs are flagged as an emergency", emergency)]:
        step(name, fn)
    for page in (patient, doctor):
        page.context.close()           # writes the video, if one was asked for
    browser.close()

for state, name in results:
    print(state, name)
for line in problems:
    print("PROBLEM", line)
for line in sorted(outside):
    print("PROBLEM needs the internet:", line)
sys.exit(1 if problems or outside or any(s == "FAIL" for s, _ in results) else 0)
