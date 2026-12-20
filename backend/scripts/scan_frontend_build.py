"""
Check a built frontend (before uploading it to Netlify) for anything that must never reach a browser.

    python backend/scripts/scan_frontend_build.py frontend/.netlify frontend/.next [--env backend/.env]

Looks for: the VALUES of every secret in backend/.env (Supabase secret key, Gemini key, invite code, ...) when --env is given,
key-shaped strings (Supabase secret / service-role keys, Google API keys, private keys), localhost API addresses, and checks
that the production API address is present. Prints file names and the NAME of what matched, never a value.
Exit 0 = PASS. Run it on the computer where you build; it reads files only and sends nothing anywhere.
"""
import argparse
import pathlib
import re
import sys

API = "https://neuro-mas-api.onrender.com/api/v1"
PATTERNS = {
    "Supabase secret key (sb_secret_...)": re.compile(rb"sb_secret_[A-Za-z0-9_\-]{10,}"),
    "service_role JWT": re.compile(rb"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]*c2VydmljZV9yb2xl[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]+"),
    "Google/Gemini API key (AIza...)": re.compile(rb"AIza[0-9A-Za-z_\-]{35}"),
    "private key block": re.compile(rb"-----BEGIN (RSA |EC )?PRIVATE KEY-----"),
    "secret variable name": re.compile(rb"SUPABASE_SECRET_KEY|GEMINI_API_KEY|CLINICIAN_INVITE_CODE"),
    "localhost API address": re.compile(rb"https?://(localhost|127\.0\.0\.1)(:\d+)?/api/v1"),
}
SKIP = {".map"}   # source maps are not uploaded by the Next.js runtime; they are still scanned for secret VALUES below
SECRET_NAMES = ("SECRET", "KEY", "PASSWORD", "INVITE", "TOKEN")


def secret_values(env_file: pathlib.Path) -> dict[str, bytes]:
    out = {}
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip().strip('"').strip("'")
        if any(s in name.upper() for s in SECRET_NAMES) and "PUBLISHABLE" not in name.upper() and len(value) >= 8:
            out[name] = value.encode()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--env")
    a = ap.parse_args()
    values = secret_values(pathlib.Path(a.env)) if a.env else {}
    findings, files, api_seen = [], 0, False
    for d in a.dirs:
        for f in pathlib.Path(d).rglob("*"):
            if not f.is_file() or "cache" in f.parts:
                continue
            try:
                data = f.read_bytes()
            except OSError:
                continue
            files += 1
            api_seen = api_seen or API.encode() in data
            for name, v in values.items():
                if v in data:
                    findings.append(f"{f}: value of {name} from the env file")
            if f.suffix in SKIP:
                continue
            browser_file = "/static/" in str(f).replace("\\", "/")     # what every visitor downloads
            for label, rx in PATTERNS.items():
                if label == "secret variable name" and not browser_file:
                    continue                                          # server bundles may mention names, never values
                if rx.search(data):
                    findings.append(f"{f}: {label}")
    print(f"scanned {files} files in {', '.join(a.dirs)}; secret values checked: {len(values)} ({', '.join(values) or 'none, pass --env'})")
    print(("PASS" if api_seen else "FAIL") + f"  production API address {API} is built in")
    for x in findings[:50]:
        print("FAIL  " + x)
    if not findings:
        print("PASS  no secret values, key-shaped strings or localhost API addresses found")
    return 0 if api_seen and not findings else 1


if __name__ == "__main__":
    sys.exit(main())
