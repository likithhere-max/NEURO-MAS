"""
Compare a real database with what the application expects. READ ONLY: it never applies or changes anything.

  1. Run scripts/db_introspect.sql in the Supabase SQL editor and save the result cell as live_schema.json
     (or, if you have psql, pass --database-url; the password stays in your shell, not in this repository).
  2. python scripts/check_schema.py --live live_schema.json

Exit code 0: nothing missing. 1: something is missing or access rules differ. 2: the input could not be read.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED = HERE / "expected_schema.json"
SECTIONS = ("tables", "indexes", "constraints", "policies", "functions")
DESTRUCTIVE = [r"\bdrop\s+table\b", r"\bdrop\s+column\b", r"\btruncate\s+(?!on\b)(table\s+)?(public\.)?\w+",
               r"\bdrop\s+schema\b", r"\bdelete\s+from\s+(public\.)?\w+\s*;"]


def _norm(value) -> str:
    text = re.sub(r"\s+", " ", json.dumps(value, sort_keys=True).lower())
    return text.replace("public.", "").replace("\\n", " ").replace("( ", "(").replace(" )", ")")


def _keys(section: str, data: dict) -> dict:
    return {re.sub(r"\s+", " ", k.replace("public.", "")): v for k, v in data.get(section, {}).items()}


def compare(expected: dict, live: dict) -> dict:
    """{'missing': [...], 'different': [...], 'extra': [...]} of human-readable lines."""
    out = {"missing": [], "different": [], "extra": []}
    for section in SECTIONS:
        want, have = _keys(section, expected), _keys(section, live)
        kind = section[:-1] if section != "indexes" else "index"
        kind = "policy" if section == "policies" else kind
        for name, spec in want.items():
            if name not in have:
                out["missing"].append(f"{kind} {name}")
            elif section == "tables":
                for col, col_type in spec["columns"].items():
                    if col not in have[name]["columns"]:
                        out["missing"].append(f"column {name}.{col} ({col_type})")
                    elif _norm(have[name]["columns"][col]) != _norm(col_type):
                        out["different"].append(f"column {name}.{col}: expected {col_type}, found {have[name]['columns'][col]}")
                if spec["rls"] and not have[name]["rls"]:
                    out["different"].append(f"table {name}: ROW LEVEL SECURITY IS OFF")
            elif section in ("policies", "functions") and _norm(have[name]) != _norm(spec):
                out["different"].append(f"{kind} {name}: definition differs, review it")
        for name in have.keys() - want.keys():
            # An unexpected policy can widen access, so it is a difference, not just extra.
            (out["different"] if section == "policies" else out["extra"]).append(
                f"{kind} {name}" + (": not in this repository, check that it does not widen access"
                                    if section == "policies" else ""))
    return {k: sorted(v) for k, v in out.items()}


def migration_status(stages: list[dict], live: dict, final: dict | None = None) -> list[tuple[str, str, int, int]]:
    """(file, applied|partly applied|not applied, found, total) judged by the objects each script creates.
    Objects that a LATER script removes on purpose (phase 12 drops the patient write policies that earlier scripts
    created) are not expected to exist, so they are left out when `final` (the expected end state) is given."""
    out = []
    for stage in stages:
        found = total = 0
        for section in SECTIONS:
            have = _keys(section, live)
            keep = _keys(section, final) if final is not None else None
            for name, spec in _keys(section, stage["adds"]).items():
                if keep is not None and name not in keep:
                    continue
                if section == "tables" and "columns_only" in spec:
                    for col in spec["columns_only"]:
                        total += 1
                        found += col in have.get(name, {}).get("columns", {})
                else:
                    total += 1
                    found += name in have
        status = "applied" if found == total else "not applied" if not found else "partly applied"
        out.append((stage["file"], status, found, total))
    return out


def destructive_statements(sql: str) -> list[str]:
    code = re.sub(r"--[^\n]*", "", sql)
    return [m.group(0) for pattern in DESTRUCTIVE for m in re.finditer(pattern, code, re.I)]


def read_live(path: str | None, database_url: str | None) -> dict:
    if database_url:
        text = subprocess.run(["psql", database_url, "-XtA", "-v", "ON_ERROR_STOP=1", "-f", str(HERE / "db_introspect.sql")],
                              check=True, capture_output=True, text=True).stdout
    else:
        text = Path(path).read_text(encoding="utf-8-sig")
    data = json.loads(text)
    while isinstance(data, list):                       # the SQL editor's "copy as JSON" wraps the cell in a row
        data = data[0]
    data = data.get("schema", data)
    if isinstance(data, str):
        data = json.loads(data)
    if not data.get("tables"):
        raise ValueError("no tables in this file; paste the whole result of db_introspect.sql")
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--live", help="JSON saved from db_introspect.sql")
    source.add_argument("--database-url", help="read with psql instead")
    args = ap.parse_args(argv)
    expected = json.loads(EXPECTED.read_text())
    try:
        live = read_live(args.live, args.database_url)
    except (OSError, ValueError, KeyError, AttributeError, subprocess.CalledProcessError) as exc:
        print(f"could not read the live schema: {type(exc).__name__}: {exc if isinstance(exc, ValueError) else ''}")
        return 2
    print("Migration scripts:")
    for name, status, found, total in migration_status(expected["stages"], live, expected["final"]):
        print(f"  {status:15} {name}  ({found}/{total})")
    result = compare(expected["final"], live)
    for title in ("missing", "different", "extra"):
        print(f"\n{title.upper()} ({len(result[title])})")
        for line in result[title]:
            print(f"  - {line}")
    return 1 if result["missing"] or result["different"] else 0


if __name__ == "__main__":
    sys.exit(main())
