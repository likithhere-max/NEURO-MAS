"""SYNTHETIC demonstration data. No real person, record or measurement is represented here."""
from __future__ import annotations

import datetime as dt

DOCTOR = "00000000-0000-4000-8000-00000000d0c1"
PATIENT_USER = "00000000-0000-4000-8000-00000000a5a1"
ASHA, RAVI, MEERA = (f"00000000-0000-4000-8000-0000000000{n:02d}" for n in (1, 2, 3))
PASSWORD = "demo-only"     # opens nothing but this in-memory demo, which listens on this computer only

ACCOUNTS = [
    {"label": "Patient: Asha", "role": "patient", "email": "asha.demo@example.com", "password": PASSWORD,
     "user_id": PATIENT_USER},
    {"label": "Clinician: Dr. Demo", "role": "clinician", "email": "doctor.demo@example.com", "password": PASSWORD,
     "user_id": DOCTOR},
]

# A sentence that shows the whole pipeline; offered as a one-click example on the assessment page.
SAMPLE_SYMPTOMS = ("For 3 weeks my right hand shakes when I am resting, I feel stiff in the mornings, "
                   "my walking has become slower and I keep losing my balance.")


def tables() -> dict[str, list[dict]]:
    today = dt.datetime.now(dt.timezone.utc).replace(hour=9, minute=0, second=0, microsecond=0)

    def day(ago: int) -> str:
        return (today - dt.timedelta(days=ago)).isoformat()

    patient = lambda pid, name, age, sex, user, created: {
        "id": pid, "full_name": name, "age": age, "sex": sex, "preferred_language": None, "notification_opt_in": True,
        "user_id": user, "clinician_id": DOCTOR, "created_at": day(created),
        "external_ai_consent": False, "external_ai_consent_at": None, "external_ai_consent_by": None}
    med = lambda n, pid, name, schedule, adherence: {
        "id": f"med-{n}", "patient_id": pid, "name": name, "active": True, "schedule": schedule,
        "adherence_pct_30d": adherence, "created_at": day(90 - n)}

    # Asha: walking speed steady for weeks, then falling after a second medicine was added about three weeks ago.
    wiggle = (0.0, 0.012, -0.01, 0.006, -0.008)
    gait = [round(1.08 + wiggle[i % 5] - (0.028 * (i - 17) if i > 17 else 0), 3) for i in range(27)]
    readings = [{"id": f"r-{i}", "patient_id": ASHA, "metric": "gait_speed_m_s", "value": v,
                 "recorded_at": day((26 - i) * 2)} for i, v in enumerate(gait)]

    return {
        "profiles": [
            {"id": DOCTOR, "role": "clinician", "full_name": "Dr. Demo (synthetic)"},
            {"id": PATIENT_USER, "role": "patient", "full_name": "Asha Demo (synthetic)"},
        ],
        "patients": [
            patient(ASHA, "Asha Demo (synthetic)", 64, "female", PATIENT_USER, 1),
            patient(RAVI, "Ravi Demo (synthetic)", 29, "male", None, 20),
            patient(MEERA, "Meera Demo (synthetic)", 71, "female", None, 40),
        ],
        "conditions": [{"id": "c-1", "patient_id": ASHA, "disease_id": "NEURO-PD-002",
                        "preferred_name": "Parkinson's disease", "subtype": None, "stage": None, "diagnosed_at": None}],
        "allergies": [{"id": "al-1", "patient_id": ASHA, "substance": "penicillin"}],
        "medications": [
            med(1, ASHA, "levodopa", "three times a day", 0.92),
            med(2, ASHA, "risperidone", "at night, added about three weeks ago", 0.95),
            med(3, RAVI, "paracetamol", "when needed", None),
            med(4, MEERA, "donepezil", "once a day", 0.80),
        ],
        "longitudinal_metrics": [{"id": "lm-1", "patient_id": ASHA, "metric": "gait_speed_m_s",
                                  "baseline_value": gait[0], "current_value": gait[-1], "window": "52 days"}],
        "metric_readings": readings,
        "observations": [], "symptom_assessments": [], "chat_messages": [], "workflows": [], "agent_event_log": [],
        "audit_events": [], "actions": [], "alerts": [], "emergency_contacts": [], "caregiver_links": [],
    }
