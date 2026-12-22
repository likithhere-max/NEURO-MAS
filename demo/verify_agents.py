"""Runs all seven parts of NEURO-MAS against the running demo server and prints what each really did.
    python demo/verify_agents.py            (START_DEMO.bat must be running; invented data only)
Nothing here is mocked by this script; it reads the answers of the real API. Exit code 1 if anything is missing."""
import json
import math
import pathlib
import sys
import urllib.error
import urllib.request

API = "http://127.0.0.1:8000/api/v1"
ASHA = "00000000-0000-4000-8000-000000000001"
bad = []
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(method, path, body=None, who="clinician"):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer demo-{who}-token", "Content-Type": "application/json"})
    try:
        with opener.open(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]


def show(part, kind, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {part:<22} [{kind}]  {detail}")
    if not ok:
        bad.append(part)


code, out = call("POST", f"/workflows/symptom-assessment/{ASHA}",
                 {"free_text": "My right hand shakes when I am resting and my walking has become slower. No headache."}, "patient")
if code != 200:
    sys.exit(f"assessment failed: {code} {out}")
wf, res = out["workflow"], out["workflow"]["agent_results"]
pay = lambda n: res[n]["raw_payload"]

obs = [o for o in pay("data_intake_agent")["observations"] if o.get("modality") == "symptom"]
show("1 Data Collection", "rules", any(o.get("evidence_in_text") for o in obs) and not any("headache" == o["name"] and o.get("status") in (None, "present") for o in obs),
     f"read by {out['extraction_method']}: " + "; ".join(f"{o['name']}={o.get('status')}" for o in obs))
c = pay("neuro_diagnostic_agent")["candidate_conditions"]
show("2 Diagnosis", "word search + knowledge base", bool(c) and c[0]["retrieval_method"] == "lexical_fallback",
     ", ".join(f"{x['preferred_name']} {x['similarity']}" for x in c[:3]) + " (similarity, not probability)")
show("  RAG sources", "knowledge base", bool(pay("knowledge_agent")["citations"]), f"{len(pay('knowledge_agent')['citations'])} citations")
show("3 Monitoring", "statistics", pay("longitudinal_agent")["deteriorating_metrics"] == ["gait_speed_m_s"], res["longitudinal_agent"]["reasoning_summary"][:120])
m = [f["detail"] for f in res["medication_safety_agent"]["findings"]]
show("4 Treatment", "rules", any("levodopa" in str(f).lower() or "levodopa" in f["label"] for f in res["medication_safety_agent"]["findings"]), (m or ["nothing"])[0][:120])
show("  Care plan", "rules", bool(pay("personalization_agent").get("monitoring_plan")), str(pay("personalization_agent").get("monitoring_plan"))[:110])
_, e = call("POST", f"/workflows/symptom-assessment/{ASHA}", {"free_text": "My face is drooping and I cannot speak properly"}, "patient")
_, alerts = call("GET", "/alerts")
acts = [a for a in e["workflow"]["proposed_actions"] if a["action_type"] == "emergency_escalation"]
show("5 Notifier", "rules; in-app only", e["workflow"]["is_emergency"] and bool(acts) and any(a.get("severity") == "critical" for a in alerts),
     f"critical alert reached the clinician; delivery status '{acts[0]['status'] if acts else '-'}' (no e-mail or SMS is configured)")
events = [x for x in wf["audit_trail"] if x["event"] == "agent_completed"]
show("6 Orchestrator", "code", len(res) == 9 and all(r["status"] in ("completed", "insufficient_data", "skipped") for r in res.values()),
     "9 internal agents: " + ", ".join(f"{k.replace('_agent', '')}={r['status']}" for k, r in res.items()) + f"; {len(events)} timed")
_, chat = call("POST", f"/patients/{ASHA}/chat", {"message": "What did the assessment find?"}, "patient")
show("7 Chat", "fixed text (AI off)", chat.get("answer_source") == "fixed_template" and "not a diagnosis" in chat["answer"], chat["answer"].splitlines()[0][:110])
p = wf["verification"]["presentation"]
show("  AI honesty", "rules", p["kind"] == "fixed_template", p["ai_verification"])

# --- real trained-model inference
here = pathlib.Path(__file__).resolve().parents[1] / "backend" / "ml" / "models"
for stem, path in (("parkinsons_demo_classifier", "/demo/parkinsons-classifier"), ("parkinsons_risk_classifier", "/demo/parkinsons-risk-classifier")):
    import joblib
    model, meta = joblib.load(here / f"{stem}.joblib"), json.loads((here / f"{stem}_metadata.json").read_text(encoding="utf-8"))
    scaler = next(s for s in (model.named_steps.values() if hasattr(model, "named_steps") else [model]) if hasattr(s, "mean_"))
    s, r = call("POST", path, dict(zip(meta["feature_columns_in_order"], map(float, scaler.mean_))))
    show("ML " + stem[11:], "trained scikit-learn model", s == 200 and r.get("predicted_label") is not None, f"{r.get('predicted_label') if s == 200 else r} on the average training input")
t = [i / 100 for i in range(1500)]
s, r = call("POST", f"/patients/{ASHA}/signals/tremor", {"t": t, "xyz": [[0.6 * math.sin(2 * math.pi * 5 * x), 0.2 * math.cos(2 * math.pi * 5 * x), 9.81] for x in t], "save": False})
show("ML tremor signal", "signal processing", s == 200, json.dumps(r)[:170] if s == 200 else str(r))
code, _ = call("GET", "/patients/00000000-0000-4000-8000-000000000002", who="patient")
show("Isolation", "code (demo store)", code == 404, f"patient asking for another patient's record -> {code}")
sys.exit(1 if bad else 0)
