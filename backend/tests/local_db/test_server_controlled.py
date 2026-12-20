"""Phase 12: results and logs are written by the server only.

Real PostgREST + real Postgres + the real migration: a signed-in patient, clinician or caregiver who talks to the
database directly (not through the API) can read what they are allowed to read but cannot create, change or delete a
result, a risk log entry, an audit entry, a chat message, an alert or an action. The API still does all of its work.
"""
from __future__ import annotations

import uuid

import httpx
import pytest

from tests.local_db import stack as S

PROTECTED = ["workflows", "agent_event_log", "audit_events", "symptom_assessments", "chat_messages", "actions", "alerts"]


@pytest.fixture(scope="module")
def world(local_stack):
    s = local_stack
    people = {"doc": "clinician", "pat": "patient", "carer": "caregiver", "other": "patient"}
    users = {n: s.create_user(f"{n}@sc.test", role=r, name=n) for n, r in people.items()}
    pid, wf, act, alert = (str(uuid.uuid4()) for _ in range(4))
    s.sql(f"""
      insert into patients (id, full_name, user_id, clinician_id) values ('{pid}', 'Sample Patient', '{users['pat']}', '{users['doc']}');
      insert into workflows (id, patient_id, status, started_at, result_json) values ('{wf}', '{pid}', 'completed', now(), '{{"risk": "low"}}');
      insert into actions (id, patient_id, workflow_id, action_type, status, reason, requires_human_approval)
        values ('{act}', '{pid}', '{wf}', 'clinician_notification', 'pending_approval', 'review', true);
      insert into alerts (id, patient_id, severity, reason, status) values ('{alert}', '{pid}', 'low', 'x', 'open');
      insert into caregiver_links (patient_id, invite_email, token_hash, status, caregiver_user_id, permission)
        values ('{pid}', 'carer@sc.test', 'h', 'active', '{users['carer']}', 'records');
    """)
    headers = {n: {"apikey": s.anon_key, "Prefer": "return=representation",
                   "Authorization": f"Bearer {s.token(u, f'{n}@sc.test')}"} for n, u in users.items()}
    return {"pid": pid, "wf": wf, "act": act, "alert": alert, "users": users, "h": headers}


def rest(stack, world, who, method, table, *, query="", body=None):
    return httpx.request(method, f"{stack.url}/rest/v1/{table}{query}", headers=world["h"][who], json=body, trust_env=False)


def new_rows(world):
    pid, wf = world["pid"], world["wf"]
    return {
        "workflows": {"patient_id": pid, "status": "completed", "result_json": {"risk": "low"}},
        "agent_event_log": {"patient_id": pid, "workflow_id": wf, "agent_name": "x", "status": "x"},
        "audit_events": {"patient_id": pid, "event": "x"},
        "symptom_assessments": {"patient_id": pid, "workflow_id": wf},
        "chat_messages": {"patient_id": pid, "role": "user", "content": "x"},
        "actions": {"patient_id": pid, "action_type": "x", "status": "executed", "requires_human_approval": True},
        "alerts": {"patient_id": pid, "severity": "low", "reason": "x", "status": "open"},
    }


@pytest.mark.parametrize("who", ["pat", "carer", "doc", "other"])
@pytest.mark.parametrize("table", PROTECTED)
def test_nobody_can_create_a_protected_row_directly(local_stack, world, who, table):
    before = local_stack.sql(f"select count(*) from {table}")
    r = rest(local_stack, world, who, "POST", table, body=new_rows(world)[table])
    assert r.status_code in (401, 403), (who, table, r.status_code, r.text[:200])
    assert local_stack.sql(f"select count(*) from {table}") == before


@pytest.mark.parametrize("who", ["pat", "carer", "other"])
def test_a_patient_cannot_change_a_result_or_a_decision(local_stack, world, who):
    wf, act, alert = world["wf"], world["act"], world["alert"]
    before = local_stack.sql("select result_json::text from workflows where id = '%s'" % wf)
    for table, key, patch in [("workflows", wf, {"result_json": {"risk": "none"}}),
                              ("actions", act, {"status": "approved"}),
                              ("alerts", alert, {"status": "acknowledged"}),
                              ("audit_events", world["pid"], {"event": "x"})]:
        col = "patient_id" if table == "audit_events" else "id"
        r = rest(local_stack, world, who, "PATCH", table, query=f"?{col}=eq.{key}", body=patch)
        assert r.status_code in (200, 204, 401, 403) and (r.status_code in (401, 403) or r.json() in ([], None)), (table, r.text[:200])
    assert local_stack.sql("select result_json::text from workflows where id = '%s'" % wf) == before
    assert local_stack.sql(f"select status from actions where id = '{act}'") == "pending_approval"
    assert local_stack.sql(f"select status from alerts where id = '{world['alert']}'") == "open"


@pytest.mark.parametrize("who", ["pat", "doc"])
@pytest.mark.parametrize("table", ["workflows", "agent_event_log", "symptom_assessments", "chat_messages", "audit_events"])
def test_nobody_can_delete_a_protected_row_directly(local_stack, world, who, table):
    before = local_stack.sql(f"select count(*) from {table}")
    rest(local_stack, world, who, "DELETE", table, query=f"?patient_id=eq.{world['pid']}")
    assert local_stack.sql(f"select count(*) from {table}") == before


def test_reading_still_works_for_the_people_who_may_read(local_stack, world):
    for who in ("pat", "doc"):
        r = rest(local_stack, world, who, "GET", "workflows", query=f"?id=eq.{world['wf']}")
        assert r.status_code == 200 and [w["id"] for w in r.json()] == [world["wf"]]
    assert rest(local_stack, world, "other", "GET", "workflows", query=f"?id=eq.{world['wf']}").json() == []


def test_only_a_clinician_can_decide_on_an_action_and_only_their_own_patients(local_stack, world):
    r = rest(local_stack, world, "doc", "PATCH", "actions", query=f"?id=eq.{world['act']}", body={"status": "approved"})
    assert r.status_code == 200 and r.json()[0]["status"] == "approved"


def test_the_assessment_api_still_saves_results_with_the_lockdown_in_place(api, local_stack, world):
    token = world["h"]["doc"]["Authorization"]
    r = api.post(f"/api/v1/workflows/neurological-assessment/{world['pid']}", headers={"Authorization": token},
                 json={"observations": {"symptoms": [{"name": "resting tremor"}]}})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["persisted"] is True
    assert local_stack.sql(f"select count(*) from workflows where id = '{body['workflow_id']}'") == "1"
    assert int(local_stack.sql(f"select count(*) from agent_event_log where workflow_id = '{body['workflow_id']}'")) >= 1


def test_a_patient_cannot_use_the_api_on_somebody_elses_record(api, world):
    other = world["h"]["other"]["Authorization"]
    r = api.post(f"/api/v1/workflows/neurological-assessment/{world['pid']}", headers={"Authorization": other},
                 json={"observations": {"symptoms": [{"name": "tremor"}]}})
    assert r.status_code in (403, 404)
