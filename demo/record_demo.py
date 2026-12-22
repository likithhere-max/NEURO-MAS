"""Records a captioned walk through the running demo (START_DEMO.bat first). Invented data only.
    python demo/record_demo.py <folder>        needs: pip install playwright; CHROME_PATH or an installed Chrome/Edge
Writes demo.webm and one screenshot per step."""
import os
import pathlib
import sys

from playwright.sync_api import sync_playwright

W = "http://127.0.0.1:3000"
OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "demo-video")
OUT.mkdir(parents=True, exist_ok=True)
JS = """t => { let d = document.getElementById('cap'); if (!d) { d = document.createElement('div'); d.id = 'cap';
 d.style.cssText = 'position:fixed;left:50%;top:14px;transform:translateX(-50%);z-index:99999;background:#1f1640;color:#fff;padding:12px 22px;border-radius:12px;font:600 19px system-ui;max-width:900px;text-align:center;box-shadow:0 6px 24px #0005';
 document.body.appendChild(d); } d.textContent = t; }"""
n = 0

with sync_playwright() as p:
    exe = os.environ.get("CHROME_PATH")
    b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch(channel="chrome")
    c = b.new_context(viewport={"width": 1366, "height": 800}, record_video_dir=str(OUT), record_video_size={"width": 1366, "height": 800})
    pg = c.new_page()
    pg.set_default_timeout(20000)

    def say(text, name, ms=4500, at=None):
        global n
        n += 1
        if at is not None:
            at.first.scroll_into_view_if_needed()
            pg.wait_for_timeout(400)
        pg.evaluate("() => document.getElementById('cap')?.remove()")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(OUT / f"{n:02d}-{name}.png"))
        pg.evaluate(JS, text)
        pg.wait_for_timeout(ms)

    def sign_in(label):
        pg.goto(W + "/login")
        pg.evaluate("sessionStorage.clear()")
        pg.goto(W + "/login")
        pg.get_by_role("button", name=label).wait_for()

    sign_in("Patient: Asha")
    say("NEURO-MAS: decision support for neurology. A student prototype, invented patients only.", "sign-in")
    pg.get_by_role("button", name="Patient: Asha").click()
    pg.wait_for_url(W + "/")
    pg.wait_for_timeout(1500)
    say("1. The patient's own dashboard: walking speed has been falling for weeks.", "patient-dashboard")
    pg.get_by_role("link", name="Assess symptoms").first.click()
    pg.get_by_text("AI processing is off").wait_for()
    say("2. Without the patient's consent, nothing is sent to an AI service. The app says so.", "ai-status")
    pg.get_by_role("link", name="See or change this choice").click()
    card = pg.locator("#ai-consent")
    card.wait_for()
    pg.wait_for_timeout(800)
    say("3. Consent is a separate choice: what is sent, what masking cannot hide, how to withdraw.", "consent", 6000, card)
    pg.go_back()
    pg.get_by_role("button", name="Use the demo example").click()
    say("4. Symptoms in the patient's own words.", "symptoms", 4500)
    pg.get_by_role("button", name="Analyze Symptoms").or_(pg.get_by_role("button", name="Update Assessment")).click()
    pg.get_by_label("Unreviewed result").wait_for()
    say("5. The orchestrator runs nine internal agents, some side by side.", "agents", 5500, pg.get_by_text("How the agents worked together"))
    say("6. The result: the patient's words, conditions to consider, sources. Not a diagnosis.", "result", 7000, pg.get_by_label("Unreviewed result"))
    say("7. A real rule: levodopa and risperidone work against each other.", "medication", 5000, pg.get_by_text("Medication safety"))
    pg.goto(W + "/")
    pg.get_by_role("link", name="AI assistant").first.click()
    pg.get_by_placeholder("Ask about your assessment").fill("What did the assessment find?")
    pg.get_by_role("button", name="Send").click()
    pg.get_by_text("not a diagnosis").first.wait_for()
    say("8. Chat. Without consent it answers from the record, in fixed sentences, and says so.", "chat", 6000)
    pg.goto(W + "/")
    pg.get_by_role("link", name="Assess symptoms").first.click()
    pg.locator("textarea").first.fill("My face is drooping and I cannot speak properly")
    pg.get_by_role("button", name="Update Assessment").click()
    pg.get_by_text("What you described can be a sign of an emergency").wait_for()
    pg.get_by_label("Unreviewed result").wait_for()
    say("9. Emergency wording is caught by fixed rules first. It never waits for an AI.", "emergency", 6000,
        pg.get_by_text("What you described can be a sign of an emergency"))
    sign_in("Clinician: Dr. Demo")
    pg.get_by_role("button", name="Clinician: Dr. Demo").click()
    pg.wait_for_url(W + "/")
    pg.wait_for_timeout(1500)
    say("10. The clinician sees the critical alert at once.", "clinician", 5000)
    pg.get_by_role("link", name="Open patient record").click()
    pg.wait_for_timeout(1500)
    pg.get_by_role("link", name="Monitoring").first.click()
    pg.get_by_text("Worsening signal").wait_for()
    say("11. Monitoring compares a patient only with their own history.", "monitoring", 5500)
    pg.get_by_role("link", name="Notifications").first.click()
    pg.wait_for_timeout(1500)
    say("12. A person decides: proposed steps wait for a clinician's approval.", "approval", 5500)
    video = pg.video.path()
    c.close()
    b.close()
pathlib.Path(video).replace(OUT / "demo.webm")
print("ok", n, "steps")
