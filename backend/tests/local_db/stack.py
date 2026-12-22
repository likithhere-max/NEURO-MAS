"""
A throw-away local copy of the database side of Supabase, for integration tests:

    PostgreSQL (schema + every migration + row-level security)  <-  PostgREST (the same API layer Supabase uses)
    <-  a small gateway on one port: /rest/v1 forwards to PostgREST, /auth/v1 is a STAND-IN for Supabase Auth

Real: the SQL, the access rules, the queries the app sends, signed ES256 access tokens and their verification.
NOT real: Supabase Auth (accounts live in memory, no e-mail), Supabase's own configuration, and whatever differs in
your live project's schema. A pass here is not a pass on the live project.

Needs PostgreSQL server binaries and a PostgREST binary (POSTGREST_BIN). Run `python -m tests.local_db.stack` to keep a
stack running by hand.
"""
from __future__ import annotations

import glob
import json
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "scripts"
MIGRATIONS = [
    "migration_symptom_assessments_chat_messages", "migration_phase2_privacy", "migration_phase2_persistence",
    "migration_phase2_notifications", "migration_phase7_history", "migration_phase8_caregivers",
    "migration_phase9_access_hardening", "migration_phase10_performance",
    "migration_phase12_server_controlled_results",
]
KID = "local-test-key"

# What Supabase provides around the project's own SQL: the auth schema, the three API roles and default grants.
PRELUDE = """
create role anon nologin;
create role authenticated nologin;
create role service_role nologin bypassrls;
create role authenticator login noinherit;
grant anon, authenticated, service_role to authenticator;
create schema auth;
create table auth.users(id uuid primary key);
create function auth.jwt() returns jsonb language sql stable as
$$ select coalesce(nullif(current_setting('request.jwt.claims', true), ''), '{}')::jsonb $$;
create function auth.uid() returns uuid language sql stable as
$$ select nullif(auth.jwt()->>'sub', '')::uuid $$;
grant usage on schema auth, public to anon, authenticated, service_role;
grant execute on all functions in schema auth to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
"""


def postgres_bin() -> str | None:
    found = sorted(glob.glob("/usr/lib/postgresql/*/bin/pg_ctl"))
    if found:
        return os.path.dirname(found[-1])
    tool = shutil.which("pg_ctl")
    return os.path.dirname(tool) if tool else None


def postgrest_bin() -> str | None:
    path = os.environ.get("POSTGREST_BIN") or shutil.which("postgrest")
    return path if path and os.path.isfile(path) else None


def missing_requirement() -> str | None:
    if not postgres_bin():
        return "PostgreSQL server binaries not found"
    if not postgrest_bin():
        return "PostgREST binary not found (set POSTGREST_BIN)"
    return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LocalStack:
    def __init__(self, migrations: list[str] | None = None):
        self.migrations = MIGRATIONS if migrations is None else migrations
        self.work = tempfile.mkdtemp(prefix="neuromas-db-")
        self.port, self.rest_port = free_port(), free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.users: dict[str, dict] = {}           # email -> {id, password}
        self.db_delay_s = 0.0                      # simulated network time per database request (benchmarks only)
        self.recoveries: list[str] = []            # e-mail addresses a reset link was "sent" to
        self.key = ec.generate_private_key(ec.SECP256R1())
        public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(self.key.public_key()))
        self.jwks = {"keys": [{**public, "kid": KID, "alg": "ES256", "use": "sig"}]}
        self.anon_key = self.sign({"role": "anon"}, ttl=86400)
        self.secret_key = self.sign({"role": "service_role"}, ttl=86400)
        self._proc = None
        self._server = None

    # -- tokens ------------------------------------------------------------------------------------------------------
    def sign(self, claims: dict, ttl: int = 3600) -> str:
        now = int(time.time())
        return jwt.encode({"iat": now, "exp": now + ttl, **claims}, self.key, algorithm="ES256", headers={"kid": KID})

    def token(self, user_id: str, email: str, *, ttl: int = 3600, method: str = "password", issuer: str | None = None) -> str:
        return self.sign({"sub": user_id, "email": email, "role": "authenticated", "aud": "authenticated",
                          "iss": issuer or f"{self.url}/auth/v1",
                          "amr": [{"method": method, "timestamp": int(time.time())}]}, ttl=ttl)

    # -- database ----------------------------------------------------------------------------------------------------
    def _run(self, *argv: str, **kw):
        if os.geteuid() == 0:                       # PostgreSQL refuses to run as root
            argv = ("runuser", "-u", "postgres", "--", *argv)
        try:
            return subprocess.run(argv, check=True, capture_output=True, text=True, **kw)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"{argv[-1][:200]!r} failed: {(exc.stderr or '').strip()[-600:]}") from exc

    def sql(self, statement: str) -> str:
        """Run SQL as the database owner (bypasses row-level security): for seeding and for reading the truth."""
        return self._run("psql", "-h", self.work, "-d", "postgres", "-qtAX", "-v", "ON_ERROR_STOP=1", "-c", statement).stdout.strip()

    def apply(self, name: str) -> None:
        source = pathlib.Path(name) if os.path.isabs(name) else SCRIPTS / f"{name}.sql"
        name = source.stem
        target = os.path.join(self.work, f"{name}.sql")
        shutil.copy(source, target)
        os.chmod(target, 0o644)
        self._run("psql", "-h", self.work, "-d", "postgres", "-qX", "-v", "ON_ERROR_STOP=1", "-f", target)

    def start(self) -> "LocalStack":
        bins = postgres_bin()
        os.chmod(self.work, 0o755)
        if os.geteuid() == 0:
            shutil.chown(self.work, "postgres")
        db = os.path.join(self.work, "db")
        self._run(f"{bins}/initdb", "-D", db, "-A", "trust")
        self._run(f"{bins}/pg_ctl", "-D", db, "-o", f"-k {self.work} -c listen_addresses=''", "-l",
                  os.path.join(self.work, "log"), "-w", "start")
        self.sql(PRELUDE)
        rehearsal = os.environ.get("NEUROMAS_LIVE_BASELINE_SQL")
        if rehearsal:
            # Rehearsal on a copy of the LIVE project's schema (docs/PHASE12_APPLY_PLAN.md): the baseline is the live DDL and the
            # alignment migration comes first; the symptom/chat migration is already part of the live project.
            plan = [rehearsal, "migration_live_baseline_alignment",
                    *[m for m in self.migrations if m != "migration_symptom_assessments_chat_messages"]]
        else:
            plan = ["schema_reconstructed", *self.migrations]
        for name in plan:
            self.apply(name)

        config = os.path.join(self.work, "postgrest.conf")
        secret = os.path.join(self.work, "jwks.json")
        with open(secret, "w") as fh:
            json.dump(self.jwks, fh)
        with open(config, "w") as fh:
            fh.write(f'db-uri = "postgres://authenticator@/postgres?host={self.work}"\n'
                     f'db-schemas = "public"\ndb-anon-role = "anon"\nserver-host = "127.0.0.1"\n'
                     f'server-port = {self.rest_port}\njwt-secret = "@{secret}"\n')
        self._log = open(os.path.join(self.work, "postgrest.log"), "w")
        self._proc = subprocess.Popen([postgrest_bin(), config], stdout=self._log, stderr=subprocess.STDOUT)
        self._start_gateway()
        for _ in range(100):
            try:
                if httpx.get(f"{self.url}/rest/v1/", headers={"Authorization": f"Bearer {self.secret_key}"}, timeout=2).status_code == 200:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise RuntimeError("PostgREST did not start: " + pathlib.Path(self.work, "postgrest.log").read_text()[-2000:])

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        if self._proc:
            self._proc.terminate()
            self._proc.wait(timeout=10)
            self._log.close()
        try:
            self._run(f"{postgres_bin()}/pg_ctl", "-D", os.path.join(self.work, "db"), "-m", "immediate", "stop")
        except subprocess.CalledProcessError:
            pass
        shutil.rmtree(self.work, ignore_errors=True)

    # -- accounts ----------------------------------------------------------------------------------------------------
    def create_user(self, email: str, password: str = "local-test-password", *, role: str | None = None, name: str = "") -> str:
        user_id = str(uuid.uuid4())
        self.users[email.lower()] = {"id": user_id, "password": password}
        self.sql(f"insert into auth.users values ('{user_id}')")
        if role:
            self.sql(f"insert into public.profiles (id, full_name, role) values ('{user_id}', "
                     f"'{(name or email).replace(chr(39), '')}', '{role}')")
        return user_id

    def _user_json(self, user_id: str, email: str) -> dict:
        now = "2026-01-01T00:00:00Z"
        return {"id": user_id, "aud": "authenticated", "role": "authenticated", "email": email, "created_at": now,
                "updated_at": now, "app_metadata": {}, "user_metadata": {}}

    def auth(self, method: str, path: str, query: dict, body: dict, bearer: str) -> tuple[int, dict]:
        claims = {}
        if bearer:
            try:
                claims = jwt.decode(bearer, self.key.public_key(), algorithms=["ES256"], options={"verify_aud": False})
            except jwt.PyJWTError:
                return 401, {"error_code": "bad_jwt"}
        email = str(body.get("email", "")).lower()
        if path == "/.well-known/jwks.json":
            return 200, self.jwks
        if path == "/token" and method == "POST":
            user = self.users.get(email)
            if not user or user["password"] != body.get("password"):
                return 400, {"error_code": "invalid_credentials", "msg": "Invalid login credentials"}
            return 200, {"access_token": self.token(user["id"], email), "token_type": "bearer", "expires_in": 3600,
                         "expires_at": int(time.time()) + 3600, "refresh_token": uuid.uuid4().hex,
                         "user": self._user_json(user["id"], email)}
        if path == "/admin/users" and method == "POST":
            if claims.get("role") != "service_role":
                return 403, {"error_code": "not_admin"}
            if email in self.users:
                return 422, {"error_code": "email_exists"}
            user_id = self.create_user(email, body.get("password", ""))
            return 200, self._user_json(user_id, email)
        if path.startswith("/admin/users/") and method == "GET":
            if claims.get("role") != "service_role":
                return 403, {"error_code": "not_admin"}
            wanted = path.rsplit("/", 1)[1]
            found = next(((e, u) for e, u in self.users.items() if u["id"] == wanted), None)
            return (200, self._user_json(wanted, found[0])) if found else (404, {"error_code": "user_not_found"})
        if path.startswith("/admin/users/") and method == "DELETE":
            if claims.get("role") != "service_role":
                return 403, {"error_code": "not_admin"}
            gone = path.rsplit("/", 1)[1]
            self.users = {e: u for e, u in self.users.items() if u["id"] != gone}
            self.sql(f"delete from auth.users where id = '{uuid.UUID(gone)}'")
            return 200, {}
        if path == "/signup" and method == "POST":
            if email in self.users:
                return 422, {"error_code": "user_already_exists"}
            user_id = self.create_user(email, body.get("password", ""))
            return 200, self._user_json(user_id, email)           # no session: the address must be confirmed
        if path == "/recover" and method == "POST":
            self.recoveries.append(email)
            return 200, {}
        if path == "/user" and method == "PUT":
            for user in self.users.values():
                if user["id"] == claims.get("sub"):
                    if body.get("password") == user["password"]:
                        return 422, {"error_code": "same_password"}
                    user["password"] = body["password"]
                    return 200, {}
            return 404, {"error_code": "user_not_found"}
        if path == "/logout":
            return 204, {}
        return 404, {"error_code": "not_implemented_in_stand_in", "msg": f"{method} {path}"}

    # -- gateway -----------------------------------------------------------------------------------------------------
    def _start_gateway(self) -> None:
        stack = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _handle(self):
                url = urlsplit(self.path)
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if url.path.startswith("/auth/v1"):
                    bearer = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
                    status, payload = stack.auth(self.command, url.path[len("/auth/v1"):], parse_qs(url.query),
                                                 json.loads(raw or b"{}"), bearer)
                    return self._send(status, json.dumps(payload).encode() if status != 204 else b"",
                                      {"Content-Type": "application/json"})
                if not url.path.startswith("/rest/v1"):
                    return self._send(404, b"", {})
                if stack.db_delay_s:
                    time.sleep(stack.db_delay_s)
                target = f"http://127.0.0.1:{stack.rest_port}{url.path[len('/rest/v1'):] or '/'}"
                if url.query:
                    target += "?" + url.query
                skip = {"host", "content-length", "connection", "accept-encoding", "apikey"}
                headers = {k: v for k, v in self.headers.items() if k.lower() not in skip}
                if not self.headers.get("Authorization") and self.headers.get("apikey"):
                    headers["Authorization"] = f"Bearer {self.headers['apikey']}"
                r = stack._upstream.request(self.command, target, headers=headers, content=raw or None)
                keep = {"content-type", "content-range", "content-location", "preference-applied"}
                self._send(r.status_code, r.content, {k: v for k, v in r.headers.items() if k.lower() in keep})

            def _send(self, status, body, headers):
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = do_HEAD = _handle

        self._upstream = httpx.Client(timeout=30, trust_env=False)
        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()


def app_environment(stack: LocalStack) -> dict[str, str]:
    return {"SUPABASE_URL": stack.url, "SUPABASE_PUBLISHABLE_KEY": stack.anon_key, "SUPABASE_SECRET_KEY": stack.secret_key}


if __name__ == "__main__":  # pragma: no cover
    s = LocalStack().start()
    print(json.dumps(app_environment(s)))
    try:
        while True:
            time.sleep(3600)
    finally:
        s.stop()
