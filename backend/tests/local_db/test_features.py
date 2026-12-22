"""The endpoints added or changed for the release candidate, on the real app + real queries + real row-level security."""
from __future__ import annotations

import json
import uuid

import httpx
import pytest

from tests.local_db import stack as S
from tests.local_db.conftest import start_api


@pytest.fixture(scope="module")
def ids(local_stack):
    s = local_stack
    people = {"doc": "clinician", "doc2": "clinician", "pat": "patient", "carer": "caregiver"}
    users = {n: s.create_user(f"{n}@local.test", role=r, name=n) for n, r in people.items()}
    pid, wf = str(uuid.uuid4()), str(uuid.uuid4())
    s.sql(f"""
      insert into patients (id, full_name, user_id, clinician_id, created_at) values
        ('{pid}', 'Asha 100% Rao', '{users['pat']}', '{users['doc']}', '2026-01-01'),
        ('{uuid.uuid4()}', 'Binu Newer', null, '{users['doc']}', '2026-06-01'),
        ('{uuid.uuid4()}', 'Someone Else', null, '{users['doc2']}', '2026-07-01');
      insert into conditions (patient_id, disease_id, preferred_name) values ('{pid}', 'd1', 'One'), ('{pid}', 'd2', 'Two');
      insert into workflows (id, patient_id, status, started_at, result_json) values
        ('{wf}', '{pid}', 'completed', now(), '{{"persist_state": "complete"}}');
      insert into actions (patient_id, workflow_id, action_type, status, reason) values
        ('{pid}', '{wf}', 'clinician_notification', 'pending_approval', 'review the change');
      insert into caregiver_links (patient_id, invite_email, token_hash, status, caregiver_user_id, permission) values
        ('{pid}', 'carer@local.test', 'SECRET-TOKEN-HASH', 'active', '{users['carer']}', 'records');
    """)
    headers = {n: {"Authorization": f"Bearer {s.token(u, f'{n}@local.test')}"} for n, u in users.items()}
    return {"pid": pid, "wf": wf, "users": users, "h": headers}


def url(ids, tail=""):
    return f"/api/v1/patients/{ids['pid']}{tail}"


def test_patient_list_batches_conditions_searches_and_pages(api, ids):
    doc = ids["h"]["doc"]
    everyone = api.get("/api/v1/patients", headers=doc).json()
    assert [p["full_name"] for p in everyone] == ["Binu Newer", "Asha 100% Rao"]           # newest first, own only
    assert sorted(everyone[1]["conditions"]) == ["One", "Two"] and everyone[1]["created_at"].startswith("2026-01-01")
    assert [p["full_name"] for p in api.get("/api/v1/patients?q=asha", headers=doc).json()] == ["Asha 100% Rao"]
    assert [p["full_name"] for p in api.get("/api/v1/patients?q=100%25", headers=doc).json()] == ["Asha 100% Rao"]
    assert api.get("/api/v1/patients?q=%25%25%25", headers=doc).json() == []                # a wildcard is just text
    assert api.get("/api/v1/patients?q=Someone", headers=doc).json() == []                  # search cannot widen access
    pages = [api.get(f"/api/v1/patients?limit=1&offset={i}", headers=doc).json() for i in range(3)]
    assert [len(p) for p in pages] == [1, 1, 0] and pages[0][0]["id"] != pages[1][0]["id"]
    assert api.get("/api/v1/patients?limit=0", headers=doc).status_code == 422


def test_allergies_can_be_read_back(api, ids):
    pat = ids["h"]["pat"]
    assert api.get(url(ids, "/allergies"), headers=pat).json() == []
    assert api.post(url(ids, "/allergies"), headers=pat, json={"substance": "penicillin"}).status_code == 200
    assert [a["substance"] for a in api.get(url(ids, "/allergies"), headers=ids["h"]["doc"]).json()] == ["penicillin"]
    assert api.get(url(ids, "/allergies"), headers=ids["h"]["doc2"]).status_code == 404


def test_consent_is_never_assumed_and_changes_are_recorded(api, local_stack, ids):
    pat = ids["h"]["pat"]
    first = api.get(url(ids, "/ai-consent"), headers=pat).json()
    assert first["status"] == "not_granted" and first["recorded_at"] is None
    assert first["enforced"] is True and first["external_processing_mode"] == "redacted"   # the shipped defaults
    assert api.put(url(ids, "/ai-consent"), headers=pat,
                   json={"granted": True, "text_version": first["text"]["version"]}).status_code == 200
    after = api.get(url(ids, "/ai-consent"), headers=pat).json()
    assert after["status"] == "granted" and after["recorded_by_you"] is True and after["recorded_at"]
    assert api.put(url(ids, "/ai-consent"), headers=pat, json={"granted": False}).status_code == 200
    assert api.get(url(ids, "/ai-consent"), headers=pat).json()["status"] == "not_granted"
    events = [e for e in api.get(url(ids, "/timeline"), headers=pat).json() if e["event"] == "ai_consent_changed"]
    assert [e["detail"]["granted"] for e in events] == [True, False]


def test_pending_review_list_and_approval(api, local_stack, ids):
    doc = ids["h"]["doc"]
    assert api.get("/api/v1/alerts/actions/pending", headers=ids["h"]["pat"]).status_code == 403
    assert api.get("/api/v1/alerts/actions/pending", headers=ids["h"]["doc2"]).json() == []
    [item] = api.get("/api/v1/alerts/actions/pending", headers=doc).json()
    assert item["patient_name"] == "Asha 100% Rao" and item["reason"] == "review the change" and item["raised_at"]
    done = api.post(f"/api/v1/alerts/actions/{item['action_id']}/approve", headers=doc).json()
    assert done["status"] == "approved"                      # approval is not execution and not delivery
    assert api.get("/api/v1/alerts/actions/pending", headers=doc).json() == []
    assert api.post(f"/api/v1/alerts/actions/{item['action_id']}/approve", headers=doc).status_code == 404
    events = [e["event"] for e in api.get(url(ids, "/timeline"), headers=doc).json()]
    assert "action_approved" in events


def test_an_approval_stored_the_old_way_is_shown_as_approved(api, local_stack, ids):
    local_stack.sql(f"update actions set status = 'executed', approved_by = '{ids['users']['doc']}' where patient_id = '{ids['pid']}'")
    shown = api.get(f"/api/v1/workflows/{ids['wf']}", headers=ids["h"]["doc"]).json()["actions"]
    assert [a["status"] for a in shown] == ["approved"]


def test_export_is_complete_recorded_and_restricted(api, local_stack, ids):
    r = api.get(url(ids, "/export"), headers=ids["h"]["pat"])
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store" and "attachment" in r.headers["content-disposition"]
    body = r.json()
    assert body["patient"]["id"] == ids["pid"] and body["not_available"] == []
    for table in ("conditions", "allergies", "medications", "workflows", "actions", "audit_events", "caregiver_links"):
        assert table in body["records"]
    stored = int(local_stack.sql(f"select count(*) from conditions where patient_id = '{ids['pid']}'"))
    assert len(body["records"]["conditions"]) == stored == 2
    assert "SECRET-TOKEN-HASH" not in r.text                               # the invitation hash never leaves
    assert "record_exported" in [e["event"] for e in api.get(url(ids, "/timeline"), headers=ids["h"]["pat"]).json()]
    for who in ("doc2", "carer"):                                          # caregivers get their view, not the record
        assert api.get(url(ids, "/export"), headers=ids["h"][who]).status_code == 404
    assert api.get("/api/v1/patients/not-a-uuid/export", headers=ids["h"]["pat"]).status_code == 404


def test_export_is_not_cut_short_by_the_database_row_cap(api, local_stack, ids):
    local_stack.sql(f"insert into metric_readings (patient_id, metric, value) "
                    f"select '{ids['pid']}', 'steps', g from generate_series(1, 2300) g")
    body = api.get(url(ids, "/export"), headers=ids["h"]["doc"]).json()
    assert len(body["records"]["metric_readings"]) == 2300


def test_export_is_rate_limited(api, ids):
    codes = [api.get(url(ids, "/export"), headers=ids["h"]["doc"]).status_code for _ in range(4)]
    assert 429 in codes


def test_session_identity_reports_the_role_from_the_database(api, ids):
    assert api.get("/api/v1/whoami", headers=ids["h"]["doc"]).json()["role"] == "clinician"
    assert api.get("/api/v1/whoami", headers=ids["h"]["pat"]).json()["role"] == "patient"
    assert api.get("/api/v1/whoami").status_code == 401


@pytest.mark.parametrize("method,path", [("GET", "/api/v1/agents/status"), ("GET", "/api/v1/knowledge/diseases"),
                                         ("GET", "/api/v1/knowledge/diseases/x"), ("POST", "/api/v1/knowledge/search")])
def test_reference_endpoints_need_a_session(api, local_stack, ids, method, path):
    body = {"query": "tremor"} if method == "POST" else None
    assert api.request(method, path, json=body).status_code == 401
    expired = local_stack.token(ids["users"]["pat"], "pat@local.test", ttl=-3600)
    assert api.request(method, path, json=body, headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    assert api.request(method, path, json=body, headers=ids["h"]["pat"]).status_code in (200, 404)


def test_tokens_from_another_issuer_or_key_are_refused(api, local_stack, ids):
    other = S.LocalStack()                                     # different signing key, never started
    for token in (local_stack.token(ids["users"]["pat"], "pat@local.test", issuer="https://elsewhere.example/auth/v1"),
                  other.token(ids["users"]["pat"], "pat@local.test", issuer=f"{local_stack.url}/auth/v1"),
                  local_stack.anon_key, local_stack.secret_key):
        assert api.get("/api/v1/patients", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_without_the_privacy_migration_consent_reads_as_unavailable():
    if S.missing_requirement():
        pytest.skip(f"local database tests need: {S.missing_requirement()}")
    stack = S.LocalStack(migrations=[m for m in S.MIGRATIONS if m != "migration_phase2_privacy"]).start()
    proc = None
    try:
        user = stack.create_user("p@local.test", role="patient")
        pid = str(uuid.uuid4())
        stack.sql(f"insert into patients (id, full_name, user_id) values ('{pid}', 'p', '{user}')")
        proc, base, _log = start_api(stack)
        headers = {"Authorization": f"Bearer {stack.token(user, 'p@local.test')}"}
        got = httpx.get(f"{base}/api/v1/patients/{pid}/ai-consent", headers=headers, trust_env=False).json()
        assert got["status"] == "unavailable" and got["recorded_at"] is None
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=10)
        stack.stop()


def test_an_assessment_is_saved_with_its_inputs(api, local_stack, ids):
    """Found by the browser run: the inputs are written with a column the reconstructed schema lacked."""
    pid = ids["pid"]
    r = api.post(f"/api/v1/workflows/neurological-assessment/{pid}", headers=ids["h"]["doc"],
                 json={"observations": {"symptoms": [{"name": "resting tremor"}], "caregiver_notes": "slower"}})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["persisted"] is True and body["observations_saved"] is True
    stored = local_stack.sql(f"select count(*) from observations where workflow_id = '{body['workflow_id']}'")
    assert stored == "2"
    assert api.get(f"/api/v1/workflows/{body['workflow_id']}", headers=ids["h"]["doc"]).status_code == 200


def test_a_failed_input_write_does_not_swallow_an_emergency(api, local_stack, ids):
    local_stack.sql("revoke insert on public.observations from authenticated")
    try:
        r = api.post(f"/api/v1/workflows/neurological-assessment/{ids['pid']}", headers=ids["h"]["doc"],
                     json={"observations": {"symptoms": [{"name": "sudden face drooping and cannot speak"}]}})
    finally:
        local_stack.sql("grant insert on public.observations to authenticated")
    assert r.status_code == 200, r.text[:300]
    assert r.json()["is_emergency"] is True and r.json()["observations_saved"] is False
