"""
The real app, real queries, real row-level security and real sign-in verification, on the local database stack
(backend/tests/local_db). Replaced: Supabase Auth (stand-in) and the language model (no network). Needs PostgreSQL and
PostgREST (POSTGREST_BIN). Writes the made-up test accounts to E2E_DB (default e2e-db.json in the temp folder) for run.py.
"""
import datetime as dt
import json
import os
import pathlib
import sys
import tempfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from tests.local_db import stack as S  # noqa: E402

stack = S.LocalStack().start()
os.environ.update(S.app_environment(stack))
os.environ.update({"ENVIRONMENT": "development", "GEMINI_API_KEY": "", "NOTIFICATION_CHANNEL": "none", "SERVER_CONTROLLED_RESULTS": "true",
                   "SYNTHETIC_RESEARCH_ENABLED": "true", "AUTH_RATE_LIMIT_PER_MINUTE": "1000",
                   "WORKFLOW_RATE_LIMIT_PER_MINUTE": "1000", "CHAT_RATE_LIMIT_PER_MINUTE": "1000",
                   "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})

PASSWORD = "local-test-password-1"
people = {"doctor": "clinician", "patient": "patient", "caregiver": "caregiver", "spare": "patient"}
users = {n: stack.create_user(f"{n}@example.com", PASSWORD, role=r, name=f"Test {n}") for n, r in people.items()}
pid = str(uuid.uuid4())
start = dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc)
readings = ",".join(f"('{pid}','gait_speed_m_s',{1.2 - i * 0.01:.3f},'{(start + dt.timedelta(days=i * 2)).isoformat()}')"
                    for i in range(30))
stack.sql(f"""
  insert into patients (id, full_name, age, sex, user_id, clinician_id) values
    ('{pid}', 'Test Person A', 62, 'female', '{users['patient']}', '{users['doctor']}');
  insert into metric_readings (patient_id, metric, value, recorded_at) values {readings};
  insert into alerts (patient_id, severity, reason) values ('{pid}', 'high', 'Seeded test alert');
  insert into actions (patient_id, action_type, reason, risk_level, autonomy_level, status)
  values ('{pid}', 'escalate_to_clinician', 'Seeded action waiting for approval', 'high', 3, 'pending_approval');""")
empty = str(uuid.uuid4())                      # no readings, no history: for the "not enough information" checks
stack.sql(f"""insert into patients (id, full_name, age, sex, clinician_id)
  values ('{empty}', 'Test Person B', 55, 'male', '{users['doctor']}');""")
# A reset link carries a one-time "recovery" session; the e-mail itself is not sent here.
recovery = stack.token(users["spare"], "spare@example.com", method="recovery")
expired = stack.token(users["doctor"], "doctor@example.com", ttl=-3600)
info = pathlib.Path(os.environ.get("E2E_DB") or pathlib.Path(tempfile.gettempdir()) / "e2e-db.json")
info.write_text(json.dumps({"patient": pid, "empty_patient": empty, "password": PASSWORD, "recovery_token": recovery, "expired_token": expired,
                            "supabase_url": stack.url, "publishable_key": stack.anon_key}))

import uvicorn  # noqa: E402

from app.ai.gemini_service import GeminiServiceError  # noqa: E402
from app.api.routes import workflows  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.symptom_assessment import ExtractedSymptomProfile  # noqa: E402
from app.services import chat_assistant  # noqa: E402


async def extract(payload):
    newest = payload.free_text.rsplit("Update: ", 1)[-1]
    if "face drooping" in newest:            # stands in for the language model being down
        raise workflows.SymptomExtractionError("the language model call failed.")
    if "qwerty" in newest:                   # text nothing can be read from
        return ExtractedSymptomProfile()
    return ExtractedSymptomProfile.model_validate({"symptoms": [{"name": "resting tremor"}]})


def no_llm(*a, **k):
    raise GeminiServiceError("disabled in e2e")


workflows.extract_symptom_profile = extract
chat_assistant.generate_structured = no_llm
try:
    uvicorn.run(app, port=8000, log_level=os.environ.get("E2E_LOG_LEVEL", "warning"))
finally:
    stack.stop()
