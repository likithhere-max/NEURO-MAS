"""
API and notification behaviour with a fake database. The access rules themselves (who may invite, accept, read, and
revoke) are tested against real PostgreSQL by scripts/verify_rls.sh (rls_checks_caregivers.sql).
"""
import hashlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.routes import caregivers as routes
from app.main import app
from app.services import notification_service as N
from app.services.auth import get_current_user
from app.services.notification_dispatch import (
    InMemoryNotificationStore,
    NotificationDispatcher,
    NotificationProviderV2,
    ProviderResponse,
)
from tests.test_workflow_routes import FakeClient, FakeQuery


class Query(FakeQuery):
    def neq(self, key, value):
        self.skip = (key, value)
        return self

    def execute(self):
        if self.op == "update" and getattr(self, "skip", None):
            rows = [r for r in self.db.get(self.name, [])
                    if all(r.get(k) == v for k, v in self.filters) and r.get(self.skip[0]) != self.skip[1]]
            for r in rows:
                r.update(self.payload)
            return SimpleNamespace(data=rows)
        return super().execute()


class Client(FakeClient):
    calls: list = []
    answer = None

    def table(self, name):
        return Query(name, self.db, self.fail)

    def rpc(self, name, args):
        Client.calls.append((name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=Client.answer))


@pytest.fixture
def api(monkeypatch):
    db = {"patients": [{"id": "p1", "user_id": "me"}]}
    Client.calls, Client.answer = [], None
    monkeypatch.setattr(routes, "get_authed_client", lambda token: Client(db))
    who = {"sub": "me"}
    app.dependency_overrides[get_current_user] = lambda: {**who, "_access_token": "t"}
    yield TestClient(app), db, who
    app.dependency_overrides.clear()


BASE = "/api/v1/patients/p1/caregivers"
INVITE = {"email": "care@example.test", "consent": True}


def test_invite_needs_consent_and_stores_only_a_hash_of_the_code(api):
    client, db, _ = api
    assert client.post(BASE, json={**INVITE, "consent": False}).status_code == 422
    got = client.post(BASE, json=INVITE)
    assert got.status_code == 201
    row = db["caregiver_links"][0]
    assert row["token_hash"] == hashlib.sha256(got.json()["code"].encode()).hexdigest()
    assert got.json()["code"] not in str(db) and row["permission"] == "alerts" and row["status"] == "invited"
    assert "token_hash" not in got.text and "token_hash" not in client.get(BASE).text
    assert client.post(BASE, json=INVITE).status_code in (409, 422)


def test_only_the_patient_manages_caregivers(api):
    client, db, who = api
    client.post(BASE, json=INVITE)
    db["caregiver_links"][0]["id"] = "l1"
    who["sub"] = "the-clinician"
    assert client.post(BASE, json=INVITE).status_code == 403
    assert client.patch(f"{BASE}/l1", json={"permission": "records"}).status_code == 403
    assert client.delete(f"{BASE}/l1").status_code == 403
    assert client.get(BASE).status_code == 200


def test_revoked_entry_cannot_be_changed_again(api):
    client, db, _ = api
    client.post(BASE, json=INVITE)
    db["caregiver_links"][0]["id"] = "l1"
    assert client.patch(f"{BASE}/l1", json={"permission": "monitoring"}).json()["permission"] == "monitoring"
    assert client.delete(f"{BASE}/l1").json()["status"] == "revoked"
    assert client.patch(f"{BASE}/l1", json={"permission": "records"}).status_code == 404
    assert client.post(BASE, json=INVITE).status_code == 201          # a new invitation is allowed


def test_caregiver_calls_go_through_the_database_functions(api):
    client, _, _ = api
    assert client.post("/api/v1/caregiver/accept", json={"code": "x" * 30}).status_code == 404
    assert client.get("/api/v1/caregiver/patients/p1").status_code == 404
    Client.answer = {"permission": "alerts", "alerts": []}
    assert client.get("/api/v1/caregiver/patients/p1").json()["permission"] == "alerts"
    assert [c[0] for c in Client.calls] == ["caregiver_accept", "caregiver_shared_data", "caregiver_shared_data"]


def test_emergency_contacts(api):
    client, db, _ = api
    url = "/api/v1/patients/p1/emergency-contacts"
    assert client.post(url, json={"name": "A", "phone": "call me"}).status_code == 422
    assert client.post(url, json={"name": "A", "phone": "+91 98765 43210"}).status_code == 201
    assert client.get(url).json()[0]["name"] == "A"
    assert client.get("/api/v1/patients/other/emergency-contacts").status_code == 404


class Provider(NotificationProviderV2):
    channel = "test"

    def __init__(self, broken=()):
        self.sent, self.broken = [], set(broken)

    def send(self, request):
        if request.recipient_ref in self.broken:
            return ProviderResponse("rejected")
        self.sent.append(request.recipient_ref)
        return ProviderResponse("sent", "id")


def _links(*rows):
    return {"caregiver_links": [{"patient_id": "p1", "status": s, "notify": n, "caregiver_user_id": u}
                                for u, s, n in rows], "actions": []}


def _run(action_type, db, broken=(), monkeypatch=None):
    action = SimpleNamespace(action_id="a1", workflow_id="w1", patient_id="p1", action_type=action_type,
                             requires_human_approval=False, status="proposed")
    provider = Provider(broken)
    dispatcher = NotificationDispatcher(provider, InMemoryNotificationStore())
    state = SimpleNamespace(proposed_actions=[action])
    import asyncio
    out = asyncio.run(N.dispatch_workflow_notifications(state, {"clinician_id": "doc"}, dispatcher, Client(db)))
    return out["a1"], provider.sent


def test_only_active_caregivers_who_asked_are_told():
    db = _links(("c1", "active", "emergency_only"), ("c2", "active", "off"), ("c3", "revoked", "all"),
                ("c4", "active", "all"))
    assert _run("emergency_escalation", db) == ("sent_unconfirmed", ["doc", "c1", "c4"])
    assert _run("caregiver_notification", db) == ("sent_unconfirmed", ["c4"])
    assert _run("clinician_notification", db) == ("sent_unconfirmed", ["doc"])


def test_failures_are_not_hidden():
    db = _links(("c1", "active", "all"))
    assert _run("emergency_escalation", db, broken={"doc"}) == ("delivery_failed", ["c1"])
    assert _run("emergency_escalation", db, broken={"c1"}) == ("sent_unconfirmed", ["doc"])
    assert _run("caregiver_notification", _links())[0] == "delivery_failed"


def test_missing_caregiver_table_does_not_stop_the_clinician_being_told():
    class NoTable(Client):
        def table(self, name):
            if name == "caregiver_links":
                raise RuntimeError("relation does not exist")
            return super().table(name)
    assert N.caregivers_to_notify(NoTable({}), "p1", "emergency_escalation") == []


# ------------------------------------------------------------------------------------- minimum-necessary alerts
SECRET = "Possible Parkinson's progression; selegiline interaction"


@pytest.mark.parametrize("answer, shown", [
    ({"permission": "alerts"}, {"status", "created_at"}),                          # old database function
    ({"permission": "alerts", "alert_detail": "minimal"}, {"status", "created_at"}),
    ({"permission": "records", "alert_detail": "unknown"}, {"status", "created_at"}),
    ({"permission": "monitoring", "alert_detail": "summary"}, {"status", "created_at", "severity"}),
    ({"permission": "alerts", "alert_detail": "full"}, {"status", "created_at", "severity"}),
    ({"permission": "records", "alert_detail": "full"}, {"status", "created_at", "severity", "reason"}),
])
def test_shared_alerts_show_only_the_allowed_detail(api, answer, shown):
    client, _, _ = api
    Client.answer = {**answer, "alerts": [{"severity": "critical", "status": "open", "created_at": "2026-01-01",
                                           "reason": SECRET, "evidence_json": ["secret"]}]}
    got = client.get("/api/v1/caregiver/patients/p1")
    assert set(got.json()["alerts"][0]) == shown
    assert ("selegiline" in got.text) == ("reason" in shown)


def test_full_alert_detail_needs_records_access(api):
    client, db, _ = api
    client.post(BASE, json=INVITE)
    db["caregiver_links"][0]["id"] = "l1"
    assert client.patch(f"{BASE}/l1", json={"alert_detail": "full"}).status_code == 422
    assert client.patch(f"{BASE}/l1", json={"alert_detail": "summary"}).status_code == 200
    assert client.patch(f"{BASE}/l1", json={"permission": "records", "alert_detail": "full"}).status_code == 200


@pytest.mark.parametrize("action_type", ["emergency_escalation", "caregiver_notification"])
def test_caregiver_email_and_preview_carry_no_clinical_detail(action_type):
    from app.services.notification_dispatch import generic_message
    subject, body = generic_message(action_type, "wf-123", "caregiver")
    text = (subject + " " + body).lower()
    for word in ("wf-123", "diagnos", "medic", "symptom", "parkinson", "risk", "workflow", "patient"):
        assert word not in text
    assert ("urgent" in subject) == (action_type == "emergency_escalation")


def test_revocation_between_retries_stops_the_message_and_is_audited():
    db = _links(("c1", "active", "all"))

    class RevokesOnFirstTry(Provider):
        def send(self, request):
            if request.recipient_ref == "c1":
                self.sent.append("c1-attempt")
                db["caregiver_links"][0]["status"] = "revoked"
                return ProviderResponse("transient_error")
            return super().send(request)

    async def no_wait(_):
        return None

    provider = RevokesOnFirstTry()
    dispatcher = NotificationDispatcher(provider, InMemoryNotificationStore(), sleep=no_wait)
    action = SimpleNamespace(action_id="a1", workflow_id="w1", patient_id="p1", action_type="emergency_escalation",
                             requires_human_approval=False, status="proposed")
    import asyncio
    asyncio.run(N.dispatch_workflow_notifications(SimpleNamespace(proposed_actions=[action]), {"clinician_id": "doc"},
                                                  dispatcher, Client(db)))
    assert provider.sent.count("c1-attempt") == 1
    audit = db["audit_events"][-1]
    assert audit["event"] == "caregiver_notification"
    assert audit["detail_json"]["error_class"] == "permission_withdrawn"


def test_a_caregiver_cannot_reach_the_clinical_routes(api):
    """Emergency contacts and patient routes answer through the database rules; a user who cannot see the patient
    row gets 404, never data."""
    client, db, who = api
    db["patients"] = []
    who["sub"] = "c1"
    for path in ("/api/v1/patients/p1/emergency-contacts", BASE):
        assert client.get(path).status_code == 404
