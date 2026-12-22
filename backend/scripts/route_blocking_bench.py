"""Do the `async def` routes block the event loop while they wait for the database? Before/after measurement on the
disposable local stack (real API server, PostgreSQL, PostgREST; fictional data; no model).

    POSTGREST_BIN=/path/to/postgrest python scripts/route_blocking_bench.py --label before --json out.json

Each database request is delayed by --delay-ms (SIMULATED network time, default 40): the local database answers in about
1 ms, which would hide the problem. The delay is an assumption, not a measurement of the hosted project.
For each route: sequential latency, latency with 5 concurrent requests, and the slowest /health answer meanwhile.
/health needs no database, so a slow /health means the event loop was blocked for that long."""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import io
import json
import math
import statistics
import struct
import sys
import threading
import time
import uuid
import wave
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
import httpx  # noqa: E402

from tests.local_db import stack as S  # noqa: E402
from tests.local_db.conftest import start_api  # noqa: E402


def tone(seconds: float = 2.0, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 150 * i / rate)))
                               for i in range(int(seconds * rate))))
    return buf.getvalue()


def pdf(lines: list[str]) -> bytes:
    content = b"BT /F1 12 Tf 50 750 Td " + b" ".join(b"(" + s.encode() + b") Tj 0 -18 Td" for s in lines) + b" ET"
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
            b"<</Length %d>>stream\n%s\nendstream" % (len(content), content), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, off = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        off.append(len(out))
        out += b"%d 0 obj" % i + o + b"endobj\n"
    x = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in off)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % x


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--delay-ms", type=float, default=40)
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--json")
    a = ap.parse_args()
    if S.missing_requirement():
        print(json.dumps({"bench": "BLOCKED", "reason": S.missing_requirement()}))
        return 2
    st = S.LocalStack().start()
    proc = None
    out = {"label": a.label, "simulated_db_delay_ms": a.delay_ms, "n": a.n, "routes": {}}
    try:
        proc, url, _ = start_api(st, SYMPTOM_READER_FALLBACK="true")
        doc, pid = st.create_user("bench@example.com", role="clinician"), str(uuid.uuid4())
        st.sql(f"insert into patients (id, full_name, clinician_id) values ('{pid}', 'Bench Patient', '{doc}')")
        h = {"Authorization": f"Bearer {st.token(doc, 'bench@example.com')}"}
        c = httpx.Client(base_url=url, timeout=120, trust_env=False, headers=h, limits=httpx.Limits(max_connections=20))
        W, P = "/api/v1/workflows", f"/api/v1/patients/{pid}"
        text = {"free_text": "My left hand shakes when it is resting, for about two months."}
        c.post(f"{W}/symptom-assessment/{pid}", json=text).raise_for_status()
        report, audio = pdf(["Report date: 2026-01-05", "Hemoglobin 13.5 g/dL"]), tone()

        def stream():
            with c.stream("POST", f"{W}/symptom-assessment/{pid}/stream",
                          json={"free_text": "He collapsed and is not responding"}) as s:
                for line in s.iter_lines():
                    if line.startswith("data:") and json.loads(line[5:])["event"] in ("result", "error"):
                        return 200 if json.loads(line[5:])["event"] == "result" else 500
            return 500
        routes = {
            "chat POST": lambda: c.post(f"{P}/chat", json={"message": "What did my assessment find?"}).status_code,
            "neurological-assessment POST": lambda: c.post(f"{W}/neurological-assessment/{pid}", json={
                "trigger_reason": "bench", "observations": {"symptoms": [{"name": "headache"}]}}).status_code,
            "symptom-assessment POST": lambda: c.post(f"{W}/symptom-assessment/{pid}", json=text).status_code,
            "symptom-assessment stream (urgent)": stream,
            "reports/extract POST": lambda: c.post(f"{P}/reports/extract", content=report).status_code,
            "voice POST (save)": lambda: c.post(f"{P}/voice?save=true", content=audio).status_code,
            "patients GET (sync route, control)": lambda: c.get("/api/v1/patients").status_code,
        }
        st.db_delay_s = a.delay_ms / 1000

        def timed(fn):
            t = time.monotonic()
            code = fn()
            return (time.monotonic() - t) * 1000, code
        ping = httpx.Client(base_url=url, timeout=120, trust_env=False)
        for name, fn in routes.items():
            timed(fn)
            seq = [timed(fn) for _ in range(a.n)]
            stop, beats = threading.Event(), []

            def beat():
                while not stop.is_set():
                    t = time.monotonic()
                    ping.get("/health")
                    beats.append((time.monotonic() - t) * 1000)
                    time.sleep(0.01)
            th = threading.Thread(target=beat)
            th.start()
            with cf.ThreadPoolExecutor(5) as ex:
                conc = list(ex.map(lambda _: timed(fn), range(a.n)))
            stop.set()
            th.join()
            out["routes"][name] = {
                "codes": sorted({x[1] for x in seq + conc}), "sequential_median_ms": round(statistics.median(x[0] for x in seq)),
                "concurrent5_median_ms": round(statistics.median(x[0] for x in conc)),
                "concurrent5_max_ms": round(max(x[0] for x in conc)),
                "health_median_ms": round(statistics.median(beats), 1), "health_max_ms": round(max(beats))}
            print(name, json.dumps(out["routes"][name]), flush=True)
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=10)
        st.stop()
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
