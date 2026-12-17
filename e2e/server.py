"""Real FastAPI app with ONLY Supabase, sign-in and the LLM replaced by in-memory fakes. For e2e/run.py."""
import datetime as dt
import hashlib
import importlib
import os
import pathlib
import sys
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
import uvicorn

# Show the labelled synthetic research channel so the browser run covers it.
os.environ.setdefault("SYNTHETIC_RESEARCH_ENABLED", "true")

from app.ai.gemini_service import GeminiServiceError
from app.api.routes import workflows
from app.main import app
from app.schemas.symptom_assessment import ExtractedSymptomProfile
from app.services import chat_assistant
from app.services.auth import get_current_user
from tests.test_workflow_routes import FakeClient, FakeQuery

_order = FakeQuery.order
FakeQuery.order = lambda self, col, desc=False, **k: (setattr(self, "sort", (col, desc)), self)[1]
_execute = FakeQuery.execute


def execute(self):
    res = _execute(self)
    if self.op == "insert":
        for r in self.db[self.name][-len(res.data):]:
            now = dt.datetime.now(dt.timezone.utc).isoformat()
            for c in ("created_at", "timestamp", "recorded_at"):
                r.setdefault(c, now)
        res.data = self.db[self.name][-len(res.data):]
    if getattr(self, "within", None) and self.op == "select":
        res.data = [r for r in res.data if r.get(self.within[0]) in self.within[1]]
    if getattr(self, "sort", None) and self.op == "select":
        res.data = sorted(res.data, key=lambda r: str(r.get(self.sort[0], "")), reverse=self.sort[1])
    return res


FakeQuery.execute = execute
day = lambda i: (dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc) + dt.timedelta(days=i)).isoformat()
db = {
    "profiles": [{"id": "u", "role": "clinician", "full_name": "Dr Test"}],
    "patients": [{"id": "p1", "full_name": "Test Person A", "age": 62, "sex": "female", "preferred_language": None,
                  "user_id": "u", "clinician_id": "u"}],
    "metric_readings": [{"patient_id": "p1", "metric": "gait_speed_m_s", "value": 1.2 - i * 0.01, "recorded_at": day(i * 2)}
                        for i in range(30)],
}


def rpc(self, name, args):
    """Stand-in for the caregiver database functions. Their real rules are tested by backend/scripts/verify_rls.sh."""
    links = self.db.setdefault("caregiver_links", [])
    data = None
    if name == "caregiver_accept":
        digest = hashlib.sha256(args["code"].encode()).hexdigest()
        row = next((r for r in links if r["token_hash"] == digest and r["status"] == "invited"), None)
        if row:
            row.update(status="active", caregiver_user_id="u", notify="emergency_only")
            data = row["id"]
    elif name == "caregiver_shared_data":
        if any(r["patient_id"] == args["pid"] and r["status"] == "active" for r in links):
            data = {"permission": "alerts", "patient_name": "Test Person A", "alerts": []}
    return SimpleNamespace(execute=lambda: SimpleNamespace(data=data))


FakeClient.rpc = rpc
FakeQuery.neq = lambda self, column, value: self
FakeQuery.in_ = lambda self, column, values: (setattr(self, "within", (column, set(values))), self)[1]
FakeQuery.range = lambda self, start, end: self
fake = lambda *a, **k: FakeClient(db)
for name in ("agents", "alerts", "caregivers", "chat", "cohort", "monitoring", "patients", "reports", "research_models", "signals", "workflows"):
    mod = importlib.import_module(f"app.api.routes.{name}")
    for attr in ("get_authed_client", "get_supabase_admin_client"):
        if hasattr(mod, attr):
            setattr(mod, attr, fake)


async def extract(payload):
    return ExtractedSymptomProfile.model_validate({"symptoms": [{"name": "resting tremor"}]})


def no_llm(*a, **k):
    raise GeminiServiceError("disabled in e2e")


from app.core import gotrue

gotrue.send_recovery_email = lambda email, redirect_to: None
workflows.extract_symptom_profile = extract
chat_assistant.generate_structured = no_llm
app.dependency_overrides[get_current_user] = lambda: {"sub": "u", "_access_token": "t"}
uvicorn.run(app, port=8000, log_level="warning")
