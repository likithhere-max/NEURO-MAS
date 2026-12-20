"""Auth and Storage rehearsal against the TEST project only (neuro-mas-deployment-rehearsal).

Usage:  python -I auth_storage_rehearsal.py --accounts <fictional_accounts.local.json> [--out results.json] [--reuse-wait 15]

Hidden prompts: the project's PUBLISHABLE key, and optionally its service-role/secret key (needed only for the
Storage upload/download/cleanup tests; leave blank to mark them NOT TESTED).

Safety:
  * Requests go ONLY to https://rtzpezgkjzsrsouihkhf.supabase.co. (Self-tests may set NMAS_TEST_BASE_URL to a
    127.0.0.1 address; any other override is refused.)
  * Passwords, keys and tokens are kept in memory only. Everything printed or written passes through scrub().
  * Statuses: PASS / FAIL / NOT TESTED / BLOCKED / INFO. INFO records an observed behaviour that is not asserted.
  * Exit code 0 only if there is no FAIL, no BLOCKED and no failed cleanup.
"""
import argparse, base64, getpass, hashlib, json, os, secrets, sys, time, urllib.error, urllib.request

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


def call(method, path, body=None, key=None, bearer=None, raw=False, ctype="application/json"):
    """Returns (status, bytes). status None means the network call itself failed."""
    h = {"apikey": key}
    tok = bearer or (key if not key.startswith("sb_") else None)  # new-style keys are not JWTs: apikey header only
    if tok:
        h["Authorization"] = "Bearer " + tok
    data = None
    if body is not None:
        data = body if raw else json.dumps(body).encode()
        h["Content-Type"] = ctype
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, scrub(f"{type(e).__name__}: {e}").encode()


def j(b):
    try:
        return json.loads(b)
    except Exception:
        return {}


def ecode(b):
    d = j(b)
    return d.get("error_code") or d.get("code") or d.get("error") or d.get("message") or ""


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
    cp, cs = jwt_claims(pub), jwt_claims(svc)
    if cp.get("role") == "service_role" or pub.startswith("sb_secret_"):
        sys.exit("The first key is a service/secret key. Enter the PUBLISHABLE key there. Nothing was sent.")
    for c, nm in ((cp, "publishable"), (cs, "service")):
        if c.get("ref") and c["ref"] != REF:
            sys.exit(f"The {nm} key belongs to a different project. Nothing was sent.")
    if svc and not (cs.get("role") == "service_role" or svc.startswith("sb_secret_")):
        sys.exit("The second key is not a service-role/secret key. Nothing was sent.")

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
        rec("network: test project reachable", "BLOCKED", b.decode())
        json.dump(R, open(a.out, "w", encoding="utf-8"), indent=2)
        return 1
    rec("auth service health", "PASS" if s == 200 else "FAIL", f"HTTP {s}")

    # ---- credentials -------------------------------------------------------------------------------
    sess = {}
    for k in ("patient-a", "patient-b", "clinician-c"):
        s, b, d = login(k)
        ok = s == 200 and bool(d.get("access_token")) and bool(d.get("refresh_token"))
        rec(f"login with correct credentials: {k}", "BLOCKED" if blocked(s) else ("PASS" if ok else "FAIL"), f"HTTP {s}" + ("" if ok else f" {ecode(b)}"))
        if ok:
            sess[k] = d
    s, b, _ = login("patient-a", acc["patient-a"]["pw"] + "-wrong")
    rec("login with wrong password is refused (400 invalid_credentials)", "BLOCKED" if blocked(s) else ("PASS" if s == 400 and ecode(b) == "invalid_credentials" else "FAIL"), f"HTTP {s} {ecode(b)}")
    s, b = api("POST", "/auth/v1/token?grant_type=password", {"email": "no-such-user-rehearsal@example.com", "password": "Wrong-pass-123"})
    rec("login with unknown email is refused the same way", "BLOCKED" if blocked(s) else ("PASS" if s == 400 and ecode(b) == "invalid_credentials" else "FAIL"), f"HTTP {s} {ecode(b)}")
    s, b, d = login("unconfirmed-d")
    rec("account with unconfirmed email cannot sign in (400 email_not_confirmed)", "BLOCKED" if blocked(s) else ("PASS" if s == 400 and ecode(b) == "email_not_confirmed" else "FAIL"), f"HTTP {s} {ecode(b)}")
    rec("the project's 'Confirm email' switch for NEW sign-ups", "NOT TESTED", "needs a real sign-up (creates a user and sends mail); check Dashboard > Authentication > Providers > Email")

    # ---- session, refresh rotation, reuse ---------------------------------------------------------------
    a1 = sess.get("patient-a")
    if a1:
        s, b = api("GET", "/auth/v1/user", bearer=a1["access_token"])
        rec("access token identifies the right account", "PASS" if s == 200 and j(b).get("email") == acc["patient-a"]["email"] else "FAIL", f"HTTP {s}")
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a1["refresh_token"]})
        d2 = j(b)
        if d2.get("refresh_token"):
            SECRETS.update([d2["refresh_token"], d2.get("access_token", "")])
        rotated = s == 200 and d2.get("refresh_token") and d2["refresh_token"] != a1["refresh_token"]
        rec("refresh issues a new access and a new refresh token", "PASS" if rotated else "FAIL", f"HTTP {s}" + ("" if rotated else f" {ecode(b)}"))
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a1["refresh_token"]})
        rec("old refresh token used again at once (observed only; depends on the reuse interval)", "INFO", f"HTTP {s} {ecode(b)}")
        print(f"            waiting {a.reuse_wait}s so the reuse interval has passed ...", flush=True)
        time.sleep(a.reuse_wait)
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a1["refresh_token"]})
        rec(f"old refresh token is refused after {a.reuse_wait}s", "BLOCKED" if blocked(s) else ("PASS" if s in (400, 401) else "FAIL"),
            f"HTTP {s} {ecode(b)}" + ("" if s in (400, 401) else "  (if this failed, check the project's refresh-token reuse interval is below the wait)"))
        if rotated:
            s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": d2["refresh_token"]})
            rec("newest token of that family after the old one was replayed (observed only: reuse may revoke the family)", "INFO", f"HTTP {s} {ecode(b)}")
    else:
        rec("session / refresh tests", "NOT TESTED", "patient-a could not sign in")

    # ---- sign-out, using FRESH sessions so earlier tests cannot influence the result --------------------
    s, b, d = login("patient-a")
    if d.get("access_token"):
        s, _ = api("POST", "/auth/v1/logout?scope=local", {}, bearer=d["access_token"])
        rec("sign-out (this session) succeeds (204)", "PASS" if s in (200, 204) else "FAIL", f"HTTP {s}")
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": d["refresh_token"]})
        rec("refresh token of the signed-out session is refused", "PASS" if s in (400, 401) else "FAIL", f"HTTP {s} {ecode(b)}")
        s, b = api("GET", "/auth/v1/user", bearer=d["access_token"])
        rec("access token after sign-out (observed only: JWTs may stay valid until they expire)", "INFO", f"HTTP {s} {ecode(b)}")
    else:
        rec("sign-out tests (local scope)", "NOT TESTED", "fresh login failed")
    s1, _, d1 = login("patient-b")
    s2, _, d2b = login("patient-b")
    if d1.get("access_token") and d2b.get("access_token"):
        s, _ = api("POST", "/auth/v1/logout?scope=global", {}, bearer=d1["access_token"])
        rec("global sign-out succeeds (204)", "PASS" if s in (200, 204) else "FAIL", f"HTTP {s}")
        s, b = api("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": d2b["refresh_token"]})
        rec("global sign-out also ends the user's OTHER session", "PASS" if s in (400, 401) else "FAIL", f"HTTP {s} {ecode(b)}")
    else:
        rec("global sign-out tests", "NOT TESTED", "fresh logins failed")

    # ---- storage ---------------------------------------------------------------------------------------------
    if not svc:
        for n in ("upload", "download bytes identical", "object metadata", "private bucket denies anonymous and signed-in readers", "cleanup"):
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
            rec("storage: upload (service role)", "BLOCKED" if blocked(s) else ("PASS" if created else "FAIL"), f"HTTP {s}" + ("" if created else f" {ecode(b)}"))
            if created:
                s, got = api("GET", f"/storage/v1/object/{BUCKET}/{path}", key=svc)
                same = s == 200 and hashlib.sha256(got).hexdigest() == digest and len(got) == len(body)
                rec("storage: download returns identical bytes (sha256 and length)", "PASS" if same else "FAIL", f"HTTP {s}, {len(got)} of {len(body)} bytes")
                s, b = api("GET", f"/storage/v1/object/info/{BUCKET}/{path}", key=svc)
                m = j(b)
                size = m.get("size") or (m.get("metadata") or {}).get("size")
                rec("storage: object metadata matches (size and content type)", "PASS" if s == 200 and size == len(body) and "text/plain" in str(m.get("content_type") or m.get("contentType") or (m.get("metadata") or {}).get("mimetype", "")) else "FAIL",
                    f"HTTP {s}, size={size}, type={m.get('content_type') or (m.get('metadata') or {}).get('mimetype')}")
                # A private bucket with no storage.objects policies must not give the bytes to anyone but the service role.
                leaks = []
                s, got = api("GET", f"/storage/v1/object/{BUCKET}/{path}", key=pub)
                if s == 200 and got == body: leaks.append("anon-key authenticated route")
                s, got = api("GET", f"/storage/v1/object/public/{BUCKET}/{path}", key=pub)
                if s == 200 and got == body: leaks.append("public URL")
                for who in ("patient-a", "patient-b"):
                    t = sess.get(who)
                    if t:
                        s, got = api("GET", f"/storage/v1/object/{BUCKET}/{path}", key=pub, bearer=t["access_token"])
                        if s == 200 and got == body: leaks.append(f"signed-in {who}")
                rec("storage: private bucket does not return the bytes to anon / public URL / signed-in patients", "PASS" if not leaks else "FAIL", "no reader other than the service role got the bytes" if not leaks else f"BYTES LEAKED via: {leaks}")
                pb = sess.get("patient-b")
                if pb:
                    p2 = f"gap-closure/patient-upload-{secrets.token_hex(4)}.txt"
                    s, b = api("POST", f"/storage/v1/object/{BUCKET}/{p2}", b"fictional", key=pub, bearer=pb["access_token"], raw=True, ctype="text/plain")
                    if s in (200, 201):
                        LEFTOVERS.append(p2)
                        rec("storage: signed-in patient upload is refused (no policy)", "FAIL", f"HTTP {s}: upload was ALLOWED")
                    else:
                        rec("storage: signed-in patient upload is refused (no policy)", "BLOCKED" if blocked(s) else ("PASS" if s in (400, 401, 403) else "FAIL"), f"HTTP {s} {ecode(b)}")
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
