"""SYNTHETIC self-tests for the backup rehearsal scripts.

Everything here uses made-up fixtures, fake `supabase`/`psql`/`docker` programs and a local mock of the
Auth/Storage API on 127.0.0.1. Passing these tests shows the SCRIPTS' logic. It says NOTHING about real
Supabase behaviour: that needs the real run on the test project.

Run:  NMAS_PWSH=/path/to/pwsh python -m pytest backend/scripts/backup_rehearsal/tests -v
"""
import json, os, shutil, stat, subprocess, sys, threading, time, secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import pytest

HERE = Path(__file__).resolve().parent.parent
PWSH = os.environ.get("NMAS_PWSH") or shutil.which("pwsh")
EXPECTED = json.loads((HERE / "expected_counts.json").read_text())
OBJ = json.loads((HERE / "expected_objects.json").read_text())
BC = "$2a$10$" + "A" * 53
FAKE_URL = "postgresql://postgres.rtzpezgkjzsrsouihkhf:S3cret%40pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"


# ------------------------------------------------------------------ fixture dump builder
def build_dump(d: Path, **kw):
    d.mkdir(parents=True, exist_ok=True)
    counts = dict(EXPECTED)
    counts.update(kw.get("counts", {}))
    drop = set(kw.get("drop_tables", []))
    out = ["SET session_replication_role = replica;", ""]
    for t, n in counts.items():
        if t in drop:
            continue
        cols = ["id", "email", "encrypted_password"] if t == "auth.users" else ["id", "v"]
        schema, name = t.split(".")
        collist = ", ".join('"' + c + '"' for c in cols)
        out.append(f'COPY "{schema}"."{name}" ({collist}) FROM stdin;')
        for i in range(n):
            out.append("\t".join([f"{i}", f"u{i}@example.com", kw.get("hash", BC)] if t == "auth.users" else [f"{i}", "x"]))
        out += ["\\.", ""]
    for t in kw.get("extra_tables", []):
        s, n = t.split(".")
        out += [f'COPY "{s}"."{n}" ("id") FROM stdin;', "1", "\\.", ""]
    data = "\n".join(out) + "\n"
    if kw.get("truncate"):
        data = data[: data.rindex("\\.")]
    schema = ["CREATE EXTENSION IF NOT EXISTS \"vector\" WITH SCHEMA \"public\";",
              "CREATE EXTENSION IF NOT EXISTS \"pgcrypto\" WITH SCHEMA \"extensions\";",
              "CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\" WITH SCHEMA \"extensions\";"]
    for t in OBJ["public_tables"]:
        schema += [f'CREATE TABLE IF NOT EXISTS "public"."{t}" ("id" uuid);', f'ALTER TABLE "public"."{t}" ENABLE ROW LEVEL SECURITY;']
    schema += [f'CREATE POLICY "p{i}" ON "public"."alerts" FOR SELECT;' for i in range(kw.get("policies", OBJ["policy_count"]))]
    if kw.get("managed_tables"):
        schema.append('CREATE TABLE "auth"."users" ("id" uuid);')
    files = {"roles.sql": "ALTER ROLE \"authenticated\" SET statement_timeout TO '8s';\n",
             "schema.sql": "\n".join(schema) + "\n", "data.sql": data}
    for name, text in files.items():
        if name in kw.get("missing", []):
            continue
        (d / name).write_text("" if name in kw.get("zero", []) else text)
    return d


def run_an(d, live=None):
    cmd = [sys.executable, "-I", str(HERE / "analyze_dump.py"), str(d), "--expected", str(HERE / "expected_counts.json"),
           "--objects", str(HERE / "expected_objects.json"), "--out", str(d / "inspection.json")]
    if live:
        (d / "live.json").write_text(json.dumps(live))
        cmd += ["--live", str(d / "live.json")]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout


def status_of(out, cid):
    for line in out.splitlines():
        if f"] {cid}" in line:
            return line.split("]")[0].strip("[ ")
    return None


# ------------------------------------------------------------------ analyzer scenarios
def test_a1_successful_dump_analysis(tmp_path):
    d = build_dump(tmp_path / "ok")
    code, out = run_an(d, live=EXPECTED)
    assert code == 0, out
    assert "INSPECTION VERDICT: PASS" in out
    assert "bcrypt-shaped of 4" in out
    assert BC not in out  # hashes are never printed
    assert BC not in (d / "inspection.json").read_text()


@pytest.mark.parametrize("kw,check", [
    ({"missing": ["data.sql"]}, "file:data.sql"),
    ({"missing": ["schema.sql"]}, "file:schema.sql"),
    ({"missing": ["roles.sql"]}, "file:roles.sql"),
    ({"zero": ["data.sql"]}, "file:data.sql"),
    ({"zero": ["schema.sql"]}, "file:schema.sql"),
])
def test_a2_a3_missing_or_zero_byte_files_fail(tmp_path, kw, check):
    code, out = run_an(build_dump(tmp_path / "d", **kw))
    assert code == 1 and "INSPECTION VERDICT: FAIL" in out
    assert status_of(out, check) == "FAIL"


def test_a4_incorrect_table_counts_fail(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", counts={"public.patients": 1}))
    assert code == 1
    assert status_of(out, "data:row-counts-match-expected") == "FAIL" and "public.patients" in out


def test_a5_missing_auth_data_fails(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", drop_tables=["auth.users", "auth.identities"]))
    assert code == 1
    assert status_of(out, "auth:users") == "FAIL" and status_of(out, "auth:identities") == "FAIL"
    assert status_of(out, "auth:password-hashes") == "FAIL"


def test_a5b_bad_password_hash_shape_fails(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", hash="plaintext-not-a-hash"))
    assert code == 1 and status_of(out, "auth:password-hashes") == "FAIL"


def test_a6_missing_storage_metadata_fails(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", drop_tables=["storage.buckets", "storage.objects"]))
    assert code == 1
    assert status_of(out, "storage:storage.buckets") == "FAIL" and status_of(out, "storage:storage.objects") == "FAIL"


def test_a7_excluded_table_present_fails(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", extra_tables=["storage.buckets_vectors"]))
    assert code == 1 and status_of(out, "data:documented-exclusions-absent") == "FAIL"


def test_a8_truncated_data_file_fails(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", truncate=True))
    assert code == 1 and status_of(out, "data:well-formed") == "FAIL"


def test_a9_schema_problems_fail(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d", policies=30))
    assert code == 1 and status_of(out, "schema:policy-count") == "FAIL"
    code, out = run_an(build_dump(tmp_path / "e", managed_tables=True))
    assert code == 1 and status_of(out, "schema:managed-schemas-not-defined") == "FAIL"


def test_a10_garbage_file_is_a_fail_not_a_pass(tmp_path):
    d = build_dump(tmp_path / "d")
    (d / "data.sql").write_bytes(b"\xff\xfe\x00garbage")
    code, out = run_an(d)
    assert code == 1 and status_of(out, "file:data.sql") == "FAIL"
    (d / "data.sql").write_text("pg_dump: error: connection failed\n")
    code, out = run_an(d)
    assert code == 1 and status_of(out, "data:has-copy-blocks") == "FAIL"


def test_a11_live_count_mismatch_fails(tmp_path):
    live = dict(EXPECTED); live["public.alerts"] = 99
    code, out = run_an(build_dump(tmp_path / "d"), live=live)
    assert code == 1 and status_of(out, "data:dump-equals-live-counts") == "FAIL"


def test_a12_known_missing_function_is_reported_not_hidden(tmp_path):
    code, out = run_an(build_dump(tmp_path / "d"))
    assert code == 0 and "known-gap:match_knowledge_chunks" in out and "absent, as expected" in out


# ------------------------------------------------------------------ PowerShell script with fake CLIs
def make_shims(bindir: Path, fixture: Path):
    bindir.mkdir(parents=True, exist_ok=True)
    (bindir / "supabase").write_text(f"""#!/bin/bash
if [ "$1" = "--version" ]; then echo 2.99.0; exit 0; fi
case "$FAKE_MODE" in
  fail_schema) if [[ " $* " == *" -f "*schema.sql* ]]; then echo "pg_dump failed for $4" >&2; exit 1; fi;;
  fail_data)   if [[ " $* " == *data.sql* ]]; then echo "boom connecting to $4" >&2; exit 1; fi;;
esac
out=""; prev=""
for a in "$@"; do if [ "$prev" = "-f" ]; then out="$a"; fi; prev="$a"; done
echo "$* " >> "$FAKE_LOG"
case "$FAKE_MODE" in
  nofile_data) if [[ "$out" == *data.sql ]]; then exit 0; fi;;
  zero_data)   if [[ "$out" == *data.sql ]]; then : > "$out"; exit 0; fi;;
esac
cp "{fixture}/$(basename "$out")" "$out"
""")
    (bindir / "docker").write_text('#!/bin/bash\nif [ "$FAKE_MODE" = "nodocker" ]; then echo "Cannot connect to the Docker daemon" >&2; exit 1; fi\necho 27.0.1\n')
    (bindir / "pg_dump").write_text('#!/bin/bash\necho "pg_dump (PostgreSQL) ${FAKE_PG_VERSION:-17.2}"\n')
    (bindir / "psql").write_text(f"""#!/bin/bash
if [ "$1" = "--version" ]; then echo "psql (PostgreSQL) ${{FAKE_PG_VERSION:-17.2}}"; exit 0; fi
for a in "$@"; do case "$a" in *"select count(*) from "*) t="${{a##* }}";; esac; done
python3 -c "import json,sys; print(json.load(open('{HERE}/expected_counts.json'))['$t'])"
""")
    for f in bindir.iterdir():
        f.chmod(f.stat().st_mode | stat.S_IEXEC)


def run_ps(tmp, mode="ok", url=FAKE_URL, pgver="17.2", fixture_kw=None):
    fx = build_dump(tmp / "fx", **(fixture_kw or {}))
    bindir = tmp / "bin"
    make_shims(bindir, fx)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", FAKE_MODE=mode, FAKE_LOG=str(tmp / "calls.log"),
               FAKE_PG_VERSION=pgver, TESTCONN=url)
    p = subprocess.run([PWSH, "-NoProfile", "-File", str(HERE / "run_cli_backup.ps1"), "-OutRoot", str(tmp / "out"),
                        "-PythonExe", sys.executable, "-ConnStringEnvVar", "TESTCONN"], capture_output=True, text=True, env=env, timeout=170)
    log = next((tmp / "out").glob("run-*/cli_backup_run.log"), None)
    return p, (log.read_text() if log else ""), tmp / "out"


needs_pwsh = pytest.mark.skipif(not PWSH, reason="pwsh not available")


@needs_pwsh
def test_p1_full_successful_run_with_fake_cli(tmp_path):
    p, log, out = run_ps(tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "OVERALL: PASS" in p.stdout
    run = next(out.glob("run-*"))
    assert all((run / n).stat().st_size > 0 for n in ("roles.sql", "schema.sql", "data.sql", "SHA256SUMS.txt", "inspection.json"))
    calls = (tmp_path / "calls.log").read_text()
    assert "storage.buckets_vectors" in calls and "storage.vector_indexes" in calls and "--role-only" in calls
    assert "S3cret" not in p.stdout + log and "pooler.supabase.com:5432" not in p.stdout + log


@needs_pwsh
@pytest.mark.parametrize("mode,failname", [("fail_schema", "schema.sql"), ("fail_data", "data.sql")])
def test_p2_failed_dump_command_stops_the_run(tmp_path, mode, failname):
    p, log, out = run_ps(tmp_path, mode=mode)
    assert p.returncode == 1 and "OVERALL: FAIL" in p.stdout
    assert f"[FAIL      ] dump {failname}: exit code" in p.stdout
    assert "S3cret" not in p.stdout + log and "postgresql://postgres" not in p.stdout + log   # redacted
    assert "dump inspection" not in p.stdout                                         # never continued to analysis
    if mode == "fail_schema":
        assert "data.sql" not in (tmp_path / "calls.log").read_text()               # later dump NOT attempted


@needs_pwsh
@pytest.mark.parametrize("mode", ["nofile_data", "zero_data"])
def test_p3_missing_or_zero_byte_file_stops_the_run(tmp_path, mode):
    p, log, out = run_ps(tmp_path, mode=mode)
    assert p.returncode == 1 and "[FAIL      ] dump data.sql: file created" in p.stdout
    assert "OVERALL: PASS" not in p.stdout


@needs_pwsh
@pytest.mark.parametrize("url", [
    "postgresql://postgres.abcdefghijklmnopqrst:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres",   # another project
    "postgresql://postgres.rtzpezgkjzsrsouihkhf:pw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",   # transaction pooler
    "postgresql://postgres:pw@db.rtzpezgkjzsrsouihkhf.supabase.co:5432/postgres",                          # direct, wrong user
    "not-a-url-but-secret-value-12345",
])
def test_p4_invalid_connection_string_is_refused_before_anything_runs(tmp_path, url):
    p, log, out = run_ps(tmp_path, url=url)
    assert p.returncode == 1 and "nothing was run" in p.stdout.lower()
    assert not (tmp_path / "calls.log").exists()                                     # the CLI was never called
    assert "secret-value-12345" not in p.stdout + log


@needs_pwsh
def test_p5_old_postgres_client_and_no_docker_fail(tmp_path):
    p, *_ = run_ps(tmp_path / "a", pgver="16.4")
    assert p.returncode == 1 and "older than PostgreSQL 17" in p.stdout
    p, *_ = run_ps(tmp_path / "b", mode="nodocker")
    assert p.returncode == 1 and "Docker Desktop is not running" in p.stdout


@needs_pwsh
def test_p6_bad_dump_content_gives_overall_fail(tmp_path):
    p, log, out = run_ps(tmp_path, fixture_kw={"counts": {"public.patients": 1}})
    assert p.returncode == 1 and "OVERALL: FAIL" in p.stdout and "dump inspection (all mandatory checks)" in p.stdout


# ------------------------------------------------------------------ mock Auth + Storage API
# Fake keys in the real formats. They are made up, used only against the loopback mock, and never sent anywhere else.
REF = "rtzpezgkjzsrsouihkhf"
PUB_KEY = "sb_publishable_" + "FakePub0_-" * 3
SVC_KEY = "sb_secret_" + "FakeSec9_-" * 3


def fake_jwt(claims):
    import base64
    enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'HS256', 'typ': 'JWT'})}.{enc(claims)}.fakesignature_not_valid"


class Mock:
    def __init__(self, **opt):
        self.opt = opt
        self.users = {"rehearsal-patient-a@example.com": ("pwA-fictional-1", True), "rehearsal-patient-b@example.com": ("pwB-fictional-2", True),
                      "rehearsal-clinician-c@example.com": ("pwC-fictional-3", True), "rehearsal-unconfirmed-d@example.com": ("pwD-fictional-4", False)}
        self.rt, self.at, self.objs, self.requests = {}, {}, {}, []
        self.reuse = 0.4
        self.lock = threading.Lock()

    def issue(self, email, session=None, parent=None):
        session = session or secrets.token_hex(4)
        a, r = "at-" + secrets.token_hex(8), "rt-" + secrets.token_hex(8)
        self.at[a] = (email, session)
        self.rt[r] = {"email": email, "session": session, "revoked": None}
        if parent:
            self.rt[parent]["revoked"] = time.time()
        return {"access_token": a, "refresh_token": r, "user": {"email": email}}


def start_mock(**opt):
    m = Mock(**opt)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def reply(self, code, obj=None, raw=None, gateway=True, ctype=None):
            body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
            self.send_response(code); self.send_header("Content-Length", str(len(body)))
            if ctype: self.send_header("Content-Type", ctype)
            if gateway and not m.opt.get("no_gateway_header"): self.send_header("sb-gateway-version", "1")
            self.end_headers(); self.wfile.write(body)
        def who(self):
            key = self.headers.get("apikey", ""); ba = self.headers.get("Authorization", "")[7:]
            return key, ba
        def body(self):
            n = int(self.headers.get("Content-Length") or 0); return self.rfile.read(n) if n else b""
        def do_GET(self): self.h("GET")
        def do_POST(self): self.h("POST")
        def do_DELETE(self): self.h("DELETE")
        def h(self, method):
            u = urlparse(self.path); q = parse_qs(u.query); p = u.path; key, ba = self.who(); data = self.body()
            m.requests.append((method, p, key, ba, data))
            if m.opt.get("cdn_reject_pub") and not key.startswith("sb_secret_"):
                # what happened on 2026-12-22: a bare 400 from in front of Supabase, no gateway header, not JSON
                return self.reply(400, raw=b"<html>400 Bad Request LEAKME-token-123</html>", gateway=False, ctype="text/html")
            with m.lock:
                if p == "/auth/v1/health": return self.reply(200, {"ok": 1})
                if p == "/auth/v1/token" and q.get("grant_type") == ["password"] and m.opt.get("login_503"):
                    return self.reply(503, {"code": 503, "msg": "upstream down"})
                if p == "/auth/v1/token" and q.get("grant_type") == ["refresh_token"] and m.opt.get("refresh_500"):
                    return self.reply(500, {"code": 500, "error_code": "unexpected_failure"})
                if p == "/auth/v1/token" and q.get("grant_type") == ["refresh_token"] and m.opt.get("refresh_odd_400"):
                    return self.reply(400, {"error_code": "validation_failed"})
                if p == "/auth/v1/logout" and m.opt.get("logout_cdn"):
                    return self.reply(400, raw=b"<html>bad request</html>", gateway=False, ctype="text/html")
                if p == "/auth/v1/token" and q.get("grant_type") == ["password"]:
                    d = json.loads(data); pw = m.users.get(d["email"])
                    if not pw or pw[0] != d["password"]:
                        if m.opt.get("echo_secrets"):
                            return self.reply(400, {"error_code": "invalid_credentials", "message": f"bad login key={key} pw={d['password']}"})
                        return self.reply(400, {"error_code": "invalid_credentials"})
                    if not pw[1]: return self.reply(400, {"error_code": "email_not_confirmed"})
                    return self.reply(200, m.issue(d["email"]))
                if p == "/auth/v1/token" and q.get("grant_type") == ["refresh_token"]:
                    t = m.rt.get(json.loads(data)["refresh_token"])
                    if not t: return self.reply(400, {"error_code": "refresh_token_not_found"})
                    if t["revoked"] and not m.opt.get("lax_reuse") and time.time() - t["revoked"] > m.reuse:
                        for v in m.rt.values():
                            if v["session"] == t["session"]: v["revoked"] = v["revoked"] or time.time()
                        return self.reply(400, {"error_code": "refresh_token_already_used"})
                    if t["revoked"] is None or time.time() - t["revoked"] <= m.reuse or m.opt.get("lax_reuse"):
                        old = [k for k, v in m.rt.items() if v is t][0]
                        return self.reply(200, m.issue(t["email"], t["session"], parent=old if not t["revoked"] else None))
                if p == "/auth/v1/user":
                    a = m.at.get(ba)
                    return self.reply(200, {"email": a[0]}) if a else self.reply(403, {"error_code": "bad_jwt"})
                if p == "/auth/v1/logout":
                    a = m.at.get(ba)
                    if not a: return self.reply(401, {"error_code": "bad_jwt"})
                    scope = q.get("scope", ["global"])[0]
                    for v in m.rt.values():
                        if (scope == "local" and v["session"] == a[1]) or (scope == "global" and v["email"] == a[0]): v["revoked"] = time.time() - 100
                    return self.reply(204)
                if p.startswith("/storage/v1/object/"):
                    svc = key.startswith("sb_secret_")
                    rest = p[len("/storage/v1/object/"):]
                    if rest.startswith("info/"):
                        o = m.objs.get(rest[5:])
                        return self.reply(200, {"size": len(o), "content_type": "text/plain"}) if o is not None and svc else self.reply(404, {"error": "not_found"})
                    if not svc and method == "GET" and m.opt.get("reads_drop"):
                        self.close_connection = True; return                      # network failure: no answer at all
                    if not svc and method == "GET" and m.opt.get("reads_500"):
                        return self.reply(500, {"code": "InternalError", "message": "boom"})
                    if not svc and method == "GET" and m.opt.get("reads_429"):
                        return self.reply(429, {"code": "too many requests"})
                    if not svc and method == "GET" and m.opt.get("reads_odd_400"):
                        return self.reply(400, {"code": "InvalidRequest", "message": "something else"})
                    if rest.startswith("public/"): return self.reply(404, {"code": "NoSuchBucket", "message": "Bucket not found"})
                    if method == "POST":
                        if svc or m.opt.get("patient_upload_allowed"): m.objs[rest] = data; return self.reply(200, {"Key": rest})
                        if m.opt.get("upload_invalid_jwt"): return self.reply(401, {"code": "InvalidJWT", "message": "jwt malformed"})
                        if m.opt.get("upload_500"): return self.reply(500, {"code": "DatabaseError", "message": "db down"})
                        if m.opt.get("upload_odd_400"): return self.reply(400, {"code": "InvalidKey", "message": "bad key"})
                        if m.opt.get("new_format"): return self.reply(403, {"code": "AccessDenied", "message": "denied"})
                        # legacy envelope as observed on Supabase: HTTP 400 carrying the real 403 inside
                        return self.reply(400, {"statusCode": "403", "error": "Unauthorized", "message": "new row violates row-level security policy"})
                    if method == "GET":
                        o = m.objs.get(rest)
                        if o is not None and (svc or m.opt.get("leak_anon")): return self.reply(200, raw=o)
                        if m.opt.get("new_format"): return self.reply(404, {"code": "NoSuchKey", "message": "Object not found"})
                        return self.reply(400, {"statusCode": "404", "error": "not_found", "message": "Object not found"})
                    if method == "DELETE":
                        if m.opt.get("delete_fails"): return self.reply(500, {"error": "boom"})
                        m.objs.pop(rest, None); return self.reply(200, {"message": "deleted"})
                self.reply(404, {"error": "nope"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return m, srv


def accounts_file(tmp):
    m = {"patient-a": "rehearsal-patient-a@example.com", "patient-b": "rehearsal-patient-b@example.com",
         "clinician-c": "rehearsal-clinician-c@example.com", "unconfirmed-d": "rehearsal-unconfirmed-d@example.com"}
    pws = {"patient-a": "pwA-fictional-1", "patient-b": "pwB-fictional-2", "clinician-c": "pwC-fictional-3", "unconfirmed-d": "pwD-fictional-4"}
    f = tmp / "acc.json"
    f.write_text(json.dumps({k: {"id": "id-" + k, "email": e, "pw": pws[k]} for k, e in m.items()}))
    return f


def run_auth(tmp, svc=SVC_KEY, pub=PUB_KEY, accounts=None, expect_results=True, **opt):
    mock, srv = start_mock(**opt)
    env = dict(os.environ, NMAS_TEST_BASE_URL=f"http://127.0.0.1:{srv.server_address[1]}", NMAS_SELFTEST_KEYS=f"{pub}|{svc}")
    p = subprocess.run([sys.executable, "-I", str(HERE / "auth_storage_rehearsal.py"), "--accounts", str(accounts or accounts_file(tmp)), "--out", str(tmp / "r.json"), "--reuse-wait", "1"],
                       capture_output=True, text=True, env=env, timeout=120)
    srv.shutdown()
    r = json.loads((tmp / "r.json").read_text()) if expect_results else None
    return p, mock, r


def res(r, needle):
    return next(x["result"] for x in r if needle in x["test"])


def test_s1_auth_storage_happy_path_and_no_secret_leak(tmp_path):
    p, mock, r = run_auth(tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "OVERALL: PASS" in p.stdout and mock.objs == {}          # cleanup really emptied the mock bucket
    blob = p.stdout + p.stderr + json.dumps(r)
    for secret in ("pwA-fictional-1", "pwB-fictional-2", SVC_KEY, PUB_KEY, SVC_KEY[10:], PUB_KEY[15:]):
        assert secret not in blob
    assert all(not any(t.startswith(x) for x in ("at-", "rt-")) for t in [w for w in blob.replace('"', " ").split()]), "token leaked"
    assert res(r, "wrong password") == "PASS" and res(r, "unconfirmed") == "PASS"
    assert res(r, "'Confirm email' switch") == "NOT TESTED"
    for reader in ("the anon key", "the public URL", "signed-in patient-a", "signed-in patient-b"):
        assert res(r, f"private bucket refuses {reader}") == "PASS"          # all four readers really tried
    assert res(r, "patient upload") == "PASS"


def test_s2_lax_refresh_reuse_is_reported_as_fail_not_hidden(tmp_path):
    p, mock, r = run_auth(tmp_path, lax_reuse=True)
    assert p.returncode == 1 and res(r, "refused after") == "FAIL"


def test_s3_leaky_private_bucket_is_a_fail(tmp_path):
    p, mock, r = run_auth(tmp_path, leak_anon=True)
    assert p.returncode == 1 and res(r, "private bucket") == "FAIL"


def test_s4_patient_upload_allowed_is_a_fail_and_gets_cleaned_up(tmp_path):
    p, mock, r = run_auth(tmp_path, patient_upload_allowed=True)
    assert p.returncode == 1 and res(r, "patient upload") == "FAIL" and mock.objs == {}


def test_s5_cleanup_failure_is_reported_loudly(tmp_path):
    p, mock, r = run_auth(tmp_path, delete_fails=True)
    assert p.returncode == 1 and "LEFTOVER OBJECT" in p.stdout and any(x["test"] == "LEFTOVER" for x in r)
    assert len(mock.objs) == 1                                     # the test file really is still there, and we said so


def test_s6_no_service_key_marks_storage_not_tested(tmp_path):
    p, mock, r = run_auth(tmp_path, svc="")
    assert p.returncode == 0 and res(r, "storage: upload") == "NOT TESTED"
    assert "NOT TESTED" in p.stdout.splitlines()[-1] or "NOT TESTED" in p.stdout


def test_s7_network_failure_is_blocked_not_pass(tmp_path):
    env = dict(os.environ, NMAS_TEST_BASE_URL="http://127.0.0.1:9", NMAS_SELFTEST_KEYS=f"{PUB_KEY}|")
    p = subprocess.run([sys.executable, "-I", str(HERE / "auth_storage_rehearsal.py"), "--accounts", str(accounts_file(tmp_path)), "--out", str(tmp_path / "r.json")],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 1 and json.loads((tmp_path / "r.json").read_text())[0]["result"] == "BLOCKED"


def test_s8_wrong_project_override_and_wrong_key_types_refused(tmp_path):
    env = dict(os.environ, NMAS_TEST_BASE_URL="https://production.example.com")
    p = subprocess.run([sys.executable, "-I", str(HERE / "auth_storage_rehearsal.py"), "--accounts", str(accounts_file(tmp_path))], capture_output=True, text=True, env=env)
    assert p.returncode != 0 and "Refusing" in (p.stdout + p.stderr)
    mock, srv = start_mock()
    env = dict(os.environ, NMAS_TEST_BASE_URL=f"http://127.0.0.1:{srv.server_address[1]}", NMAS_SELFTEST_KEYS=f"{SVC_KEY}|")
    p = subprocess.run([sys.executable, "-I", str(HERE / "auth_storage_rehearsal.py"), "--accounts", str(accounts_file(tmp_path))], capture_output=True, text=True, env=env)
    srv.shutdown()
    assert p.returncode != 0 and "PUBLISHABLE" in (p.stdout + p.stderr) and mock.requests == []


def test_s9_a_server_that_echoes_secrets_cannot_make_the_script_print_them(tmp_path):
    p, mock, r = run_auth(tmp_path, echo_secrets=True)
    blob = p.stdout + p.stderr + json.dumps(r)
    assert PUB_KEY not in blob and PUB_KEY[15:] not in blob and "pwA-fictional-1" not in blob and "-wrong" not in blob
    assert "bad login" not in blob                     # free-text 'message' fields are never reported
    assert res(r, "wrong password") == "PASS"          # the machine code invalid_credentials is still read


# ------------------------------------------------------------------ key validation (2026-12-22 fix), offline unit tests
def _load_script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("auth_storage_rehearsal", HERE / "auth_storage_rehearsal.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


A = _load_script()
ANON_JWT = fake_jwt({"iss": "supabase", "ref": REF, "role": "anon"})
SERVICE_JWT = fake_jwt({"iss": "supabase", "ref": REF, "role": "service_role"})
OTHER_ANON = fake_jwt({"iss": "supabase", "ref": "abcdefghijklmnopqrst", "role": "anon"})
OTHER_SERVICE = fake_jwt({"iss": "supabase", "ref": "abcdefghijklmnopqrst", "role": "service_role"})
NOREF_ANON = fake_jwt({"iss": "supabase", "role": "anon"})
AUTHED_JWT = fake_jwt({"iss": "supabase", "ref": REF, "role": "authenticated"})


@pytest.mark.parametrize("key", [PUB_KEY, ANON_JWT])
def test_k1_valid_publishable_formats_accepted(key):
    assert A.key_problem(key, "publishable") is None


@pytest.mark.parametrize("key", [SVC_KEY, SERVICE_JWT])
def test_k2_valid_secret_formats_accepted(key):
    assert A.key_problem(key, "secret") is None


@pytest.mark.parametrize("key,why", [
    (SVC_KEY, "SECRET key was entered in the PUBLISHABLE"),
    (SERVICE_JWT, "SERVICE ROLE key was entered in the PUBLISHABLE"),
    (OTHER_ANON, "different project"),
    (NOREF_ANON, "different project"),
    (AUTHED_JWT, "not an anon key"),
    ("sb_publishable_short", "not an sb_publishable_ key"),
    ("sb_publishable_AbCdEf...", "not an sb_publishable_ key"),
    ("sb_publishable_AbCdEf\u2026", "non-ASCII"),
    ("not-a-key-at-all-xxxxxxxxxxxxxxxx", "not an sb_publishable_ key"),
    ("", "empty"),
])
def test_k3_bad_publishable_keys_refused(key, why):
    msg = A.key_problem(key, "publishable")
    assert msg and why in msg
    if len(key) > 16:
        assert key[12:] not in msg            # no part of the key is echoed


@pytest.mark.parametrize("key,why", [
    (PUB_KEY, "PUBLISHABLE key was entered in the SECRET"),
    (ANON_JWT, "not a service_role key"),
    (OTHER_SERVICE, "different project"),
    ("sb_secret_tooshort", "not an sb_secret_ key"),
])
def test_k4_bad_secret_keys_refused(key, why):
    msg = A.key_problem(key, "secret")
    assert msg and why in msg
    assert key[12:] not in msg


@pytest.mark.parametrize("field,key", [
    ("publishable", "\x16"),                          # the likely 2026-12-22 failure: Ctrl+V as a raw character
    ("publishable", PUB_KEY + "\x16"),
    ("publishable", "\x16" + PUB_KEY),
    ("publishable", PUB_KEY[:20] + "\u00a0" + PUB_KEY[20:]),   # non-breaking space inside
    ("publishable", PUB_KEY[:20] + "\t" + PUB_KEY[20:]),
    ("publishable", PUB_KEY[:20] + "\u200b" + PUB_KEY[20:]),   # zero-width space
    ("publishable", ANON_JWT[:30] + "\x1b" + ANON_JWT[30:]),
    ("secret", SVC_KEY + "\x16"),
    ("secret", SVC_KEY[:15] + " " + SVC_KEY[15:]),
])
def test_k5_control_and_non_printable_characters_refused(field, key):
    msg = A.key_problem(key, field)
    assert msg and "non-printable" in msg and "U+" in msg
    clean = "".join(c for c in key if c.isprintable() and not c.isspace())
    if len(clean) > 16:
        assert clean[12:] not in msg


@pytest.mark.parametrize("pub,svc", [
    ("\x16", SVC_KEY),                     # bad publishable, good secret: still nothing is sent
    (PUB_KEY, SVC_KEY + "\x16"),
    (OTHER_ANON, SVC_KEY),
    (PUB_KEY, OTHER_SERVICE),
    (PUB_KEY, PUB_KEY),
])
def test_k6_refused_keys_send_nothing_and_print_nothing(tmp_path, pub, svc):
    p, mock, _ = run_auth(tmp_path, pub=pub, svc=svc, expect_results=False)
    assert p.returncode == 2, p.stdout + p.stderr
    assert mock.requests == []                                       # no request at all
    assert "Nothing was sent" in p.stderr and "KEY REFUSED" in p.stderr
    blob = p.stdout + p.stderr
    for k in (pub, svc):
        clean = "".join(c for c in k if c.isprintable() and not c.isspace())
        if len(clean) > 16:
            assert clean[12:] not in blob
    assert not (tmp_path / "r.json").exists()


# ------------------------------------------------------------------ storage probes that never ran are NOT TESTED
def test_st1_requests_rejected_before_supabase_give_blocked_and_not_tested_never_pass(tmp_path):
    """Replays the 2026-12-22 failure: every publishable-key request gets a bare 400 from in front of Supabase."""
    p, mock, r = run_auth(tmp_path, cdn_reject_pub=True)
    assert p.returncode == 1 and "OVERALL: FAIL" in p.stdout
    by = {x["test"]: x for x in r}
    assert by["auth service health"]["result"] == "BLOCKED"
    for k in ("patient-a", "patient-b", "clinician-c"):
        assert by[f"login with correct credentials: {k}"]["result"] == "BLOCKED"        # not FAIL: never reached Auth
    assert res(r, "wrong password") == "BLOCKED" and res(r, "unconfirmed") == "BLOCKED"
    # the four genuine secret-key storage checks are unaffected
    for name in ("storage: upload", "download returns identical bytes", "object metadata", "storage: cleanup"):
        assert res(r, name) == "PASS", name
    # every reader probe that did not really happen is NOT TESTED, never PASS
    for reader in ("the anon key", "the public URL", "signed-in patient-a", "signed-in patient-b"):
        assert res(r, f"private bucket refuses {reader}") == "NOT TESTED", reader
    assert res(r, "patient upload") == "NOT TESTED"
    assert not any("private bucket" in x["test"] and x["result"] == "PASS" for x in r)
    assert mock.objs == {}


def test_st2_patients_not_signed_in_gives_not_tested_for_patient_probes(tmp_path):
    acc = tmp_path / "acc_wrong.json"
    d = json.loads(accounts_file(tmp_path).read_text())
    for k in ("patient-a", "patient-b"):
        d[k]["pw"] = "definitely-wrong-pw"
    acc.write_text(json.dumps(d))
    p, mock, r = run_auth(tmp_path, accounts=acc)
    assert res(r, "private bucket refuses the anon key") == "PASS"             # anon reads really happened
    assert res(r, "private bucket refuses the public URL") == "PASS"
    assert res(r, "private bucket refuses signed-in patient-a") == "NOT TESTED"
    assert res(r, "private bucket refuses signed-in patient-b") == "NOT TESTED"
    assert res(r, "patient upload") == "NOT TESTED"
    for name in ("storage: upload", "download returns identical bytes", "object metadata", "storage: cleanup"):
        assert res(r, name) == "PASS", name


def test_st3_supabase_json_answers_count_even_without_the_gateway_header(tmp_path):
    p, mock, r = run_auth(tmp_path, no_gateway_header=True)
    assert p.returncode == 0, p.stdout + p.stderr
    for reader in ("the anon key", "the public URL", "signed-in patient-a", "signed-in patient-b"):
        assert res(r, f"private bucket refuses {reader}") == "PASS"


# ------------------------------------------------------------------ error reporting
def test_er1_rejection_before_supabase_is_described_without_response_content(tmp_path):
    p, mock, r = run_auth(tmp_path, cdn_reject_pub=True)
    health = next(x for x in r if x["test"] == "auth service health")
    assert "rejected before the Supabase gateway" in health["detail"] and "text/html" in health["detail"]
    blob = p.stdout + p.stderr + json.dumps(r)
    assert "LEAKME-token-123" not in blob and "<html>" not in blob


def test_er2_only_plain_error_codes_are_reported():
    A.LAST["headers"] = {"sb-gateway-version": "1"}
    assert A.describe(400, b'{"error_code":"invalid_credentials"}') == "HTTP 400 invalid_credentials"
    assert A.describe(400, b'{"error_code":"has spaces and key=sb_secret_abc"}') == "HTTP 400"
    assert A.describe(400, b'{"message":"free text with a token eyJabc.def.ghi"}') == "HTTP 400"
    assert A.describe(None, b"") == "no answer (network error)"


# ------------------------------------------------------------------ v2 corrections: only documented denials count
READERS = ("the anon key", "the public URL", "signed-in patient-a", "signed-in patient-b")


@pytest.mark.parametrize("fmt", [{}, {"new_format": True}])
def test_d1_documented_denials_pass_in_legacy_and_current_formats(tmp_path, fmt):
    p, mock, r = run_auth(tmp_path, **fmt)
    assert p.returncode == 0, p.stdout + p.stderr
    for reader in READERS:
        assert res(r, f"private bucket refuses {reader}") == "PASS", reader
    assert res(r, "patient upload") == "PASS"


@pytest.mark.parametrize("opt,expected", [("reads_500", "BLOCKED"), ("reads_429", "BLOCKED"), ("reads_drop", "BLOCKED"),
                                          ("reads_odd_400", "FAIL")])
def test_d2_storage_reads_server_error_rate_limit_network_and_unexpected_400(tmp_path, opt, expected):
    p, mock, r = run_auth(tmp_path, **{opt: True})
    assert p.returncode == 1
    for reader in READERS:
        assert res(r, f"private bucket refuses {reader}") == expected, (opt, reader)
    assert not any("private bucket" in x["test"] and x["result"] == "PASS" for x in r)
    for name in ("storage: upload", "download returns identical bytes", "object metadata", "storage: cleanup"):
        assert res(r, name) == "PASS", name                                   # secret-key checks unaffected
    assert mock.objs == {}


@pytest.mark.parametrize("opt,expected", [("upload_invalid_jwt", "FAIL"), ("upload_500", "BLOCKED"), ("upload_odd_400", "FAIL"),
                                          ("new_format", "PASS")])
def test_d3_patient_upload_counts_only_a_documented_policy_denial(tmp_path, opt, expected):
    p, mock, r = run_auth(tmp_path, **{opt: True})
    assert res(r, "patient upload") == expected, opt
    assert mock.objs == {}


def test_d4_refresh_and_sign_out_follow_the_same_rule(tmp_path):
    p, mock, r = run_auth(tmp_path, refresh_500=True)
    assert res(r, "refresh issues a new") == "BLOCKED"                     # server failure, not an app verdict
    assert res(r, "refused after") == "BLOCKED"
    assert res(r, "refresh token of the signed-out session") == "BLOCKED"
    p, mock, r = run_auth(tmp_path, refresh_odd_400=True)
    assert res(r, "refused after") == "FAIL"                               # 400 without a refusal code is not a refusal
    assert res(r, "refresh token of the signed-out session") == "FAIL"
    p, mock, r = run_auth(tmp_path, logout_cdn=True)
    assert res(r, "sign-out (this session)") == "BLOCKED"                  # never reached Supabase
    assert res(r, "global sign-out succeeds") == "BLOCKED"


def test_d5_login_server_failure_is_blocked_not_fail(tmp_path):
    p, mock, r = run_auth(tmp_path, login_503=True)
    for k in ("patient-a", "patient-b", "clinician-c"):
        assert res(r, f"login with correct credentials: {k}") == "BLOCKED"
    assert res(r, "wrong password") == "BLOCKED" and res(r, "unconfirmed") == "BLOCKED"


@pytest.mark.parametrize("status,body,expected", [
    (None, b"", "BLOCKED"), (500, b'{"code":"InternalError"}', "BLOCKED"), (503, b'{"code":"SlowDown"}', "BLOCKED"),
    (429, b'{"code":"too many requests"}', "BLOCKED"), (504, b'{"code":"DatabaseTimeout"}', "BLOCKED"),
    (400, b'{"statusCode":"404","error":"not_found"}', "PASS"), (404, b'{"code":"NoSuchKey"}', "PASS"),
    (404, b'{"code":"NoSuchBucket"}', "PASS"), (403, b'{"code":"AccessDenied"}', "PASS"),
    (400, b'{"code":"InvalidRequest"}', "FAIL"), (401, b'{"code":"InvalidJWT"}', "FAIL"), (400, b'{}', "FAIL"),
    (418, b'{"code":"NoSuchKey"}', "FAIL"),
])
def test_d6_read_denial_classification_units(status, body, expected):
    A.LAST["headers"] = {"sb-gateway-version": "1"}
    got = "BLOCKED" if A.infra_problem(status, body) else ("PASS" if A.storage_denied("read", status, body) else "FAIL")
    assert got == expected


@pytest.mark.parametrize("status,body,expected", [
    (400, b'{"statusCode":"403","error":"Unauthorized","message":"new row violates row-level security policy"}', True),
    (403, b'{"code":"AccessDenied"}', True), (401, b'{"code":"InvalidJWT"}', False),
    (400, b'{"code":"InvalidKey"}', False), (404, b'{"code":"NoSuchKey"}', False),
])
def test_d7_upload_denial_units(status, body, expected):
    assert A.storage_denied("upload", status, body) is expected


def test_d8_redaction_still_holds_in_every_failure_mode(tmp_path):
    for opt in ("reads_500", "upload_500", "refresh_500", "logout_cdn", "cdn_reject_pub"):
        p, mock, r = run_auth(tmp_path, **{opt: True})
        blob = p.stdout + p.stderr + json.dumps(r)
        for secret in (PUB_KEY, SVC_KEY, PUB_KEY[15:], SVC_KEY[10:], "pwA-fictional-1", "boom", "db down", "upstream down", "<html>"):
            assert secret not in blob, (opt, secret)
        assert not any(w.startswith(("at-", "rt-")) for w in blob.replace('"', " ").split()), opt


# ------------------------------------------------------------------ expectations from the read-only query (2026-12-22)
FIX = HERE / "tests" / "fixtures" / "test_project_backup_expectations_2026-12-22.json"


def _make(out, *extra):
    return subprocess.run([sys.executable, "-I", str(HERE / "make_expectations.py"), str(FIX), str(out), *extra],
                          capture_output=True, text=True)


def test_e1_generated_expectations_match_the_hand_checked_test_project_files(tmp_path):
    assert _make(tmp_path).returncode == 0
    g = json.loads((tmp_path / "expected_counts.json").read_text())
    assert {k: v for k, v in g.items() if v > 0} == EXPECTED
    go = json.loads((tmp_path / "expected_objects.json").read_text())
    for k in ("public_tables", "policy_count", "required_extensions", "excluded_tables"):
        assert go[k] == OBJ[k], k


def test_e2_requiring_a_function_the_database_lacks_is_refused(tmp_path):
    p = _make(tmp_path, "--require-function", "match_knowledge_chunks")
    assert p.returncode != 0 and "match_knowledge_chunks" in (p.stdout + p.stderr)


def _run_with_generated(d, gen):
    return subprocess.run([sys.executable, "-I", str(HERE / "analyze_dump.py"), str(d), "--expected", str(gen / "expected_counts.json"),
                           "--objects", str(gen / "expected_objects.json")], capture_output=True, text=True)


def test_e3_dump_with_empty_tables_passes_and_a_missing_empty_table_fails(tmp_path):
    gen = tmp_path / "gen"
    assert _make(gen).returncode == 0
    counts = json.loads((gen / "expected_counts.json").read_text())
    extra = {"public_tables": sorted(set(OBJ["public_tables"]) | {"notifications", "caregiver_links", "emergency_contacts"})}
    ok = build_dump(tmp_path / "ok", counts=counts)
    # schema fixture must define the 19 tables too
    s = (ok / "schema.sql").read_text() + "".join(f'CREATE TABLE IF NOT EXISTS "public"."{t}" ("id" uuid);\n' for t in extra["public_tables"])
    (ok / "schema.sql").write_text(s)
    p = _run_with_generated(ok, gen)
    assert p.returncode == 0, p.stdout
    bad = build_dump(tmp_path / "bad", counts=counts, drop_tables=["public.notifications"])
    (bad / "schema.sql").write_text(s)
    p = _run_with_generated(bad, gen)
    assert p.returncode == 1 and "public.notifications" in p.stdout
