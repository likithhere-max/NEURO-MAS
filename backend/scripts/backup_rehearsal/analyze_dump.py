"""Inspect a Supabase CLI backup (roles.sql, schema.sql, data.sql) without ever printing row values.

Usage:
  python -I analyze_dump.py <backup_dir> --expected expected_counts.json --objects expected_objects.json
                            [--live live_counts.json] [--out inspection.json]

Exit code: 0 only if EVERY mandatory check is PASS. 1 if any mandatory check is FAIL or NOT TESTED.
2 for bad usage. A missing, empty, undecodable or truncated file is always a FAIL, never a pass.
Password hashes are only counted (shape-checked), never shown. No row data is written to the output.
"""
import argparse, hashlib, json, re, sys
from pathlib import Path

BCRYPT = re.compile(r'^\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}$')
COPY_RE = re.compile(r'^COPY (\S+) \((.*)\) FROM stdin;$')
checks = []


def chk(cid, status, detail="", mandatory=True):
    assert status in ("PASS", "FAIL", "NOT TESTED")
    checks.append({"id": cid, "status": status, "detail": detail, "mandatory": mandatory})


def read_text(path):
    """Return (text, error). Never raises on bad content."""
    try:
        b = path.read_bytes()
    except OSError as e:
        return None, f"unreadable: {type(e).__name__}"
    if not b:
        return None, "file is empty (0 bytes)"
    try:
        return b.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "not valid UTF-8 (malformed or binary)"


def parse_data(text):
    """Parse COPY blocks. Returns (tables, problems, first_line)."""
    tables, problems, first = {}, [], None
    cur = None
    for ln, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if first is None and line.strip():
            first = line.strip()
        if cur is None:
            m = COPY_RE.match(line)
            if m:
                name = m.group(1).replace('"', '')
                cols = [c.strip().strip('"') for c in m.group(2).split(",")]
                if name in tables:
                    problems.append(f"{name}: COPY block appears twice")
                cur = name
                tables[name] = {"rows": 0, "columns": cols, "bad_rows": 0, "bcrypt_hashes": 0, "nonempty_hashes": 0}
                pw = cols.index("encrypted_password") if "encrypted_password" in cols else None
            continue
        if line == r"\.":
            cur = None
            continue
        t = tables[cur]
        t["rows"] += 1
        f = line.split("\t")
        if len(f) != len(t["columns"]):
            t["bad_rows"] += 1
        elif pw is not None:
            v = f[pw]
            if v not in ("", r"\N"):
                t["nonempty_hashes"] += 1
                if BCRYPT.match(v):
                    t["bcrypt_hashes"] += 1
    if cur is not None:
        problems.append(f"{cur}: COPY block is not terminated (file truncated?)")
    return tables, problems, first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--expected", required=True)
    ap.add_argument("--objects", required=True)
    ap.add_argument("--live")
    ap.add_argument("--out")
    a = ap.parse_args()
    d = Path(a.dir)
    try:
        expected = json.loads(Path(a.expected).read_text(encoding="utf-8-sig"))
        obj = json.loads(Path(a.objects).read_text(encoding="utf-8-sig"))
    except Exception as e:
        print(f"FAIL: expectation files unreadable: {type(e).__name__}")
        return 2
    live = None
    if a.live:
        try:
            live = json.loads(Path(a.live).read_text(encoding="utf-8-sig"))
        except Exception:
            chk("live-counts-file", "FAIL", "live counts file missing or malformed")

    files, texts = {}, {}
    for name in ("roles.sql", "schema.sql", "data.sql"):
        p = d / name
        if not p.exists():
            chk(f"file:{name}", "FAIL", "missing")
            continue
        text, err = read_text(p)
        if err:
            chk(f"file:{name}", "FAIL", err)
            continue
        raw = p.read_bytes()
        files[name] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        texts[name] = text
        chk(f"file:{name}", "PASS", f"{len(raw)} bytes")

    # ---- data.sql
    tables = {}
    if "data.sql" in texts:
        tables, problems, first = parse_data(texts["data.sql"])
        chk("data:starts-with-replica-role", "PASS" if first and "session_replication_role" in first and "replica" in first else "FAIL",
            "first line sets session_replication_role=replica" if first and "replica" in first else "first line missing or different")
        chk("data:has-copy-blocks", "PASS" if tables else "FAIL", f"{len(tables)} COPY blocks")
        chk("data:well-formed", "PASS" if not problems and not any(t["bad_rows"] for t in tables.values()) and tables else "FAIL",
            "; ".join(problems) or (f"{sum(t['bad_rows'] for t in tables.values())} rows with wrong column count" if any(t['bad_rows'] for t in tables.values()) else "all COPY blocks terminated, all rows have the right column count"))
        missing = [t for t in expected if t not in tables]
        wrong = {t: (tables[t]["rows"], n) for t, n in expected.items() if t in tables and tables[t]["rows"] != n}
        chk("data:expected-tables-present", "PASS" if not missing else "FAIL", f"{len(expected) - len(missing)}/{len(expected)} present" + (f"; missing: {missing}" if missing else ""))
        chk("data:row-counts-match-expected", "PASS" if not wrong and not missing else "FAIL",
            "all counts equal" if not wrong and not missing else f"mismatch (found, expected): {wrong}" + (f"; absent: {missing}" if missing else ""))
        for cid, tname in (("auth:users", obj["auth_user_table"]), ("auth:identities", obj["auth_identity_table"])):
            ok = tname in tables and tables[tname]["rows"] == expected.get(tname) and tables[tname]["rows"] > 0
            chk(cid, "PASS" if ok else "FAIL", f"{tables.get(tname, {}).get('rows', 'absent')} rows, expected {expected.get(tname)}")
        u = tables.get(obj["auth_user_table"])
        if u:
            ok = u["nonempty_hashes"] == u["rows"] and u["bcrypt_hashes"] == u["rows"] and u["rows"] > 0
            chk("auth:password-hashes", "PASS" if ok else "FAIL",
                f"{u['bcrypt_hashes']} bcrypt-shaped of {u['nonempty_hashes']} non-empty hashes, {u['rows']} users (values not shown)")
        else:
            chk("auth:password-hashes", "FAIL", "auth.users absent, nothing to count")
        for t in obj["storage_tables"]:
            chk(f"storage:{t}", "PASS" if t in tables and tables[t]["rows"] == expected.get(t, tables.get(t, {}).get("rows")) else "FAIL",
                f"{tables.get(t, {}).get('rows', 'absent')} rows")
        present_ex = [t for t in obj["excluded_tables"] if t in tables]
        chk("data:documented-exclusions-absent", "PASS" if not present_ex else "FAIL",
            "none of the 5 excluded tables is in data.sql" if not present_ex else f"present although excluded: {present_ex}")
        extra = sorted(t for t in tables if t not in expected and tables[t]["rows"] > 0)
        chk("data:other-tables-with-rows", "PASS", f"info only: {extra or 'none'}", mandatory=False)
        if live is not None:
            diff = {t: (tables.get(t, {}).get("rows"), v) for t, v in live.items() if tables.get(t, {}).get("rows") != v}
            chk("data:dump-equals-live-counts", "PASS" if not diff else "FAIL",
                "dump row counts equal the live psql counts" if not diff else f"differ (dump, live): {diff}")
        else:
            chk("data:dump-equals-live-counts", "NOT TESTED", "no live counts supplied", mandatory=False)

    # ---- schema.sql
    if "schema.sql" in texts:
        s = texts["schema.sql"]
        pub = set(re.findall(r'CREATE TABLE (?:IF NOT EXISTS )?"?public"?\."?(\w+)"?', s))
        miss = [t for t in obj["public_tables"] if t not in pub]
        chk("schema:public-tables", "PASS" if not miss else "FAIL", f"{len(pub)} public tables" + (f"; missing {miss}" if miss else ""))
        pol = len(re.findall(r'^CREATE POLICY', s, re.M))
        chk("schema:policy-count", "PASS" if pol == obj["policy_count"] else "FAIL", f"{pol} policies, expected {obj['policy_count']}")
        exts = set(re.findall(r'CREATE EXTENSION IF NOT EXISTS "?([\w-]+)"?', s))
        mx = [e for e in obj["required_extensions"] if e not in exts]
        chk("schema:required-extensions", "PASS" if not mx else "FAIL", f"found {sorted(exts)}" + (f"; missing {mx}" if mx else ""))
        ax = [e for e in obj["advisory_extensions"] if e not in exts]
        chk("schema:advisory-extensions", "PASS" if not ax else "NOT TESTED", "present" if not ax else f"not listed in schema.sql: {ax} (Supabase may create them itself)", mandatory=False)
        funcs = set(re.findall(r'CREATE (?:OR REPLACE )?FUNCTION "?public"?\."?(\w+)"?', s))
        mf = [f for f in obj["functions_required"] if f not in funcs]
        chk("schema:required-functions", "PASS" if not mf else "FAIL", f"public functions: {sorted(funcs) or 'none'}" + (f"; missing {mf}" if mf else ""))
        for f in obj["functions_known_missing"]:
            chk(f"schema:known-gap:{f}", "PASS", "present in schema.sql" if f in funcs or f in s else "absent, as expected for the test project (the gap documented in Phase 2A)", mandatory=False)
        managed = re.findall(r'CREATE TABLE (?:IF NOT EXISTS )?"?(auth|storage)"?\.', s)
        chk("schema:managed-schemas-not-defined", "PASS" if not managed else "FAIL",
            "no CREATE TABLE for auth/storage (documented exclusion)" if not managed else f"unexpected managed-schema tables: {len(managed)}")
        rls = len(re.findall(r'ENABLE ROW LEVEL SECURITY', s))
        chk("schema:rls-enabled-statements", "PASS" if rls >= len(obj["public_tables"]) else "NOT TESTED", f"{rls} statements", mandatory=False)

    if "roles.sql" in texts:
        chk("roles:has-role-statements", "PASS" if re.search(r'\bROLE\b', texts["roles.sql"]) else "NOT TESTED", "roles.sql mentions roles" if re.search(r'\bROLE\b', texts["roles.sql"]) else "no ROLE statement (may be legitimately small)", mandatory=False)

    mand = [c for c in checks if c["mandatory"]]
    ok = all(c["status"] == "PASS" for c in mand)
    result = {"verdict": "PASS" if ok else "FAIL", "files": files, "checks": checks,
              "tables_in_data": {t: {"rows": v["rows"]} for t, v in tables.items()}}
    if a.out:
        Path(a.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    for c in checks:
        print(f"[{c['status']:10}] {c['id']}{'' if c['mandatory'] else ' (advisory)'}: {c['detail']}")
    print(f"INSPECTION VERDICT: {result['verdict']}  ({sum(c['status']=='PASS' for c in mand)}/{len(mand)} mandatory checks passed)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
