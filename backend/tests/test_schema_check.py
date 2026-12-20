import copy
import json
from pathlib import Path

import pytest

from scripts import build_expected_schema as build_mod
from scripts import check_schema as C

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
EXPECTED = json.loads((SCRIPTS / "expected_schema.json").read_text())


@pytest.fixture
def live():
    return copy.deepcopy(EXPECTED["final"])


def test_identical_database_reports_nothing(live, tmp_path, capsys):
    path = tmp_path / "live.json"
    path.write_text(json.dumps([{"schema": live}]))               # as the SQL editor copies it
    assert C.main(["--live", str(path)]) == 0
    assert "MISSING (0)" in capsys.readouterr().out


def test_missing_and_weakened_things_are_found(live):
    del live["tables"]["caregiver_links"]
    del live["tables"]["medications"]["columns"]["started_on"]
    live["tables"]["patients"]["rls"] = False
    live["policies"]["patients:open_to_all"] = {"cmd": "SELECT", "roles": "{public}", "using": "true", "check": ""}
    name = next(k for k in live["policies"] if k.startswith("alerts:alerts_select"))
    live["policies"][name]["using"] = "true"
    live["indexes"].pop(next(iter(live["indexes"])))
    result = C.compare(EXPECTED["final"], live)
    text = json.dumps(result)
    for needle in ("table caregiver_links", "column medications.started_on", "ROW LEVEL SECURITY IS OFF",
                   "patients:open_to_all", "alerts:alerts_select", "index "):
        assert needle in text, needle


def test_migration_status_per_file(live):
    del live["tables"]["medications"]["columns"]["started_on"]
    del live["tables"]["caregiver_links"], live["tables"]["emergency_contacts"]
    phase8 = next(s for s in EXPECTED["stages"] if s["file"] == "migration_phase8_caregivers.sql")
    for section in ("indexes", "constraints", "policies", "functions"):
        for name in phase8["adds"][section]:
            live[section].pop(name, None)
    status = {f: s for f, s, _, _ in C.migration_status(EXPECTED["stages"], live, EXPECTED["final"])}
    assert status["schema_reconstructed.sql"] == "applied"
    assert status["migration_phase8_caregivers.sql"] == "not applied"
    assert status["migration_phase7_history.sql"] == "partly applied"


def test_unreadable_input_is_an_error_not_a_pass(tmp_path):
    (tmp_path / "x.json").write_text("{}")
    assert C.main(["--live", str(tmp_path / "x.json")]) == 2
    assert C.main(["--live", str(tmp_path / "none.json")]) == 2


def test_no_migration_destroys_data():
    for path in SCRIPTS.glob("migration_*.sql"):
        assert C.destructive_statements(path.read_text()) == [], path.name
    assert C.destructive_statements("drop table public.patients; delete from alerts;")


def test_introspection_is_read_only():
    sql = (SCRIPTS / "db_introspect.sql").read_text().lower()
    code = "\n".join(line for line in sql.splitlines() if not line.startswith("--"))
    assert code.startswith("select") and not any(w in code.split() for w in ("insert", "update", "drop", "alter", "delete"))


@pytest.mark.skipif(build_mod.find_bin() is None, reason="needs PostgreSQL server binaries")
def test_expected_schema_matches_the_sql_files():
    assert build_mod.build() == EXPECTED, "run scripts/build_expected_schema.py after changing SQL"


def test_a_database_with_every_migration_reports_all_applied_and_one_without_phase12_does_not():
    final = EXPECTED["final"]
    assert all(s == "applied" for _, s, _, _ in C.migration_status(EXPECTED["stages"], json.loads(json.dumps(final)), final))
    before = json.loads(json.dumps(final))
    phase12 = next(s for s in EXPECTED["stages"] if s["file"] == "migration_phase12_server_controlled_results.sql")
    for name in phase12["adds"]["policies"]:
        before["policies"].pop(name, None)
    for name in ("workflows:workflows_insert", "actions:actions_insert"):          # the policies phase 12 removes are still there
        before["policies"][name] = {"command": "INSERT"}
    status = {f: s for f, s, _, _ in C.migration_status(EXPECTED["stages"], before, final)}
    assert status["migration_phase12_server_controlled_results.sql"] == "not applied"
