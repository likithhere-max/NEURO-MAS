"""
Cross-patient access against the real app, the real queries and real row-level security (local database stack).

Every API route that names a patient (or a workflow, action or alert belonging to one) is called by another patient and
by a clinician who does not treat them. Nothing of the first patient's may come back, and nothing of theirs may change.
Sign-in is a stand-in (see stack.py); a pass says nothing about the live project's own configuration.
"""
from __future__ import annotations

import json
import re
import uuid

import httpx
import pytest

CANARY = "CANARY-7f3a"
TABLES = ["patients", "conditions", "allergies", "medications", "longitudinal_metrics", "metric_readings", "observations",
          "workflows", "agent_event_log", "audit_events", "actions", "alerts", "symptom_assessments", "chat_messages",
          "caregiver_links", "emergency_contacts"]


@pytest.fixture(scope="module")
def world(local_stack):
    s = local_stack
    ids = {k: str(uuid.uuid4()) for k in ("pid", "other_pid", "workflow", "action", "alert", "med", "link", "contact")}
    people = {"owner": "patient", "clinician": "clinician", "intruder_patient": "patient",
              "intruder_clinician": "clinician"}
    users = {n: s.create_user(f"{n}@local.test", role=r, name=n) for n, r in people.items()}
    s.sql(f"""
      insert into patients (id, full_name, age, user_id, clinician_id, external_ai_consent) values
        ('{ids['pid']}', '{CANARY} name', 61, '{users['owner']}', '{users['clinician']}', false),
        ('{ids['other_pid']}', 'Other person', 50, '{users['intruder_patient']}', '{users['intruder_clinician']}', false);
      insert into conditions (patient_id, disease_id, preferred_name) values ('{ids['pid']}', 'd1', '{CANARY} condition');
      insert into allergies (patient_id, substance) values ('{ids['pid']}', '{CANARY} allergy');
      insert into medications (id, patient_id, name) values ('{ids['med']}', '{ids['pid']}', '{CANARY} medicine');
      insert into metric_readings (patient_id, metric, value) values ('{ids['pid']}', '{CANARY} metric', 1);
      insert into observations (patient_id, modality, payload) values
        ('{ids['pid']}', 'report', '{{"kind": "lab_report", "filename": "{CANARY}.pdf"}}');
      insert into workflows (id, patient_id, trigger_reason, status, started_at, result_json) values
        ('{ids['workflow']}', '{ids['pid']}', '{CANARY} reason', 'completed', now(), '{{"persist_state": "complete"}}');
      insert into agent_event_log (workflow_id, patient_id, agent_name, status, result_json) values
        ('{ids['workflow']}', '{ids['pid']}', 'risk', 'ok', '{{"note": "{CANARY}"}}');
      insert into audit_events (patient_id, workflow_id, event, detail_json) values
        ('{ids['pid']}', '{ids['workflow']}', '{CANARY} event', '{{}}');
      insert into actions (id, patient_id, workflow_id, action_type, status, reason) values
        ('{ids['action']}', '{ids['pid']}', '{ids['workflow']}', 'clinician_notification', 'pending_approval', '{CANARY}');
      insert into alerts (id, patient_id, severity, reason) values ('{ids['alert']}', '{ids['pid']}', 'high', '{CANARY} alert');
      insert into symptom_assessments (patient_id, workflow_id, free_text) values
        ('{ids['pid']}', '{ids['workflow']}', '{CANARY} symptoms');
      insert into chat_messages (patient_id, role, content) values ('{ids['pid']}', 'user', '{CANARY} chat');
      insert into caregiver_links (id, patient_id, invite_email, token_hash) values
        ('{ids['link']}', '{ids['pid']}', '{CANARY}@local.test', '{uuid.uuid4().hex}');
      insert into emergency_contacts (id, patient_id, name, phone) values
        ('{ids['contact']}', '{ids['pid']}', '{CANARY} contact', '+91 90000 00000');
    """)
    return {**ids, "users": users,
            "headers": {n: {"Authorization": f"Bearer {s.token(u, f'{n}@local.test')}"} for n, u in users.items()}}


def snapshot(stack, w) -> str:
    """Everything stored about the first patient, as the database owner sees it."""
    parts = [f"select '{t}', coalesce(json_agg(to_jsonb(x) order by to_jsonb(x)::text), '[]') from public.{t} x "
             f"where {'id' if t == 'patients' else 'patient_id'} = '{w['pid']}'" for t in TABLES]
    return stack.sql(" union all ".join(parts) + " order by 1")


POINTS = [[i / 50, i % 3, 0] for i in range(20)]
BODIES: dict[tuple[str, str], object] = {
    ("PATCH", "/caregiver/links/{link_id}"): {"notify": "off"},
    ("PATCH", "/patients/{patient_id}/caregivers/{link_id}"): {"permission": "records"},
    ("PATCH", "/patients/{patient_id}/medications/{medication_id}"): {"stopped_on": "2026-01-01"},
    ("POST", "/alerts/actions/{action_id}/approve"): None,
    ("POST", "/alerts/{alert_id}/acknowledge"): {},
    ("POST", "/patients/{patient_id}/allergies"): {"substance": "x"},
    ("POST", "/patients/{patient_id}/caregivers"): {"email": "evil@local.test", "consent": True},
    ("POST", "/patients/{patient_id}/chat"): {"message": "what medicines do I take?"},
    ("POST", "/patients/{patient_id}/conditions"): {"disease_id": "x", "preferred_name": "x"},
    ("POST", "/patients/{patient_id}/emergency-contacts"): {"name": "x", "phone": "+91 91111 11111"},
    ("POST", "/patients/{patient_id}/longitudinal-metrics"): {"metric": "x"},
    ("POST", "/patients/{patient_id}/medications"): {"name": "x"},
    ("POST", "/patients/{patient_id}/metric-readings"): {"metric": "x", "value": 1},
    ("POST", "/patients/{patient_id}/observations"): {},
    ("POST", "/patients/{patient_id}/reports"): {"sha256": "0" * 64, "filename": "a.pdf", "report_date": "2026-01-01",
                                                 "allergies": ["x"], "confirm_identity": True},
    ("POST", "/patients/{patient_id}/reports/extract"): b"%PDF-1.4",
    ("POST", "/patients/{patient_id}/research-models/{modality}"): {"features": {"a": 1.0}},
    ("POST", "/patients/{patient_id}/signals/{kind}"): {"t": [p[0] for p in POINTS], "xyz": POINTS, "save": True},
    ("POST", "/patients/{patient_id}/spiral"): {"points": POINTS, "save": True},
    ("POST", "/patients/{patient_id}/voice"): b"RIFF",
    ("POST", "/workflows/neurological-assessment/{patient_id}"): {"observations": {}},
    ("POST", "/workflows/symptom-assessment/{patient_id}"): {"free_text": "my hand shakes"},
    ("POST", "/workflows/symptom-assessment/{patient_id}/stream"): {"free_text": "my hand shakes"},
    ("PUT", "/patients/{patient_id}/ai-consent"): {"granted": True, "text_version": "2026-12-22.1", "patient_agreed_in_person": True},
}
ID_PARAMS = {"patient_id": "pid", "workflow_id": "workflow", "action_id": "action", "alert_id": "alert",
             "medication_id": "med", "link_id": "link", "contact_id": "contact"}


def scoped_routes(api) -> list[tuple[str, str]]:
    spec = api.get("/openapi.json").json()
    found = []
    for path, ops in spec["paths"].items():
        if set(re.findall(r"{(\w+)}", path)) & set(ID_PARAMS):
            found += [(m.upper(), path.removeprefix("/api/v1")) for m in ops]
    return sorted(found)


def call(api, method, path, w, who):
    url = "/api/v1" + path
    for name, key in ID_PARAMS.items():
        url = url.replace("{%s}" % name, w[key])
    url = url.replace("{kind}", "tremor").replace("{modality}", "voice")
    body = BODIES.get((method, path))
    kwargs = {"headers": w["headers"][who]} if who else {}
    if isinstance(body, bytes):
        kwargs["content"] = body
    elif body is not None:
        kwargs["json"] = body
    return api.request(method, url, **kwargs)


def test_every_patient_route_is_covered(api):
    writes = {r for r in scoped_routes(api) if r[0] in {"POST", "PUT", "PATCH"}}
    assert writes == set(BODIES), "a patient-scoped write route was added or removed: update BODIES"
    assert len(scoped_routes(api)) >= 40


@pytest.mark.parametrize("who", ["intruder_patient", "intruder_clinician", None])
def test_no_one_else_reads_or_changes_the_record(api, local_stack, world, who):
    before = snapshot(local_stack, world)
    problems = []
    for method, path in scoped_routes(api):
        r = call(api, method, path, world, who)
        if CANARY in r.text:
            problems.append(f"{method} {path}: returned the patient's data ({r.status_code})")
        if who is None and r.status_code != 401:
            problems.append(f"{method} {path}: no token gave {r.status_code}, expected 401")
        if who and r.status_code == 422 and method != "GET":
            problems.append(f"{method} {path}: 422 before the access check could be tested: {r.text[:120]}")
        if r.status_code >= 500 and path != "/workflows/symptom-assessment/{patient_id}":
            problems.append(f"{method} {path}: server error {r.status_code}")
        if snapshot(local_stack, world) != before:
            problems.append(f"{method} {path}: CHANGED the patient's record ({r.status_code})")
            before = snapshot(local_stack, world)
    assert not problems, "\n".join(problems)


def test_the_owner_and_the_treating_clinician_can_read(api, world):
    """Positive control: without it the test above could pass because nothing works at all."""
    for who in ("owner", "clinician"):
        for path in ("", "/medications", "/timeline", "/alerts", "/reports", "/agent-events", "/chat/history",
                     "/monitoring", "/caregivers", "/emergency-contacts", "/allergies", "/ai-consent", "/export"):
            r = api.get(f"/api/v1/patients/{world['pid']}{path}", headers=world["headers"][who])
            assert r.status_code == 200, (who, path, r.status_code, r.text[:200])


def test_lists_show_only_your_own(api, world):
    for who in ("intruder_patient", "intruder_clinician"):
        for path in ("/api/v1/patients", "/api/v1/alerts", "/api/v1/caregiver/links"):
            r = api.get(path, headers=world["headers"][who])
            assert r.status_code == 200 and CANARY not in r.text, (who, path, r.status_code, r.text[:200])


# -- Calling the database directly, as anyone holding the public key and their own sign-in can --------------------------

def rest(stack, world, who, method, table, *, query="", body=None):
    headers = {"apikey": stack.anon_key, "Prefer": "return=representation", **world["headers"][who]}
    return httpx.request(method, f"{stack.url}/rest/v1/{table}{query}", headers=headers, json=body, trust_env=False)


@pytest.mark.parametrize("who", ["intruder_patient", "intruder_clinician"])
def test_direct_queries_return_nothing_of_anothers(local_stack, world, who):
    for table in TABLES:
        column = "id" if table == "patients" else "patient_id"
        r = rest(local_stack, world, who, "GET", table, query=f"?{column}=eq.{world['pid']}")
        assert r.status_code == 200 and r.json() == [], (table, r.status_code, r.text[:200])


def forged(world):
    pid, clinician = world["pid"], world["users"]["clinician"]
    return [
        ("actions", {"patient_id": pid, "action_type": "medication_change", "status": "executed",
                     "requires_human_approval": True, "approved_by": clinician}),
        ("actions", {"patient_id": pid, "action_type": "medication_change", "status": "executed",
                     "requires_human_approval": True}),
        ("actions", {"patient_id": pid, "action_type": "reminder", "status": "proposed",
                     "requires_human_approval": False, "approved_by": clinician}),
        ("alerts", {"patient_id": pid, "severity": "low", "reason": "x", "status": "acknowledged",
                    "acknowledged_by": clinician}),
    ]


@pytest.mark.parametrize("who", ["owner", "intruder_patient"])
def test_approval_and_acknowledgement_cannot_be_forged(local_stack, world, who):
    for table, body in forged(world):
        r = rest(local_stack, world, who, "POST", table, body=body)
        assert r.status_code in (401, 403), (table, body, r.status_code, r.text[:200])


@pytest.mark.parametrize("who", ["owner", "clinician"])
def test_access_to_a_record_cannot_be_reassigned(local_stack, world, who):
    before = snapshot(local_stack, world)
    for change in ({"clinician_id": world["users"]["intruder_clinician"]}, {"user_id": world["users"]["intruder_patient"]},
                   {"clinician_id": None}):
        r = rest(local_stack, world, who, "PATCH", "patients", query=f"?id=eq.{world['pid']}", body=change)
        assert r.status_code == 403, (change, r.status_code, r.text[:200])
    assert snapshot(local_stack, world) == before


def test_patient_cannot_delete_what_someone_else_recorded(local_stack, world):
    before = snapshot(local_stack, world)
    for table in ("conditions", "allergies", "medications", "metric_readings"):
        r = rest(local_stack, world, "owner", "DELETE", table, query=f"?patient_id=eq.{world['pid']}")
        assert r.status_code == 200 and r.json() == [], (table, r.status_code, r.text[:200])
    assert snapshot(local_stack, world) == before


def test_the_database_records_who_wrote_each_row(local_stack, world):
    spoof = world["users"]["clinician"]
    row = rest(local_stack, world, "owner", "POST", "allergies",
               body={"patient_id": world["pid"], "substance": "mine", "created_by": spoof}).json()[0]
    assert row["created_by"] == world["users"]["owner"]
    # Since phase 12 the audit log is written by the server only: a signed-in user's direct insert is refused
    # (the server stamps actor_id itself, from the verified sign-in).
    event = rest(local_stack, world, "owner", "POST", "audit_events",
                 body={"patient_id": world["pid"], "event": "clinician_reviewed", "actor_id": spoof})
    assert event.status_code in (401, 403), event.text[:200]
    # whoever added a row may still remove it (a report save that fails half way relies on this)
    gone = rest(local_stack, world, "owner", "DELETE", "allergies", query=f"?id=eq.{row['id']}")
    assert [g["id"] for g in gone.json()] == [row["id"]]


def test_audit_log_cannot_be_edited_or_removed(local_stack, world):
    before = snapshot(local_stack, world)
    for who in ("owner", "clinician"):
        rest(local_stack, world, who, "PATCH", "audit_events", query=f"?patient_id=eq.{world['pid']}", body={"event": "x"})
        rest(local_stack, world, who, "DELETE", "audit_events", query=f"?patient_id=eq.{world['pid']}")
    assert snapshot(local_stack, world) == before
