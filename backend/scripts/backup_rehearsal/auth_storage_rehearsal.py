"""Auth and Storage tests against the TEST project only (neuro-mas-deployment-rehearsal).

Usage:  python -I auth_storage_rehearsal.py <fictional_accounts.local.json>
Prompts (hidden) for the project's PUBLISHABLE key, and optionally the service-role key
(Storage upload/download test; leave blank to skip it). Passwords come from the local
fictional-accounts file and are never printed. Tokens are never printed or saved.
Writes results.json next to the script's working directory (statuses and booleans only).
"""
import getpass, hashlib, json, sys, time, urllib.error, urllib.request

REF = "rtzpezgkjzsrsouihkhf"
BASE = f"https://{REF}.supabase.co"
BUCKET = "rehearsal-reports"
acc = json.load(open(sys.argv[1]))
pub = getpass.getpass("Publishable (anon) key of the TEST project: ").strip()
svc = getpass.getpass("Service-role key of the TEST project (blank = skip upload test): ").strip()
R = []


def call(method, path, body=None, key=None, bearer=None, raw=False, ctype="application/json"):
    h = {"apikey": key or pub, "Authorization": "Bearer " + (bearer or key or pub)}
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
    except Exception as e:  # network problem: report, do not guess
        return None, str(e).encode()


def j(b):
    try:
        return json.loads(b)
    except Exception:
        return {}


def rec(name, status, detail=""):
    R.append({"test": name, "result": status, "detail": detail})
    print(f"{status:10} {name}  {detail}")


def login(a):
    return call("POST", "/auth/v1/token?grant_type=password", {"email": a["email"], "password": a["pw"]})


s, _ = call("GET", "/auth/v1/health")
if s is None:
    rec("network reachability", "BLOCKED", "cannot reach the test project API from this machine")
    json.dump(R, open("results.json", "w"), indent=2)
    sys.exit(1)
rec("auth health", "PASS" if s == 200 else "FAIL", f"HTTP {s}")

tok = {}
for k in ("patient-a", "patient-b", "clinician-c"):
    s, b = login(acc[k])
    ok = s == 200 and "access_token" in j(b)
    rec(f"login correct credentials {k}", "PASS" if ok else "FAIL", f"HTTP {s}")
    if ok:
        tok[k] = j(b)
bad = dict(acc["patient-a"], pw=acc["patient-a"]["pw"] + "x")
s, b = login(bad)
rec("login wrong password patient-a", "PASS" if s == 400 else "FAIL", f"HTTP {s} {j(b).get('error_code')}")
s, b = call("POST", "/auth/v1/token?grant_type=password", {"email": "nobody-rehearsal@example.com", "password": "Wrong-pass-123"})
rec("login unknown email", "PASS" if s == 400 else "FAIL", f"HTTP {s} {j(b).get('error_code')}")
s, b = login(acc["unconfirmed-d"])
rec("login unconfirmed account (email confirmation enforced)", "PASS" if (s == 400 and j(b).get("error_code") == "email_not_confirmed") else "FAIL",
    f"HTTP {s} {j(b).get('error_code')}  (a 200 means 'Confirm email' is OFF on this project)")

a = tok.get("patient-a")
if a:
    s, b = call("GET", "/auth/v1/user", bearer=a["access_token"])
    rec("session valid: GET /user returns the right account", "PASS" if s == 200 and j(b).get("email") == acc["patient-a"]["email"] else "FAIL", f"HTTP {s}")
    s, b = call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a["refresh_token"]})
    new = j(b)
    ok = s == 200 and new.get("refresh_token") and new["refresh_token"] != a["refresh_token"]
    rec("refresh token exchange issues a NEW refresh token", "PASS" if ok else "FAIL", f"HTTP {s}")
    s2, b2 = call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a["refresh_token"]})
    rec("old refresh token re-use within the reuse window (info)", "INFO", f"HTTP {s2} {j(b2).get('error_code')}")
    time.sleep(15)
    s3, b3 = call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": a["refresh_token"]})
    rec("old refresh token rejected after the reuse window", "PASS" if s3 in (400, 401) else "FAIL", f"HTTP {s3} {j(b3).get('error_code')}")
    cur = new if ok else a
    s, _ = call("POST", "/auth/v1/logout?scope=global", {}, bearer=cur["access_token"])
    rec("sign-out (global)", "PASS" if s in (200, 204) else "FAIL", f"HTTP {s}")
    s, b = call("POST", "/auth/v1/token?grant_type=refresh_token", {"refresh_token": cur["refresh_token"]})
    rec("refresh token rejected after sign-out", "PASS" if s in (400, 401) else "FAIL", f"HTTP {s} {j(b).get('error_code')}")
    s, _ = call("GET", "/auth/v1/user", bearer=cur["access_token"])
    rec("access token after sign-out (info: JWT may stay valid until it expires)", "INFO", f"HTTP {s}")
else:
    for t in ("session", "refresh", "sign-out"):
        rec(t, "NOT TESTED", "login failed")

# Storage (bucket is private; no storage.objects policies exist in this project)
obj = next(iter([]), None)
s, _ = call("GET", f"/storage/v1/object/authenticated/{BUCKET}/does-not-matter.txt")
rec("storage: anonymous download of a private object is refused", "PASS" if s in (400, 401, 403, 404) else "FAIL", f"HTTP {s}")
b2 = tok.get("patient-b")
if b2:
    s, b = call("POST", f"/storage/v1/object/{BUCKET}/{acc['patient-b']['id']}/user-upload.txt", b"fictional", bearer=b2["access_token"], raw=True, ctype="text/plain")
    rec("storage: signed-in patient upload with no policy is refused", "PASS" if s in (400, 401, 403) else "FAIL", f"HTTP {s} {j(b).get('error','')}")
if svc:
    body = ("FICTIONAL rehearsal file " + "x" * 100).encode()
    path = f"/storage/v1/object/{BUCKET}/gap-closure/test.txt"
    s, _ = call("POST", path, body, key=svc, raw=True, ctype="text/plain")
    rec("storage: upload (service role)", "PASS" if s in (200, 201) else "FAIL", f"HTTP {s}")
    s, got = call("GET", path, key=svc)
    rec("storage: download bytes identical", "PASS" if s == 200 and hashlib.sha256(got).digest() == hashlib.sha256(body).digest() else "FAIL", f"HTTP {s}, {len(got)} bytes")
    s, b = call("GET", f"/storage/v1/object/info/{BUCKET}/gap-closure/test.txt", key=svc)
    rec("storage: object metadata", "PASS" if s == 200 else "FAIL", f"HTTP {s} size={j(b).get('size')} content_type={j(b).get('content_type')}")
    s, _ = call("DELETE", f"/storage/v1/object/{BUCKET}/gap-closure/test.txt", key=svc)
    rec("storage: cleanup of the test file", "PASS" if s in (200, 204) else "FAIL", f"HTTP {s}")
else:
    rec("storage: upload/download/metadata", "NOT TESTED", "service-role key not supplied")
json.dump(R, open("results.json", "w"), indent=2)
print("results.json written (statuses only)")
