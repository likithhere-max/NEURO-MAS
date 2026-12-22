"""
One SYNTHETIC patient through the whole system: report intake -> assessment (orchestrator, diagnosis, monitoring,
treatment) -> notifier -> monitoring view -> patient chat.

Real application code end to end, including a real SMTP conversation with a local test mail server. Replaced only
because they are outside services: the database (in memory), sign-in and the language model.
"""
import datetime as dt
import socketserver
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agents.registry import _REGISTRY
from app.ai.gemini_service import GeminiServiceError
from app.api.routes import alerts, chat, monitoring, patients, reports, workflows
from app.core import supabase_client
from app.core.config import get_settings
from app.main import app
from app.schemas.symptom_assessment import ExtractedSymptomProfile
from app.services import chat_assistant
from app.services.auth import get_current_user
from scripts.make_synthetic_reports import pdf_bytes
from tests.test_workflow_routes import FakeClient, FakeQuery


class Query(FakeQuery):
    def upsert(self, row, on_conflict):
        self.op, self.payload, self.key = "upsert", row, on_conflict
        return self

    def execute(self):
        if self.op != "upsert":
            return super().execute()
        rows = self.db.setdefault(self.name, [])
        rows[:] = [r for r in rows if r.get(self.key) != self.payload[self.key]] + [dict(self.payload)]
        return SimpleNamespace(data=[self.payload])


class Client(FakeClient):
    auth = SimpleNamespace(admin=SimpleNamespace(
        get_user_by_id=lambda uid: SimpleNamespace(user=SimpleNamespace(email=f"{uid}@example.test"))))

    def table(self, name):
        return Query(name, self.db, self.fail)


class Mail(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 test\r\n")
        data, body = False, []
        while line := self.rfile.readline():
            if data:
                if line == b".\r\n":
                    self.server.messages.append(b"".join(body).decode())
                    data = False
                    self.wfile.write(b"250 ok\r\n")
                else:
                    body.append(line)
            elif line[:4].upper() == b"DATA":
                data = True
                self.wfile.write(b"354 go\r\n")
            elif line[:4].upper() == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


@pytest.fixture
def system(monkeypatch):
    mail = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Mail)
    mail.messages = []
    threading.Thread(target=mail.serve_forever, daemon=True).start()
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=90)
    db = {
        "patients": [{"id": "p1", "full_name": "Asha Rao", "age": 66, "sex": "female", "preferred_language": None,
                      "user_id": "patient-user", "clinician_id": "doctor-user", "external_ai_consent": True,
                      "external_ai_consent_at": "2026-12-22T00:00:00+00:00", "external_ai_consent_by": "patient-user"}],
        "metric_readings": [{"patient_id": "p1", "metric": "gait_speed_m_s", "value": 1.2 - i * 0.02,
                             "recorded_at": (start + dt.timedelta(days=4 * i)).isoformat()} for i in range(22)],
    }
    fake = lambda *a, **k: Client(db)
    for mod in (alerts, chat, monitoring, patients, reports, workflows):
        monkeypatch.setattr(mod, "get_authed_client", fake)
    monkeypatch.setattr(supabase_client, "get_supabase_admin_client", fake)

    async def extract(payload):          # stands in for the language model
        return ExtractedSymptomProfile.model_validate({"symptoms": [{"name": "resting tremor"}, {"name": "slow movement"}]})

    def no_llm(*a, **k):
        raise GeminiServiceError("no model in this test")

    monkeypatch.setattr(workflows, "extract_symptom_profile", extract)
    monkeypatch.setattr(chat_assistant, "generate_structured", no_llm)
    s = get_settings()
    for key, value in {"notification_channel": "smtp", "smtp_host": "127.0.0.1", "smtp_port": mail.server_address[1],
                       "smtp_from": "neuro@example.test", "smtp_starttls": False, "workflow_rate_limit_per_minute": 1000,
                       "chat_rate_limit_per_minute": 1000, "privacy_external_ai_enabled": True}.items():
        if hasattr(s, key):
            monkeypatch.setattr(s, key, value)
    app.dependency_overrides[get_current_user] = lambda: {"sub": "doctor-user", "_access_token": "t"}
    yield TestClient(app), db, mail.messages
    app.dependency_overrides.clear()
    mail.shutdown()
    mail.server_close()


def _save_report(client):
    lines = ["Patient Name: Asha Rao", "Report date: 14/11/2026", "Sodium: 140 mmol/L",
             "Current medications:", "Haloperidol 5 mg", "Ondansetron 4 mg",
             "Allergies: penicillin", "Past medical history: Parkinson's disease"]
    r = client.post("/api/v1/patients/p1/reports/extract", content=pdf_bytes(lines)).json()
    body = {"sha256": "c" * 64, "filename": "r.pdf", "report_date": "2026-11-14", "identity": {"name": "Asha Rao"},
            "values": [{k: v[k] for k in ("metric", "value", "page", "line", "source_text")} for v in r["values"]],
            "medications": r["medications"], "allergies": r["allergies"], "history": r["history"]}
    saved = client.post("/api/v1/patients/p1/reports", json=body)
    assert saved.status_code == 200, saved.text
    return saved.json()


def test_seven_agents_work_together(system):
    client, db, mail = system
    # 1. Data collection: the report becomes structured patient data.
    saved = _save_report(client)
    assert saved["conditions_added"] == 1 and len(db["medications"]) == 2

    # 2-4 and 6. Orchestrator runs diagnosis, monitoring and treatment on that data.
    res = client.post("/api/v1/workflows/symptom-assessment/p1",
                      json={"free_text": "My hand shakes at rest, I move slowly, and today my face is drooping."})
    assert res.status_code == 200, res.text
    wf = res.json()["workflow"]
    ran = wf["agent_results"]
    assert {e["agent_name"] for e in db["agent_event_log"]} >= set(ran)          # every result was persisted
    for name in ("data_intake_agent", "neuro_diagnostic_agent", "longitudinal_agent", "medication_safety_agent",
                 "risk_stratification_agent", "emergency_escalation_agent"):
        assert ran[name]["status"] == "completed", (name, ran[name]["status"])
    safety = ran["medication_safety_agent"]["raw_payload"]
    assert safety["condition_conflicts"], "the saved diagnosis and medicines must reach the treatment checks"
    assert safety["evidence_status"]["conditions"] == "found"
    assert wf["is_emergency"] is True

    # 5. Notifier: a real message reached the mail server, without patient details.
    assert mail, "no message was sent"
    assert all("Asha" not in m and "Parkinson" not in m for m in mail)
    assert db["notifications"] and any(a["status"] == "sent_unconfirmed" for a in db["actions"])
    assert any(a["severity"] == "critical" for a in db["alerts"])

    # Monitoring view and patient chat read the same stored state.
    view = client.get("/api/v1/patients/p1/monitoring").json()
    gait = next(s for s in view["series"] if s["metric"] == "gait_speed_m_s")
    assert gait["deteriorating"] and gait["forecast_check"]["status"] == "assessed"
    answer = client.post("/api/v1/patients/p1/chat", json={"message": "what did my last assessment find?"})
    assert answer.status_code == 200 and answer.json()["answer"]
    assert [m["role"] for m in db["chat_messages"]] == ["user", "assistant"]


def test_one_failing_agent_and_a_dead_mail_server_do_not_lose_the_assessment(system, monkeypatch):
    client, db, mail = system
    _save_report(client)

    async def boom(*a, **k):
        raise RuntimeError("simulated agent crash")

    monkeypatch.setattr(_REGISTRY["medication_safety_agent"], "execute", boom)
    monkeypatch.setattr(get_settings(), "smtp_port", 1)                  # nothing listens there
    monkeypatch.setattr(get_settings(), "notification_backoff_base_s", 0.0)
    res = client.post("/api/v1/workflows/symptom-assessment/p1", json={"free_text": "my face is drooping"})
    assert res.status_code == 200, res.text
    wf = res.json()["workflow"]
    ran = {name: r["status"] for name, r in wf["agent_results"].items()}
    assert ran["medication_safety_agent"] == "failed" and ran["risk_stratification_agent"] == "completed"
    assert wf["degraded"] and wf["is_emergency"] is True and db["workflows"][0]["result_json"]["degraded"]
    assert not mail
    assert any(a["status"] == "delivery_failed" for a in db["actions"])
    assert any("DELIVERY FAILED" in a["reason"] for a in db["alerts"])     # a person is still told
