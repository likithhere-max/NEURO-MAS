"""Separate records and a patient-specific chat on the real API process, real queries and row-level security (23 Dec 2026).
The model is a local stand-in that records what it was sent. Invented people only."""
import json
import uuid

import httpx
import pytest

from tests.local_db.conftest import start_api
from tests.local_db.test_consent_end_to_end import FakeGemini, stored  # noqa: F401

FIRST = "I sometimes forget recent conversations. My left hand shakes when it is resting."
SECOND = "Today my left hand shakes more often and it is getting worse."


@pytest.fixture(scope="module")
def w(local_stack):
    s, g = local_stack, FakeGemini()
    a, b = s.create_user("hist-a@local.test", role="patient"), s.create_user("hist-b@local.test", role="patient")
    pa, pb = str(uuid.uuid4()), str(uuid.uuid4())
    s.sql(f"insert into patients (id, full_name, user_id) values ('{pa}', 'Asha Fictional', '{a}'), ('{pb}', 'Bela Fictional', '{b}')")
    s.sql(f"insert into medications (patient_id, name, active, schedule) values ('{pa}', 'Donepezil', true, '5 mg at night'), ('{pb}', 'Warfarin', true, '2 mg')")
    proc, url, _ = start_api(s, GEMINI_API_KEY="local-fake", GOOGLE_GEMINI_BASE_URL=g.url, REQUIRE_PATIENT_CONSENT="false",
                             PROTOTYPE_FICTIONAL_DATA_ONLY="true", AI_PROCESSING_ENABLED="true")
    api = httpx.Client(base_url=url + "/api/v1", timeout=90, trust_env=False)
    h = {n: {"Authorization": f"Bearer {s.token(u, f'hist-{n}@local.test')}"} for n, u in (("a", a), ("b", b))}
    yield type("W", (), dict(s=s, g=g, api=api, h=h, pa=pa, pb=pb))
    api.close()
    proc.terminate()
    proc.wait(timeout=10)
    g.server.shutdown()


def report(w, who, pid, text, **kw):
    r = w.api.post(f"/workflows/symptom-assessment/{pid}", headers=w.h[who], json={"free_text": text, **kw})
    assert r.status_code == 200, r.text[:300]
    return r.json()


def ask(w, who, pid, message):
    w.g.requests.clear()
    r = w.api.post(f"/patients/{pid}/chat", headers=w.h[who], json={"message": message})
    return r, next((json.loads(b)["contents"][0]["parts"][0]["text"] for k, b in w.g.requests if k == "chat"), "")


def test_two_reports_on_one_day_stay_two_records_and_the_chat_knows_both(w):
    one = report(w, "a", w.pa, FIRST)
    two = report(w, "a", w.pa, SECOND, quick_check={"worse": "yes", "walking": "no"})
    other = report(w, "b", w.pb, "My neck hurts and I feel giddy.")
    assert one["workflow"]["workflow_id"] != two["workflow"]["workflow_id"]
    rows = w.api.get(f"/workflows/symptom-assessment/{w.pa}/history", headers=w.h["a"]).json()
    assert [r["free_text"] for r in rows] == [SECOND, FIRST] == [r["reported_text"] for r in rows]
    assert [(r["number"], r["follow_up"]) for r in rows] == [(2, True), (1, False)] and rows[0]["created_at"] > rows[1]["created_at"]
    assert all(r["risk"]["category"] == "MEDIUM" and r["ai_review_status"] == "completed" for r in rows)
    assert rows[0]["extracted_json"]["quick_check"] == {"worse": "yes", "walking": "no"}
    # each opens on its own, with its own agents, risk and check
    for row, run in ((rows[1], one), (rows[0], two)):
        wf = w.api.get(f"/workflows/{row['workflow_id']}", headers=w.h["a"]).json()
        assert wf["risk"] == row["risk"] == run["workflow"]["risk"] and len(wf["agent_events"]) == 9 and wf["verification"]["ai"]["status"] == "completed"
    # the Monitoring Agent used the first report for the second
    lon = two["workflow"]["agent_results"]["longitudinal_agent"]
    assert lon["status"] == "completed" and lon["raw_payload"]["symptom_history"]["reported_again"]
    assert one["workflow"]["agent_results"]["longitudinal_agent"]["status"] == "insufficient_data"

    r, prompt = ask(w, "a", w.pa, "Compare my previous assessment with today's.")
    assert r.status_code == 200 and r.json()["answer_source"] == "ai_unverified"
    assert FIRST in prompt and SECOND in prompt and "## COMPARISON" in prompt and "Assessment 2" in prompt
    assert "giddy" not in prompt and "Warfarin" not in prompt and "Asha" not in prompt and "Donepezil" not in prompt     # not asked, not sent
    r, prompt = ask(w, "a", w.pa, "Which medicines am I taking?")
    assert "Donepezil" in prompt and "Warfarin" not in prompt
    r, prompt = ask(w, "a", w.pa, "And what did the monitoring agent observe?")
    assert "longitudinal agent" in prompt and "Which medicines am I taking?" in prompt                                    # the conversation goes with it
    r, prompt = ask(w, "a", w.pa, "What did the AI reviewer identify?")
    assert "## INDEPENDENT AI REVIEW" in prompt and "completed" in prompt
    assert other["workflow"]["patient_id"] == w.pb


def test_another_persons_record_cannot_be_reached(w):
    r, prompt = ask(w, "b", w.pa, "What did I report?")
    assert r.status_code == 404 and prompt == ""
    assert w.api.get(f"/workflows/symptom-assessment/{w.pa}/history", headers=w.h["b"]).json() == []


def test_old_merged_entries_are_shown_apart_and_left_as_they_are(w):
    """An entry written by the old screen holds the earlier text again; only what is shown changes."""
    merged = f"{SECOND}\n\nUpdate: My headache is mild."
    run = report(w, "a", w.pa, merged)
    row = w.api.get(f"/workflows/symptom-assessment/{w.pa}/history", headers=w.h["a"]).json()[0]
    assert row["free_text"] == merged and row["reported_text"] == "My headache is mild."
    assert w.s.sql(f"select free_text from symptom_assessments where workflow_id='{run['workflow']['workflow_id']}'") == merged


def test_ai_off_sends_nothing_and_answers_from_the_record(w):
    choice = w.api.put(f"/patients/{w.pa}/ai-consent", headers=w.h["a"], json={"granted": False})
    assert choice.status_code == 200
    r, prompt = ask(w, "a", w.pa, "Compare my last two assessments")
    body = r.json()
    assert prompt == "" and not w.g.requests and body["answer_source"] == "fixed_template" and "Comparison" in body["answer"]
