"""
Regenerate scripts/expected_schema.json by applying the SQL files, one at a time, to a THROWAWAY local PostgreSQL and
reading the schema after each. Needs PostgreSQL server binaries (Linux or CI). Run it after editing any .sql file.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORDER = ["schema_reconstructed.sql", "migration_symptom_assessments_chat_messages.sql", "migration_phase2_privacy.sql",
         "migration_phase2_persistence.sql", "migration_phase2_notifications.sql", "migration_phase7_history.sql",
         "migration_phase8_caregivers.sql", "migration_phase9_access_hardening.sql", "migration_phase10_performance.sql",
         "migration_phase12_server_controlled_results.sql"]
STAND_IN = """create role authenticated nologin; create role anon nologin; create schema auth;
create table auth.users(id uuid primary key);
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('test.uid', true), '')::uuid $$;
create function auth.jwt() returns jsonb language sql stable as $$ select '{}'::jsonb $$;
grant usage on schema auth, public to authenticated, anon;
alter default privileges in schema public grant all on tables to authenticated, anon;"""


def find_bin() -> Path | None:
    hits = sorted(Path("/usr/lib/postgresql").glob("*/bin/pg_ctl"))
    return hits[-1].parent if hits else None


def build() -> dict:
    bin_dir = find_bin()
    if bin_dir is None:
        raise RuntimeError("PostgreSQL server binaries were not found")
    root = os.getuid() == 0
    work = Path(tempfile.mkdtemp())
    work.chmod(0o755)
    if root:
        shutil.chown(work, "postgres")

    def run(cmd: str) -> str:
        argv = ["su", "postgres", "-c", cmd] if root else ["bash", "-c", cmd]
        return subprocess.run(argv, check=True, capture_output=True, text=True).stdout

    psql = f"psql -XtAq -h {work} -d postgres -v ON_ERROR_STOP=1 -f"

    def apply(name: str, sql: str) -> str:
        (work / name).write_text(sql)
        (work / name).chmod(0o644)
        return run(f"{psql} {work / name}")

    try:
        run(f"{bin_dir}/initdb -D {work}/db -A trust")
        run(f"{bin_dir}/pg_ctl -D {work}/db -o \"-k {work} -c listen_addresses=''\" -l {work}/log start")
        apply("stand_in.sql", STAND_IN)
        query = (HERE / "db_introspect.sql").read_text()
        previous, stages = {s: {} for s in ("tables", "indexes", "constraints", "policies", "functions")}, []
        for name in ORDER:
            apply(name, (HERE / name).read_text())
            now = json.loads(apply("introspect.sql", query))
            adds = {s: {k: v for k, v in now[s].items() if k not in previous[s]} for s in previous}
            for table, spec in now["tables"].items():                 # columns added to an existing table
                if table in previous["tables"]:
                    new = sorted(set(spec["columns"]) - set(previous["tables"][table]["columns"]))
                    if new:
                        adds["tables"][table] = {"columns_only": new}
            stages.append({"file": name, "adds": adds})
            previous = now
        return {"final": previous, "stages": stages}
    finally:
        try:
            run(f"{bin_dir}/pg_ctl -D {work}/db stop -m immediate")
        except subprocess.CalledProcessError:
            pass
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    (HERE / "expected_schema.json").write_text(json.dumps(build(), indent=1, sort_keys=True) + "\n")
    print("wrote scripts/expected_schema.json")
