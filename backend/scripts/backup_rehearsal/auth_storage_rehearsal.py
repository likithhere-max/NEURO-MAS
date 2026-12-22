"""Auth and Storage rehearsal against the TEST project only (neuro-mas-deployment-rehearsal).

Usage:  python -I auth_storage_rehearsal.py --accounts <fictional_accounts.local.json> [--out results.json] [--reuse-wait 15]

Hidden prompts: the project's PUBLISHABLE key, and optionally its service-role/secret key (needed only for the
Storage upload/download/cleanup tests; leave blank to mark them NOT TESTED).

Safety:
  * Requests go ONLY to https://rtzpezgkjzsrsouihkhf.supabase.co. (Self-tests may set NMAS_TEST_BASE_URL to a
    127.0.0.1 address; any other override is refused.)
  * Passwords, keys and tokens are kept in memory only. Everything printed or written passes through scrub().
  * Both keys are validated BEFORE any request: the publishable key must be an `sb_publishable_` key or a legacy anon
    JWT for this project; the secret key must be an `sb_secret_` key or a legacy service_role JWT for this project;
    neither may contain spaces, control or other non-printable characters. A refusal never shows the key.
  * A probe only counts when the request really reached Supabase (gateway header or a Supabase-style JSON answer).
    A probe that could not be made, or was rejected before Supabase, is NOT TESTED or BLOCKED, never PASS.
  * Error details carry only the HTTP status, a short machine error code and where the answer came from; no response
    text, token, key or password.
  * Statuses: PASS / FAIL / NOT TESTED / BLOCKED / INFO. INFO records an observed behaviour that is not asserted.
  * Exit code 0 only if there is no FAIL, no BLOCKED and no failed cleanup. Exit code 2: a key was refused (nothing sent).
"""
import argparse, base64, getpass, hashlib, json, os, re, secrets, sys, time, urllib.error, urllib.request

REF = "rtzpezgkjzsrsouihkhf"
BASE = f"https://{REF}.supabase.co"
_ov = os.environ.get("NMAS_TEST_BASE_URL")
if _ov:
    if not _ov.startswith("http://127.0.0.1:"):
        sys.exit("Refusing NMAS_TEST_BASE_URL: only http://127.0.0.1:<port> is allowed (self-tests).")
    BASE = _ov.rstrip("/")
BUCKET = "rehearsal-reports"
SECRETS = set()
R = []
LEFTOVERS = []


def scrub(t):
    t = str(t)
    for s in sorted(SECRETS, key=len, reverse=True):
        if s and len(s) >= 6:
            t = t.replace(s, "***")
    return t


def rec(name, status, detail=""):
    R.append({"test": name, "result": status, "detail": scrub(detail)})
    print(f"[{status:10}] {name}" + (f" - {scrub(detail)}" if detail else ""), flush=True)


def jwt_claims(k):
    try:
        p = k.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    except Exception:
        return {}


PUB_RE = re.compile(r"sb_publishable_[A-Za-z0-9_-]{20,}")
SEC_RE = re.compile(r"sb_secret_[A-Za-z0-9_-]{20,}")
JWT_RE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def key_problem(k, field):
    """Return None if `k` is acceptable for `field` ('publishable' or 'secret'), else a message that never contains
    any part of the key. Checks shape only: the server still decides whether the key is genuine."""
    if not k:
        return f"the {field} key is empty"
    bad = [c for c in k if (not c.isprintable()) or c.isspace()]
    if bad:
        codes = sorted({f"U+{ord(c):04X}" for c in bad})
        return (f"the {field} key contains {len(bad)} space, control or non-printable character(s) ({', '.join(codes)}); "
                "on Windows a Ctrl+V paste into a hidden prompt can arrive as U+0016: paste with right-click or "
                "Ctrl+Shift+V, or use Windows Terminal")
    if not k.isascii():
        return f"the {field} key contains non-ASCII characters (for example an ellipsis copied from a shortened display)"
    if field == "publishable":
        if k.startswith("sb_secret_"):
            return "a SECRET key was entered in the PUBLISHABLE field"
        if PUB_RE.fullmatch(k):
            return None
        if JWT_RE.fullmatch(k):
            c = jwt_claims(k)
            if c.get("role") == "service_role":
                return "a SERVICE ROLE key was entered in the PUBLISHABLE field"
            if c.get("role") != "anon":
                return "the publishable field holds a JWT that is not an anon key"
            if c.get("ref") != REF:
                return "the anon key belongs to a different project (or has no project reference)"
            return None
        return "the publishable key is not an sb_publishable_ key or a legacy anon JWT (wrong or incomplete paste?)"
    if k.startswith("sb_publishable_"):
        return "a PUBLISHABLE key was entered in the SECRET field"
    if SEC_RE.fullmatch(k):
        return None
    if JWT_RE.fullmatch(k):
        c = jwt_claims(k)
        if c.get("role") != "service_role":
            return "the secret field holds a JWT that is not a service_role key"
        if c.get("ref") != REF:
            return "the service_role key belongs to a different project (or has no project reference)"
        return None
    return "the secret key is not an sb_secret_ key or a legacy service_role JWT (wrong or incomplete paste?)"


LAST = {"headers": {}}
_CODE_RE = re.compile(r"[A-Za-z0-9_.-]{1,60}")


def reached(s, b):
    """True if the answer came from Supabase itself (gateway header, or a Supabase-style JSON reply), False if the
    request never got an answer or was rejected before Supabase (for example a bare 400 from a proxy or CDN)."""
    if s is None:
        return False
    hdr = {k.lower() for k in LAST["headers"]}
    if "sb-gateway-version" in hdr:
        return True
    if 200 <= s < 300:
        return True
    d = j(b)
    return isinstance(d, dict) and any(k in d for k in ("error_code", "code", "error", "msg", "message", "statusCode"))


def describe(s, b):
    """Short, safe description of an answer: status, a machine error code if it is a plain token, and its origin.
    Never includes free-text messages, tokens, keys, passwords or any other response content."""
    if s is None:
        return "no answer (network error)"
    out = f"HTTP {s}"
    code = ecode(b)
    if code:
        out += f" {code}"
    if not reached(s, b):
        ct = next((v for k, v in LAST["headers"].items() if k.lower() == "content-type"), "none")
        out += f" (rejected before the Supabase gateway: no Supabase answer; content-type {ct.split(';')[0]}, {len(b)} bytes)"
    return out


# Documented Supabase answers (supabase.com/docs/guides/storage/debugging/error-codes and the Auth error codes).
# Only these count as a genuine denial. The body is matched, never printed. Supabase may wrap a 403/404 code in an
# HTTP 400 envelope (seen on the test project), so the status must be 400-404 AND the body must carry a listed code.
INFRA_CODES = {"slowdown", "databasetimeout", "internalerror", "databaseerror", "locktimeout", "resourcelocked",
               "tenantnotfound", "too many requests", "internal_server_error", "database_timeout"}
READ_DENIAL_CODES = {"nosuchkey", "nosuchbucket", "not_found", "accessdenied", "unauthorized"}
UPLOAD_DENIAL_CODES = {"accessdenied", "unauthorized"}
REFRESH_REFUSAL_CODES = {"refresh_token_already_used", "refresh_token_not_found", "session_not_found", "session_expired"}


def body_codes(b):
    """Lower-cased values of the error-code fields of a JSON answer, for matching only (never printed)."""
    d = j(b)
    if not isinstance(d, dict):
        return set()
    return {str(d[k]).strip().lower() for k in ("code", "error", "error_code", "statusCode", "httpStatusCode")
            if k in d and isinstance(d[k], (str, int))}


def infra_problem(s, b):
    """A reason string when the answer is not the application's verdict: no answer, rejected before Supabase,
    rate-limited, or a server-side failure. None when Supabase answered normally."""
    if s is None:
        return "no answer (network error)"
    if not reached(s, b):
        return "rejected before the Supabase gateway"
    if s == 429 or s >= 500 or (body_codes(b) & INFRA_CODES):
        return f"rate limit or server-side failure (HTTP {s})"
    return None


def verdict(s, b, ok):
    """BLOCKED when the infrastructure, not the application, answered; otherwise PASS/FAIL on `ok`."""
    return "BLOCKED" if infra_problem(s, b) else ("PASS" if ok else "FAIL")


def refresh_refused(s, b):
    return s in (400, 401, 403) and ecode(b) in REFRESH_REFUSAL_CODES


def storage_denied(kind, s, b):
    """True only for a documented authorization denial: kind 'read' (object hidden or forbidden) or 'upload'
    (policy refused the write). An expired or malformed token (InvalidJWT) is NOT counted as a policy denial."""
    if s not in (400, 401, 403, 404):
        return False
    codes = body_codes(b)
    if kind == "read":
        return bool(codes & READ_DENIAL_CODES)
    msg = j(b).get("message", "") if isinstance(j(b), dict) else ""
    return bool(codes & UPLOAD_DENIAL_CODES) or "row-level security" in str(msg).lower()


def call(method, path, body=None, key=None, bearer=None, raw=False, ctype="application/json"):
    """Returns (status, bytes). status None means the network call itself failed. Response headers: LAST['headers']."""
    h = {"apikey": key}
    tok = bearer or (key if not key.startswith("sb_") else None)  # new-style keys are not JWTs: apikey header only
    if tok:
        h["Authorization"] = "Bearer " + tok
    data = None
    if body is not None:
        data = body if raw else json.dumps(body).encode()
        h["Content-Type"] = ctype
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    LAST["headers"] = {}
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            LAST["headers"] = dict(r.headers.items())
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        LAST["headers"] = dict(e.headers.items()) if e.headers else {}
        return e.code, e.read()
    except Exception as e:
        return None, f"{type(e).__name__}".encode()   # exception text can echo the request; keep the class name only


def j(b):
    try:
        return json.loads(b)
    except Exception:
        return {}


def ecode(b):
    """Machine error code only (error_code / code / error), and only if it is a short plain token. Free-text
    'message'/'msg' fields are never reported: they can echo request content."""
    d = j(b)
    if not isinstance(d, dict):
        return ""
    for k in ("error_code", "code", "error"):
        v = d.get(k)
        if isinstance(v, (str, int)) and _CODE_RE.fullmatch(str(v)):
            return str(v)
    return ""


def blocked(s):
    return s is None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--accounts", required=True)
    ap.add_argument("--out", default="results.json")
    ap.add_argument("--reuse-wait", type=int, default=15, help="seconds to wait before testing an old refresh token (must exceed the project's refresh-token reuse interval, default 10)")
    a = ap.parse_args()
    acc = json.load(open(a.accounts, encoding="utf-8-sig"))
    for v in acc.values():
        SECRETS.add(v.get("pw", ""))
    if _ov and os.environ.get("NMAS_SELFTEST_KEYS"):  # synthetic self-tests against a loopback mock only
        pub, svc = (os.environ["NMAS_SELFTEST_KEYS"].split("|") + [""])[:2]
    else:
        pub = getpass.getpass("PUBLISHABLE key of the TEST project (input hidden): ").strip()
        svc = getpass.getpass("SERVICE-ROLE / secret key of the TEST project (hidden; blank = skip Storage tests): ").strip()
    SECRETS.update([pub, svc])
    problems = [key_problem(pub, "publishable")] + ([key_problem(svc, "secret")] if svc else [])
    problems = [p for p in problems if p]
    if problems:
        for p in problems:
            print(f"KEY REFUSED: {p}.", file=sys.stderr)
        print("Nothing was sent. The keys were not printed or saved.", file=sys.stderr)
        return 2

    def api(method, path, body=None, **kw):
        return call(method, path, body, key=kw.pop("key", pub), **kw)

    def login(label, pw=None):
        if pw:
            SECRETS.add(pw)
        s, b = api("POST", "/auth/v1/token?grant_type=password", {"email": acc[label]["email"], "password": pw or acc[label]["pw"]})
        d = j(b)
        if d.get("access_token"):
            SECRETS.update([d["access_token"], d.get("refresh_token", "")])
        return s, b, d

    s, b = api("GET", "/auth/v1/health")
    if blocked(s):
        rec("network: test project reachable", "BLOCKED", "no answer: " + b.decode())
        json.dump(R, open(a.out, "w", encoding="utf-8"), indent=2)
        return 1
    if infra_problem(s, b):
        rec("auth service health", "BLOCKED", describe(s, b) + f"; {infra_problem(s, b)}; Auth results below that hit the same problem are BLOCKED, not FAIL")
    else:
        rec("auth service health", "PASS" if s == 200 else "FAIL", describe(s, b))

    # ---- credentials -------------------------------------------------------------------------------
    sess = {}
    for k in ("patient-a", "patient-b", "clinician-c"):
        s, b, d = login(k)
        ok = s == 200 and bool(d.get("access_token")) and bool(d.get("refresh_token"))
        rec(f"login with correct credentials: {k}", verdict(s, b, ok), describe(s, b))
        if ok:
            sess[k] = d
    s, b, _ = login("patient-a", acc["patient-a"]["pw"] + "-wrong")
    rec("login with wrong password is refused (400 invalid_credentials)", verdict(s, b, s == 400 and ecode(b) == "invalid_credentials"), describe(s, b))
    s, b = api("POST", "/auth/v1/token?grant_type=password", {"email": "no-such-user-rehearsal@example.com", "password": "Wrong-pass-123"})
    rec("login with unknown email is refused the same way", verdict(s, b, s == 400 and ecode(b) == "invalid_credentials"), describe(s, b))
    s, b, d = login("unconfirmed-d")
    rec("account with unconfirmed email cannot sign in (400 email_not_confirmed)", verdict(s, b, s == 400 and ecode(b) == "email_not_confirmed"), describe(s, b))
    rec("the project's 'Confirm email' switch for NEW sign-ups", "NOT TESTED", "needs a real sign-up (creates a user and sends mail); check Dashboard > Authentication > Providers > Email")

    # ---- session, refresh rotation, reuse ---------------------------------------------------------------
    a1 = sess.get("patient-a")
    if a1:
        s, b = api("GET", "/auth/v1/user", bearer=a1["access_token"])
        rec("access token identifies the right account", verdict(s, b, s == 200 and j(b).get("email") == acc["patient-a"]["email"]), describe(s, b))
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a1["refresh_token"]})
        d2 = j(b)
        if d2.get("refresh_token"):
            SECRETS.update([d2["refresh_token"], d2.get("access_token", "")])
        rotated = s == 200 and d2.get("refresh_token") and d2["refresh_token"] != a1["refresh_token"]
        rec("refresh issues a new access and a new refresh token", verdict(s, b, bool(rotated)), describe(s, b))
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a1["refresh_token"]})
        rec("old refresh token used again at once (observed only; depends on the reuse interval)", "INFO", describe(s, b))
        print(f"            waiting {a.reuse_wait}s so the reuse interval has passed ...", flush=True)
        time.sleep(a.reuse_wait)
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a1["refresh_token"]})
        rec(f"old refresh token is refused after {a.reuse_wait}s", verdict(s, b, refresh_refused(s, b)),
            describe(s, b) + ("" if refresh_refused(s, b) else "  (if this failed, check the project's refresh-token reuse interval is below the wait)"))
        if rotated:
            s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": d2["refresh_token"]})
            rec("newest token of that family after the old one was replayed (observed only: reuse may revoke the family)", "INFO", describe(s, b))
    else:
        rec("session / refresh tests", "NOT TESTED", "patient-a could not sign in")

    # ---- sign-out, using FRESH sessions so earlier tests cannot influence the result --------------------
    s, b, d = login("patient-a")
    if d.get("access_token"):
        s, b = api("POST", "/auth/v1/logout?scope=local", {}, bearer=d["access_token"])
        rec("sign-out (this session) succeeds (204)", verdict(s, b, s in (200, 204)), describe(s, b))
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": d["refresh_token"]})
        rec("refresh token of the signed-out session is refused", verdict(s, b, refresh_refused(s, b)), describe(s, b))
        s, b = api("GET", "/auth/v1/user", bearer=d["access_token"])
        rec("access token after sign-out (observed only: JWTs may stay valid until they expire)", "INFO", describe(s, b))
    else:
        rec("sign-out tests (local scope)", "NOT TESTED", "fresh login failed")
    s1, _, d1 = login("patient-b")
    s2, _, d2b = login("patient-b")
    if d1.get("access_token") and d2b.get("access_token"):
        s, b = api("POST", "/auth/v1/logout?scope=global", {}, bearer=d1["access_token"])
        rec("global sign-out succeeds (204)", verdict(s, b, s in (200, 204)), describe(s, b))
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": d2b["refresh_token"]})
        rec("global sign-out also ends the user's OTHER session", verdict(s, b, refresh_refused(s, b)), describe(s, b))
    else:
        rec("global sign-out tests", "NOT TESTED", "fresh logins failed")

    # ---- storage ---------------------------------------------------------------------------------------------
    if not svc:
        for n in ("upload", "download bytes identical", "object metadata", "private bucket refuses other readers", "cleanup"):
            rec(f"storage: {n}", "NOT TESTED", "service-role key not supplied")
    else:
        path = f"gap-closure/{time.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(4)}.txt"
        body = ("FICTIONAL rehearsal file " + secrets.token_hex(32)).encode()
        digest = hashlib.sha256(body).hexdigest()
        up = f"/storage/v1/object/{BUCKET}/{path}"
        created = False
        try:
            s, b = api("POST", up, body, key=svc, raw=True, ctype="text/plain")
            created = s in (200, 201)
            rec("storage: upload (service role)", verdict(s, b, created), describe(s, b))
            if created:
                s, got = api("GET", f"/storage/v1/object/{BUCKET}/{path}", key=svc)
                same = s == 200 and hashlib.sha256(got).hexdigest() == digest and len(got) == len(body)
                rec("storage: download returns identical bytes (sha256 and length)", verdict(s, got, same), f"HTTP {s}, {len(got)} of {len(body)} bytes" + (f"; {infra_problem(s, got)}" if infra_problem(s, got) else ""))
                s, b = api("GET", f"/storage/v1/object/info/{BUCKET}/{path}", key=svc)
                m = j(b)
                size = m.get("size") or (m.get("metadata") or {}).get("size")
                rec("storage: object metadata matches (size and content type)", "BLOCKED" if infra_problem(s, b) else "PASS" if s == 200 and size == len(body) and "text/plain" in str(m.get("content_type") or m.get("contentType") or (m.get("metadata") or {}).get("mimetype", "")) else "FAIL",
                    f"HTTP {s}, size={size}, type={m.get('content_type') or (m.get('metadata') or {}).get('mimetype')}")
                # A private bucket with no storage.objects policies must not give the bytes to anyone but the service role.
                # Each reader is reported on its own. A reader counts only if its request really reached Supabase.
                def read_probe(label, path_, bearer=None):
                    s, got = api("GET", path_, key=pub, bearer=bearer)
                    name = f"storage: private bucket refuses {label}"
                    if s is not None and reached(s, got) and s == 200 and got == body:
                        rec(name, "FAIL", "BYTES LEAKED: the reader got the file")
                    elif s is not None and not reached(s, got):
                        rec(name, "NOT TESTED", "the request did not reach Supabase: " + describe(s, got))
                    elif infra_problem(s, got):
                        rec(name, "BLOCKED", describe(s, got) + f"; {infra_problem(s, got)}; no conclusion about access")
                    elif storage_denied("read", s, got):
                        rec(name, "PASS", describe(s, got) + ", documented denial (object hidden or forbidden)")
                    else:
                        rec(name, "FAIL", describe(s, got) + ", unexpected answer: not a documented authorization denial")

                read_probe("the anon key (authenticated route)", f"/storage/v1/object/{BUCKET}/{path}")
                read_probe("the public URL", f"/storage/v1/object/public/{BUCKET}/{path}")
                for who in ("patient-a", "patient-b"):
                    t = sess.get(who)
                    if t:
                        read_probe(f"signed-in {who}", f"/storage/v1/object/{BUCKET}/{path}", bearer=t["access_token"])
                    else:
                        rec(f"storage: private bucket refuses signed-in {who}", "NOT TESTED", f"{who} could not sign in, so no read was attempted")
                pb = sess.get("patient-b")
                if not pb:
                    rec("storage: signed-in patient upload is refused (no policy)", "NOT TESTED", "patient-b could not sign in, so no upload was attempted")
                else:
                    p2 = f"gap-closure/patient-upload-{secrets.token_hex(4)}.txt"
                    s, b = api("POST", f"/storage/v1/object/{BUCKET}/{p2}", b"fictional", key=pub, bearer=pb["access_token"], raw=True, ctype="text/plain")
                    name = "storage: signed-in patient upload is refused (no policy)"
                    if s in (200, 201) and reached(s, b):
                        LEFTOVERS.append(p2)
                        rec(name, "FAIL", f"HTTP {s}: upload was ALLOWED")
                    elif s is not None and not reached(s, b):
                        rec(name, "NOT TESTED", "the request did not reach Supabase: " + describe(s, b))
                    elif infra_problem(s, b):
                        rec(name, "BLOCKED", describe(s, b) + f"; {infra_problem(s, b)}; no conclusion about access")
                    elif storage_denied("upload", s, b):
                        rec(name, "PASS", describe(s, b) + ", documented policy denial")
                    else:
                        rec(name, "FAIL", describe(s, b) + ", unexpected answer: not a documented policy denial (an InvalidJWT is an authentication error, not a policy denial)")
        finally:
            for p in ([path] if created else []) + list(LEFTOVERS):
                s, b = api("DELETE", f"/storage/v1/object/{BUCKET}/{p}", key=svc)
                s2, got = api("GET", f"/storage/v1/object/{BUCKET}/{p}", key=svc)
                gone = s in (200, 204) and s2 != 200
                if gone:
                    rec(f"storage: cleanup of {p}", "PASS", f"deleted (HTTP {s}), no longer downloadable (HTTP {s2})")
                else:
                    rec(f"storage: cleanup of {p}", "FAIL", f"DELETE HTTP {s}, still downloadable: {s2 == 200}. DELETE THIS OBJECT BY HAND in bucket {BUCKET}")
                    print(f"            LEFTOVER OBJECT: {BUCKET}/{p}", flush=True)
                    R.append({"test": "LEFTOVER", "result": "FAIL", "detail": f"{BUCKET}/{p}"})

    bad = [r for r in R if r["result"] in ("FAIL", "BLOCKED")]
    json.dump(R, open(a.out, "w", encoding="utf-8"), indent=2)
    print("\n==== SUMMARY ====")
    for k in ("PASS", "FAIL", "BLOCKED", "NOT TESTED", "INFO"):
        print(f"{k:11}: {sum(r['result'] == k for r in R)}")
    print(f"{a.out} written (statuses only, scrubbed). Send it back; it contains no keys, passwords or tokens.")
    nt = sum(r["result"] == "NOT TESTED" for r in R)
    print("OVERALL:", ("PASS" + (f" (but {nt} item(s) NOT TESTED)" if nt else "")) if not bad else "FAIL")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
