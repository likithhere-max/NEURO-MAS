"""Inspect a Supabase CLI backup (roles.sql, schema.sql, data.sql) WITHOUT printing row values.

Usage: python -I analyze_dump.py <backup_dir> [expected_counts.json]

Prints a sanitized report: sha256 + size per file, COPY statement per table with row
counts, comparison with expected counts, and presence checks. Password hashes are only
counted (how many look like bcrypt), never shown.
"""
import hashlib, json, re, sys
from pathlib import Path

d = Path(sys.argv[1])
expected = json.loads(Path(sys.argv[2]).read_text()) if len(sys.argv) > 2 else {}
# Tables the Supabase CLI documents as excluded from data.sql (see runbook).
EXCLUDED = ["auth.schema_migrations", "storage.migrations", "supabase_functions.migrations",
            "storage.buckets_vectors", "storage.vector_indexes"]
res = {"files": {}, "copy": {}, "checks": {}}

for name in ("roles.sql", "schema.sql", "data.sql"):
    p = d / name
    if p.exists():
        b = p.read_bytes()
        res["files"][name] = {"bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}
    else:
        res["files"][name] = "MISSING"

data = (d / "data.sql")
if data.exists():
    cur, cols, n, bcrypt = None, [], 0, 0
    pwidx = None
    first = None
    for line in data.read_text(encoding="utf-8", errors="replace").splitlines():
        if first is None and line.strip():
            first = line.strip()
        m = re.match(r'^COPY (\S+) \((.*)\) FROM stdin;$', line)
        if m:
            cur = m.group(1).replace('"', '')
            cols = [c.strip().strip('"') for c in m.group(2).split(',')]
            n = 0
            pwidx = cols.index("encrypted_password") if (cur == "auth.users" and "encrypted_password" in cols) else None
            res["copy"][cur] = {"rows": 0, "columns": len(cols)}
            if pwidx is not None:
                res["copy"][cur]["bcrypt_like_hashes"] = 0
            continue
        if cur and line == r'\.':
            cur = None
            continue
        if cur:
            res["copy"][cur]["rows"] += 1
            if pwidx is not None:
                f = line.split("\t")
                if len(f) > pwidx and f[pwidx].startswith("$2"):
                    res["copy"][cur]["bcrypt_like_hashes"] += 1
    res["checks"]["first_line_is_replica_role"] = bool(first and "session_replication_role" in first)
    res["checks"]["excluded_tables_absent_from_data"] = {t: (t not in res["copy"]) for t in EXCLUDED}
    if expected:
        res["checks"]["expected_vs_copy"] = {
            t: {"expected": e, "in_backup": res["copy"].get(t, {}).get("rows"),
                "ok": res["copy"].get(t, {}).get("rows") == e} for t, e in expected.items()}

sch = d / "schema.sql"
if sch.exists():
    s = sch.read_text(encoding="utf-8", errors="replace")
    res["checks"]["schema_counts"] = {
        "create_table_public": len(re.findall(r'CREATE TABLE (IF NOT EXISTS )?"?public"?\.', s)),
        "create_policy": len(re.findall(r'^CREATE POLICY', s, re.M)),
        "create_function_public": len(re.findall(r'CREATE (OR REPLACE )?FUNCTION "?public"?\.', s)),
        "has_match_knowledge_chunks": "match_knowledge_chunks" in s,
        "create_extension": sorted(set(re.findall(r'CREATE EXTENSION IF NOT EXISTS "?([\w-]+)"?', s))),
        "defines_auth_tables": bool(re.search(r'CREATE TABLE (IF NOT EXISTS )?"?auth"?\.', s)),
        "defines_storage_tables": bool(re.search(r'CREATE TABLE (IF NOT EXISTS )?"?storage"?\.', s)),
    }
rl = d / "roles.sql"
if rl.exists():
    r = rl.read_text(encoding="utf-8", errors="replace")
    res["checks"]["roles_statements"] = len(re.findall(r'^(ALTER|CREATE) ROLE', r, re.M))

print(json.dumps(res, indent=2))
bad = [t for t, v in res["checks"].get("expected_vs_copy", {}).items() if not v["ok"]]
print("MISMATCHES:", bad if bad else "none")
