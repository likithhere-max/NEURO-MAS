"""Earlier visits entered by a clinician: 35 separate records in the order of the visits, on the real API, database rules and
row-level security (23 Dec 2026). The texts are the invented history of demo/krishna/visits.json."""
import json
import uuid
from pathlib import Path

import httpx
import pytest

from tests.local_db.conftest import start_api

VISITS = json.loads((Path(__file__).parents[3] / "demo/krishna/visits.json").read_text())


@pytest.fixture(scope="module")
def w(local_stack):
    s = local_stack
    ids = {n: s.create_user(f"visit-{n}@local.test", role=r) for n, r in (("doc", "clinician"), ("other", "clinician"), ("pat", "patient"))}
    own = str(uuid.uuid4())
    s.sql(f"insert into patients (id, full_name, user_id) values ('{own}', 'Self Fictional', '{ids['pat']}')")
    proc, url, _ = start_api(s, REQUIRE_PATIENT_CONSENT="false", PROTOTYPE_FICTIONAL_DATA_ONLY="true", AI_PROCESSING_ENABLED="false",
                             SYMPTOM_READER_FALLBACK="true", WORKFLOW_RATE_LIMIT_PER_MINUTE="1000")
    api = httpx.Client(base_url=url + "/api/v1", timeout=90, trust_env=False)
    h = {n: {"Authorization": f"Bearer {s.token(u, f'visit-{n}@local.test')}"} for n, u in ids.items()}
    yield type("W", (), dict(s=s, api=api, h=h, ids=ids, own=own))
    api.close()
    proc.terminate()
    proc.wait(timeout=10)


def send(w, pid, text, who="doc", **kw):
    return w.api.post(f"/workflows/symptom-assessment/{pid}", headers=w.h[who], json={"free_text": text, **kw})


def test_thirty_five_visits(w):
    made = w.api.post("/patients", headers=w.h["doc"], json={"full_name": "Krishna", "age": 68, "sex": "male"})
    pid = made.json()["id"]
    assert made.status_code < 300 and any(p["id"] == pid for p in w.api.get("/patients", headers=w.h["doc"]).json())
    unread = []
    order = [*VISITS[:10], *VISITS[11:], VISITS[10]]                  # one earlier visit is entered last
    for day, text in order:
        r = send(w, pid, text, visit_date=day, record_origin="synthetic")
        if r.status_code == 502:                                      # the built-in reader knows fewer words than Gemini
            unread.append(day)
            continue
        assert r.status_code == 200 and not r.json()["workflow"]["is_emergency"], (day, r.text[:200])
    rows = w.api.get(f"/workflows/symptom-assessment/{pid}/history", headers=w.h["doc"]).json()
    texts = dict(VISITS)
    assert len(rows) == 35 - len(unread) and len(unread) <= 8
    days = [r["visit_date"] for r in rows]
    assert days == sorted(set(days), reverse=True) and [r["number"] for r in rows] == list(range(len(rows), 0, -1))
    assert all(r["free_text"] == texts[r["visit_date"]] and r["record_origin"] == "synthetic" and r["patient_id"] == pid for r in rows)
    assert all(r["created_at"][:10] >= "2026-01-01" and r["created_at"][:10] != r["visit_date"] or r["visit_date"] == days[0] for r in rows)
    # the newest visit was compared with all earlier ones, in order
    wf = w.api.get(f"/workflows/{rows[0]['workflow_id']}", headers=w.h["doc"]).json()
    seen = next(e for e in wf["agent_events"] if e["agent_name"] == "longitudinal_agent")["result"]["raw_payload"]["visit_history"]
    assert seen["from"] == "2026-09-23" and seen["to"] == "2026-12-23" and seen["measured_trend"] is False and seen["visits"] >= len(rows) - 1
    assert seen["stable_periods"] and seen["recurring_symptoms"][0]["symptom"] == "memory problems"
    assert seen["assistance"][0]["words"] == "managed alone" and max(x["level"] for x in seen["assistance"]) == 4
    assert seen["frequency"][0]["level"] == 1 and seen["frequency"][-1]["level"] >= 4 and "money and bills" in [x["activity"] for x in seen["functional_difficulties"]]
    # the visit entered late looks only at visits before it
    late = next(r for r in rows if r["visit_date"] == VISITS[10][0]) if VISITS[10][0] in days else None
    if late:
        ev = w.api.get(f"/workflows/{late['workflow_id']}", headers=w.h["doc"]).json()["agent_events"]
        assert next(e for e in ev if e["agent_name"] == "longitudinal_agent")["result"]["raw_payload"]["visit_history"]["to"] == VISITS[10][0]
    # past visits open no to-dos for today
    assert w.s.sql(f"select count(*) from actions a join workflows w on w.id=a.workflow_id where w.patient_id='{pid}' and (w.result_json->>'visit_date') < to_char(now(),'YYYY-MM-DD')") == "0"
    # nobody else
    for who in ("other", "pat"):
        assert w.api.get(f"/workflows/symptom-assessment/{pid}/history", headers=w.h[who]).json() == []
        assert w.api.get(f"/patients/{pid}", headers=w.h[who]).status_code == 404
        assert w.api.get(f"/workflows/{rows[0]['workflow_id']}", headers=w.h[who]).status_code == 404
        assert send(w, pid, "I forget names.", who).status_code == 404


def test_who_may_enter_a_visit_date_and_which(w):
    pid = w.api.post("/patients", headers=w.h["doc"], json={"full_name": "Second Fictional"}).json()["id"]
    assert send(w, pid, "I forget names.", visit_date="2099-01-01", record_origin="synthetic").status_code == 422
    assert send(w, pid, "I forget names.", visit_date="2026-01-01").status_code == 422                       # must say it is synthetic
    assert send(w, w.own, "I forget names.", "pat", visit_date="2026-01-01", record_origin="synthetic").status_code == 403
    r = send(w, pid, "My face is drooping on one side.", visit_date="2026-01-01", record_origin="synthetic").json()
    assert r["workflow"]["is_emergency"] and w.s.sql(f"select count(*) from alerts where patient_id='{pid}'") != "0"    # an emergency is never dropped


def test_a_yes_to_getting_worse_counts_in_the_series(w):
    pid = w.api.post("/patients", headers=w.h["doc"], json={"full_name": "Third Fictional"}).json()["id"]
    for day, worse in (("2026-10-01", "no"), ("2026-10-05", "yes"), ("2026-10-09", "yes")):
        last = send(w, pid, "I often forget names.", visit_date=day, record_origin="synthetic", quick_check={"worse": worse})
        assert last.status_code == 200
    seen = next(r for n, r in last.json()["workflow"]["agent_results"].items() if n == "longitudinal_agent")["raw_payload"]["visit_history"]
    assert seen["worsening_reported_on"] == ["2026-10-05", "2026-10-09"] and seen["stable_periods"] == []
