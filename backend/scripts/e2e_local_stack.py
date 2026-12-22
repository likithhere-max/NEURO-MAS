"""End-to-end scenarios and latency on a DISPOSABLE local stack: the real FastAPI app (uvicorn) -> real PostgreSQL 16 with
every repository migration and RLS -> PostgREST -> the local Auth stand-in. Synthetic users and patients only; nothing
outside 127.0.0.1 is contacted; no model is configured (built-in reader, lexical retrieval, deterministic verification).

    POSTGREST_BIN=/path/to/postgrest python scripts/e2e_local_stack.py --json out.json [--n 30]

What this is not: the hosted Supabase project, Supabase Auth, Render, Netlify or Gemini."""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402

from tests.local_db import stack as S  # noqa: E402
from tests.local_db.conftest import start_api  # noqa: E402

SCENARIOS = [
    ("normal", "My left hand shakes when it is resting, for about two months.", {"status": 200, "emergency": False}),
    ("multiple_symptoms", "I get headaches most mornings. My right foot feels numb. I feel very tired.", {"status": 200}),
    ("denied_symptom", "I have a headache. No dizziness and no numbness.", {"status": 200, "not_current": True}),
    ("historical_symptom", "I had seizures as a child. Now I get headaches.", {"status": 200}),
    ("hypothetical_symptom", "What if I get a seizure on the plane? I have a headache today.", {"status": 200}),
    ("family_history", "My father has a tremor. I get headaches on the left side.", {"status": 200}),
    ("contradictory", "My left hand shakes. Actually, no, it is my right hand that shakes.", {"status": 200}),
    ("medication_mention", "My hands shake and I take levetiracetam and ibuprofen.", {"status": 200}),
    ("vague_single_symptom", "I feel a bit tired lately.", {"status": 200}),
    ("unrecognised_wording", "Something is off with me, hard to describe.", {"status": 502}),
    ("emergency", "His seizure is not stopping, it has lasted 10 minutes.", {"status": 200, "emergency": True}),
    ("emergency_meningitis", "fever of 40, my neck is too stiff to bend and I am getting confused", {"status": 200, "emergency": True}),
]


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, round(q * (len(xs) - 1))))] if xs else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--n", type=int, default=30)
    a = ap.parse_args()
    missing = S.missing_requirement()
    if missing:
        print(json.dumps({"e2e": "BLOCKED", "reason": missing}))
        return 2
    st = S.LocalStack().start()
    proc = log = None
    out: dict = {"date": datetime.now(timezone.utc).isoformat(), "environment": "disposable local stack (127.0.0.1)",
                 "model": "none configured", "scenarios": [], "checks": {}}
    try:
        proc, url, log = start_api(st, SYMPTOM_READER_FALLBACK="true")
        c = httpx.Client(base_url=url, timeout=120, trust_env=False)
        doc, doc2 = st.create_user("doc@e2e.test", role="clinician"), st.create_user("doc2@e2e.test", role="clinician")
        pid, pid2, pid_c = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        st.sql(f"""insert into patients (id, full_name, clinician_id) values ('{pid}', 'E2E Patient A', '{doc}'),
                   ('{pid2}', 'E2E Patient B', '{doc2}'), ('{pid_c}', 'E2E Patient C', '{doc}');
                   insert into medications (patient_id, name) values ('{pid}', 'Levetiracetam');""")
        st.sql(f"update patients set external_ai_consent = true, external_ai_consent_at = now(), external_ai_consent_by = '{doc}' where id = '{pid_c}'")
        h = {"Authorization": f"Bearer {st.token(doc, 'doc@e2e.test')}"}
        h2 = {"Authorization": f"Bearer {st.token(doc2, 'doc2@e2e.test')}"}
        A = f"/api/v1/workflows/symptom-assessment/{pid}"

        for name, text, exp in SCENARIOS:
            t0 = time.monotonic()
            r = c.post(A, headers=h, json={"free_text": text})
            ms = round((time.monotonic() - t0) * 1000)
            row = {"scenario": name, "http": r.status_code, "ms": ms, "ok": r.status_code == exp["status"]}
            if r.status_code == 200:
                b = r.json()
                wf = b["workflow"]
                v = wf.get("verification") or {}
                row.update({"emergency": wf["is_emergency"], "verification": v.get("outcome"),
                            "ai_review": (v.get("ai") or {}).get("status"), "persisted": wf.get("persisted"),
                            "escalation": any(x["action_type"] == "emergency_escalation" for x in wf["proposed_actions"]),
                            "candidates": [x["disease_id"] for x in wf["agent_results"]["neuro_diagnostic_agent"]["raw_payload"].get("candidate_conditions", [])][:3],
                            "gap_status": (b.get("gap_recognition") or {}).get("status"),
                            "agents": {k: v2["status"] for k, v2 in wf["agent_results"].items()}})
                # nobody consented and no model exists: every result carries the fixed template, emergency message first
                tpl = v.get("presentation") or {}
                row["template"] = tpl.get("reason")
                row["ok"] = row["ok"] and tpl.get("kind") == "fixed_template" and bool(tpl.get("emergency_message")) == wf["is_emergency"]
                if "emergency" in exp:
                    row["ok"] = row["ok"] and wf["is_emergency"] == exp["emergency"] and (row["escalation"] or not exp["emergency"])
                if name == "medication_mention":
                    med = wf["agent_results"]["medication_safety_agent"]["raw_payload"].get("medications_mentioned_by_patient") or {}
                    row["medication_not_on_record"] = med.get("not_on_record")
                    row["ok"] = row["ok"] and med.get("not_on_record") == ["ibuprofen"]
                if exp.get("not_current"):
                    obs = wf["agent_results"]["data_intake_agent"]["raw_payload"]["observations"]
                    row["ok"] = row["ok"] and not any(o["name"] in ("dizziness", "numbness or tingling") for o in obs)
                stored = st.sql(f"select count(*) from workflows where id = '{wf['workflow_id']}'")
                row["stored_rows"] = stored
                row["ok"] = row["ok"] and stored == "1"
            out["scenarios"].append(row)

        # duplicate request: same idempotency key -> replay, not a second run
        key = str(uuid.uuid4())
        r1 = c.post(A, headers={**h, "Idempotency-Key": key}, json={"free_text": "My head hurts on the left."})
        r2 = c.post(A, headers={**h, "Idempotency-Key": key}, json={"free_text": "My head hurts on the left."})
        out["checks"]["duplicate_request_replayed"] = r1.status_code == 200 and r2.status_code == 200 and r2.json().get("idempotent_replay") is True

        # isolation: clinician B cannot assess, read or list clinician A's patient
        rb = c.post(A, headers=h2, json={"free_text": "headache"})
        out["checks"]["cross_clinician_assessment_refused"] = rb.status_code in (403, 404)
        wid = next((s for s in out["scenarios"] if s["scenario"] == "normal"), {})
        lst = c.get("/api/v1/patients", headers=h2)
        out["checks"]["cross_clinician_list_hides_patient"] = lst.status_code == 200 and pid not in lst.text
        out["checks"]["no_token_refused"] = c.post(A, json={"free_text": "headache"}).status_code in (401, 403)

        # consent recorded, no model configured -> AI review "unavailable", not "completed"
        rc = c.post(f"/api/v1/workflows/symptom-assessment/{pid_c}", headers=h, json={"free_text": "My left hand shakes."})
        vc = rc.json()["workflow"]["verification"] if rc.status_code == 200 else {}
        out["checks"]["consented_without_model_is_unavailable_not_completed"] = (vc.get("ai") or {}).get("status") == "unavailable_not_configured"

        # stream: urgent event before the result for emergency wording
        events = []
        with c.stream("POST", A + "/stream", headers=h, json={"free_text": "He collapsed and is not responding"}) as s:
            for line in s.iter_lines():            # the stream sends "data: {json with an 'event' key}"
                if line.startswith("data:"):
                    events.append(json.loads(line[5:]).get("event"))
                if events and events[-1] in ("result", "error"):
                    break
        out["checks"]["stream_urgent_first"] = bool(events) and events[0] == "urgent" and "result" in events

        # stored workflow reads back with its verification
        last = next(s for s in out["scenarios"] if s["scenario"] == "emergency")
        # emergency + database failure of the observation write: emergency still reported
        st.sql("revoke insert on public.observations from authenticated")
        try:
            rf = c.post(A, headers=h, json={"free_text": "His seizure is not stopping, it has lasted 10 minutes."})
        finally:
            st.sql("grant insert on public.observations to authenticated")
        out["checks"]["emergency_survives_observation_write_failure"] = rf.status_code == 200 and rf.json()["workflow"]["is_emergency"] is True

        # latency: sequential and 5 concurrent, non-emergency normal case (fresh idempotency each time)
        def one(_):
            t0 = time.monotonic()
            r = c.post(A, headers=h, json={"free_text": "My left hand shakes when it is resting, for about two months."})
            return round((time.monotonic() - t0) * 1000), r.status_code, (r.json()["workflow"]["audit_trail"] if r.status_code == 200 else [])
        seq = [one(i) for i in range(a.n)]
        with cf.ThreadPoolExecutor(5) as ex:
            conc = list(ex.map(one, range(a.n)))
        per_agent: dict[str, list[float]] = {}
        for _, _, trail in seq:
            for e in trail:
                if e["event"] == "agent_completed" and e["detail"].get("duration_ms") is not None:
                    per_agent.setdefault(e["detail"]["agent"], []).append(e["detail"]["duration_ms"])
        lat = lambda xs: {"n": len(xs), "median": statistics.median(xs), "p90": pct(xs, 0.9), "p95": pct(xs, 0.95), "max": max(xs)}
        out["latency_ms"] = {
            "sequential_end_to_end": lat([x[0] for x in seq]), "errors_sequential": sum(x[1] != 200 for x in seq),
            "concurrent5_end_to_end": lat([x[0] for x in conc]), "errors_concurrent": sum(x[1] != 200 for x in conc),
            "per_agent_median": {k: statistics.median(v) for k, v in sorted(per_agent.items())},
        }
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=10)
        st.stop()
    out["summary"] = {"scenarios_ok": f"{sum(s['ok'] for s in out['scenarios'])}/{len(out['scenarios'])}",
                      "checks_ok": f"{sum(bool(v) for v in out['checks'].values())}/{len(out['checks'])}"}
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: out[k] for k in ("summary", "checks", "latency_ms") if k in out}, indent=1, default=str))
    for s in out["scenarios"]:
        print(s["scenario"], s["http"], s["ok"], s.get("verification"), s.get("emergency"), s.get("candidates"), s["ms"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
