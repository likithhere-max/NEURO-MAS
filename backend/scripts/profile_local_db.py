"""
Time the read endpoints against the LOCAL database stack (tests/local_db) with a larger synthetic data set.
Numbers describe this machine and this stack only; they do not predict the hosted project's latency (add network time
to every database round trip there). Usage: POSTGREST_BIN=... python scripts/profile_local_db.py
"""
from __future__ import annotations

import pathlib
import statistics
import sys
import time

import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from tests.local_db import stack as S  # noqa: E402
from tests.local_db.conftest import start_api  # noqa: E402


def main(patients: int = 500, other: int = 20000) -> None:
    s = S.LocalStack().start()
    proc = None
    try:
        doctor = s.create_user("d@local.test", role="clinician")
        other_doctor = s.create_user("o@local.test", role="clinician")
        s.sql(f"""
          insert into patients (full_name, clinician_id) select 'Synthetic ' || g, '{doctor}' from generate_series(1,{patients}) g;
          insert into patients (full_name, clinician_id) select 'Other ' || g, '{other_doctor}' from generate_series(1,{other}) g;
          insert into conditions (patient_id, disease_id, preferred_name) select id, 'd', 'Condition' from patients, generate_series(1,2);
          insert into allergies (patient_id, substance) select id, 'x' from patients;
          insert into medications (patient_id, name) select id, 'm' || g from patients, generate_series(1,3) g;
          insert into alerts (patient_id, severity, reason) select id, 'high', 'r' from patients;
          analyze;""")
        proc, url, log = start_api(s)
        h = {"Authorization": f"Bearer {s.token(doctor, 'd@local.test')}"}
        api = httpx.Client(base_url=url, headers=h, timeout=300, trust_env=False)
        one = s.sql(f"select id from patients where clinician_id = '{doctor}' limit 1")
        print(f"{patients} patients for the signed-in clinician, {patients + other} in the table")
        for path, runs in (("/api/v1/patients", 3), ("/api/v1/patients?limit=50", 5), ("/api/v1/alerts", 5),
                           (f"/api/v1/patients/{one}", 15), (f"/api/v1/patients/{one}/medications", 15)):
            times, size, status = [], 0, 0
            for _ in range(runs):
                t = time.perf_counter()
                r = api.get(path)
                times.append((time.perf_counter() - t) * 1000)
                status, size = r.status_code, len(r.json()) if r.status_code == 200 else 0
            print(f"  GET {path.replace(one, '{id}'):40} {status}  rows={size:<5} median {statistics.median(times):8.0f} ms")
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=10)
        s.stop()


if __name__ == "__main__":
    main()
