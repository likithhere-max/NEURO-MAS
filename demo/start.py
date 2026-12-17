"""Set up and start the Expo demo. Used by SETUP_DEMO.bat and START_DEMO.bat; also works as
`python demo/start.py setup` / `python demo/start.py` on macOS and Linux.

setup   installs the backend and web packages (needs the internet, once)
start   builds the web app, starts the demo API and the web app, opens the browser (no internet needed)
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKEND, WEB = ROOT / "backend", ROOT / "frontend"
VENV = BACKEND / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
NEXT = WEB / "node_modules" / "next" / "dist" / "bin" / "next"
ENV = {**os.environ, "NEXT_PUBLIC_API_BASE_URL": "http://127.0.0.1:8000/api/v1", "NEXT_TELEMETRY_DISABLED": "1"}


def stop(message: str) -> None:
    print(f"\nCannot continue: {message}")
    raise SystemExit(1)


def node() -> str:
    exe = shutil.which("node")
    if not exe:
        stop("Node.js is not installed. Install the LTS version from nodejs.org, then run this again.")
    version = subprocess.check_output([exe, "--version"], text=True).strip().lstrip("v")
    if tuple(int(x) for x in version.split(".")[:2]) < (20, 9):
        stop(f"Node.js {version} is too old; this app needs 20.9 or newer (nodejs.org).")
    return exe


def setup() -> None:
    node()
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        stop("npm was not found next to Node.js.")
    if not PYTHON.exists():
        print("Creating the Python environment ...")
        venv.create(VENV, with_pip=True)
    print("Installing backend packages ...")
    subprocess.check_call([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt"],
                          cwd=BACKEND)
    print("Installing web packages ...")
    if subprocess.call([npm, "ci", "--no-audit", "--no-fund"], cwd=WEB):
        stop("the web packages did not install. Close VS Code and any running web server, check the internet, try again.")
    print("\nSetup finished. From now on the demo starts without the internet: run START_DEMO.bat")


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_for(url: str, process: subprocess.Popen, name: str) -> None:
    for _ in range(120):
        if process.poll() is not None:
            stop(f"the {name} stopped while starting (see the messages above).")
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except OSError:
            time.sleep(0.5)
    stop(f"the {name} did not answer within a minute.")


BUILD_STAMP = WEB / ".next" / "demo-build.stamp"


def web_fingerprint() -> str:
    """Changes when anything that goes into the web build changes."""
    digest = hashlib.sha256(ENV["NEXT_PUBLIC_API_BASE_URL"].encode())
    files = [p for folder in ("app", "components", "lib", "public") for p in (WEB / folder).rglob("*") if p.is_file()]
    files += [p for p in WEB.glob("*") if p.suffix in {".js", ".json", ".ts"} and p.name != "next-env.d.ts"]
    for path in sorted(files):
        digest.update(path.relative_to(WEB).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def build_web(exe: str) -> None:
    """Building takes about a minute, so it is skipped when nothing changed since the last demo build."""
    fingerprint = web_fingerprint()
    if (WEB / ".next" / "BUILD_ID").exists() and BUILD_STAMP.exists():
        if BUILD_STAMP.read_text(encoding="utf-8") == f"{fingerprint} {(WEB / '.next' / 'BUILD_ID').read_text(encoding='utf-8')}":
            print("Web app already built.")
            return
    print("Preparing the web app (about a minute, only after changes) ...")
    BUILD_STAMP.unlink(missing_ok=True)
    if subprocess.call([exe, str(NEXT), "build"], cwd=WEB, env=ENV):
        stop("the web app did not build. If it mentions a missing package, run SETUP_DEMO.bat.")
    BUILD_STAMP.write_text(f"{fingerprint} {(WEB / '.next' / 'BUILD_ID').read_text(encoding='utf-8')}", encoding="utf-8")


def start() -> None:
    exe = node()
    if not PYTHON.exists() or not NEXT.exists():
        stop("run SETUP_DEMO.bat first (once, with internet).")
    check = subprocess.run([str(PYTHON), "-c", "import app.main, app.services.symptom_language"], cwd=BACKEND,
                           capture_output=True, text=True)
    if check.returncode:
        stop("backend packages are missing; run SETUP_DEMO.bat.\n" + check.stderr.strip().splitlines()[-1])
    for port in (8000, 3000):
        if port_in_use(port):
            stop(f"something is already running on port {port}. Close the other server window and try again.")
    build_web(exe)
    running: list[subprocess.Popen] = []
    try:
        running.append(subprocess.Popen([str(PYTHON), str(ROOT / "demo" / "demo_server.py")], env=ENV))
        wait_for("http://127.0.0.1:8000/api/v1/system/demo", running[-1], "demo API")
        running.append(subprocess.Popen([exe, str(NEXT), "start", "-H", "127.0.0.1", "-p", "3000"], cwd=WEB, env=ENV))
        wait_for("http://127.0.0.1:3000/login", running[-1], "web app")
        print("\n  Demo ready:  http://127.0.0.1:3000\n  Keep this window open. Press Ctrl+C to stop.\n")
        if "--no-browser" not in sys.argv:
            webbrowser.open("http://127.0.0.1:3000/login")
        while all(p.poll() is None for p in running):
            time.sleep(1)
        print("A server stopped unexpectedly; see the messages above.")
    except KeyboardInterrupt:
        print("\nStopping ...")
    finally:
        for p in running:
            p.terminate()


if __name__ == "__main__":
    setup() if sys.argv[1:2] == ["setup"] else start()
