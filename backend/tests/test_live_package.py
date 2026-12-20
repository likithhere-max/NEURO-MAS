"""The SQL package for the existing live project (scripts/live_package) must match its sources and keep its promises."""
import pathlib
import re
import subprocess
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
PKG = SCRIPTS / "live_package"


def test_package_files_are_up_to_date_with_the_migrations():
    r = subprocess.run([sys.executable, str(SCRIPTS / "build_live_package.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_each_stage_is_one_transaction_with_time_limits_and_checks():
    for name in ("10_stage1_alignment_additive.sql", "20_stage2_lockdown.sql", "80_rollback_stage2.sql", "90_rollback_stage1.sql"):
        text = (PKG / name).read_text()
        assert len(re.findall(r"(?m)^begin;$", text)) == 1 and len(re.findall(r"(?m)^commit;$", text)) == 1, name
        assert "set local lock_timeout = '5s'" in text and "unknown row-level-security policies" in text, name
        assert "row counts changed" in text, name
        assert "\\i " not in text and not re.search(r"(?m)^\\\\", text), name          # runs in the SQL editor too


def test_stage_one_never_creates_write_rules_on_assessment_tables_beyond_insert():
    text = (SCRIPTS / "migration_live_baseline_alignment.sql").read_text().lower()
    for forbidden in ("workflows_update", "agent_event_log_delete", "actions_delete"):
        assert f"create policy {forbidden}" not in text


def test_no_package_file_deletes_tables_columns_or_rows():
    for f in (p for p in PKG.glob("*.sql") if not p.name.startswith("40_")):   # 40_ only attempts it on its own rolled-back rows
        text = f.read_text().lower()
        assert not re.search(r"\bdrop table\b|\bdrop column\b|\btruncate\s+(?!on\b)|\bdelete from\b", text), f.name


def test_security_probes_can_never_keep_anything():
    text = (PKG / "40_security_probes_rollback_only.sql").read_text()
    assert text.rstrip().endswith("end $probe$;")
    assert "raise exception using message = format(E'PROBE REPORT" in text
    assert "auth.users" not in text.split("do $probe$", 1)[1].replace("does not touch auth.users", "")
