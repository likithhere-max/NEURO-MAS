"""Checks the Expo demo on this computer and records what happened in demo/validation/report-<time>.txt.

    VALIDATE_WINDOWS.bat            (or: python demo/validate.py)

Safe to run: tests never read backend/.env, the demo never contacts Supabase or Gemini, no database is changed.
Needs the internet once, to install packages. Takes roughly 10 to 15 minutes.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKEND, WEB, DEMO = ROOT / "backend", ROOT / "frontend", ROOT / "demo"
PYTHON = BACKEND / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
OUT = DEMO / "validation"
API, SITE = "http://127.0.0.1:8000/api/v1", "http://127.0.0.1:3000"
results: list[tuple[str, str, str]] = []


class Report:
    def __init__(self, path: pathlib.Path):
        self.path = path

    def line(self, text: str = "") -> None:
        print(text.encode("ascii", "replace").decode(), flush=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    def result(self, state: str, name: str, detail: str = "") -> None:
        results.append((state, name, detail))
        self.line(f"{state:5} {name}" + (f"  --  {detail}" if detail else ""))


def run(command: list[str], cwd: pathlib.Path, log: pathlib.Path, timeout: int = 1200, env: dict | None = None):
    """Runs a command with everything it prints going to a log file. Returns (exit code, seconds).
    Says it is still working every 30 seconds, so a slow download does not look like a frozen window."""
    start = time.time()
    env = {**(env or os.environ), "PYTHONUNBUFFERED": "1"}
    with log.open("wb") as handle:
        process = subprocess.Popen(command, cwd=cwd, stdout=handle, stderr=subprocess.STDOUT, env=env,
                                   stdin=subprocess.DEVNULL)
        while True:
            try:
                code = process.wait(timeout=30)
                break
            except subprocess.TimeoutExpired:
                if time.time() - start > timeout:
                    process.kill()
                    code = -1
                    break
                last = (tail(log, 1) or [""])[0].strip().encode("ascii", "replace").decode()
                say(f"      still working, {(time.time() - start) / 60:.1f} min  {last[:70]}")
    return code, time.time() - start


def say(text: str) -> None:
    """Progress for the person watching the window; not part of the report."""
    print(text, flush=True)


def tail(log: pathlib.Path, lines: int = 25) -> list[str]:
    return log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]


def text_of(command: list[str]) -> str:
    try:
        return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT, timeout=30).strip()
    except (OSError, subprocess.SubprocessError):
        return "not found"


def describe_computer(report: Report) -> None:
    report.line(f"Computer: {platform.platform()}")
    report.line(f"Processor threads: {os.cpu_count()}")
    if os.name == "nt":
        import ctypes

        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("free", ctypes.c_ulonglong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(5)]

        memory = Memory(length=ctypes.sizeof(Memory))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory))
        report.line(f"Memory: {memory.total / 2**30:.0f} GB, {memory.free / 2**30:.0f} GB free")
    node = shutil.which("node")
    report.line(f"Python: {platform.python_version()}   Node: {text_of([node, '--version']) if node else 'NOT FOUND'}")


def outer() -> int:
    """Install what is needed with the system Python, then continue inside the project's own environment."""
    OUT.mkdir(exist_ok=True)
    report = Report(OUT / f"report-{dt.datetime.now():%Y%m%d-%H%M%S}.txt")
    report.line(f"NeuroCare AI validation, {dt.datetime.now():%d %B %Y %H:%M}")
    describe_computer(report)
    report.line()
    say("Keep this window open (you can minimise it). It takes about 10 to 20 minutes, longer on slow internet.")
    say("Step 1: installing packages ...")
    log = OUT / "setup.log"
    code, seconds = run([sys.executable, str(DEMO / "start.py"), "setup"], ROOT, log, timeout=1800)
    report.result("PASS" if code == 0 else "FAIL", "setup: backend and web packages install", f"{seconds:.0f} s")
    if code:
        for line in tail(log):
            report.line("      " + line)
        return finish(report)
    say("Step 2: installing test tools ...")
    log = OUT / "tools.log"
    code, _ = run([str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements-dev.txt",
                   "playwright", "psutil"], BACKEND, log)
    report.result("PASS" if code == 0 else "FAIL", "install test tools")
    if code:
        for line in tail(log):
            report.line("      " + line)
        return finish(report)
    return subprocess.call([str(PYTHON), str(DEMO / "validate.py"), "--inside", str(report.path)])


def finish(report: Report) -> int:
    failed = [name for state, name, _ in results if state == "FAIL"]
    report.line()
    report.line(f"FINISHED: {len(failed)} failed step(s)" + (": " + "; ".join(failed) if failed else ""))
    return 1 if failed else 0


# ---- the part that runs inside backend/.venv -------------------------------------------------------------------------
PYTEST = ("import sys; sys.path.insert(0, '.'); from app.core import config; "
          "config.Settings.model_config['env_file'] = None; config.get_settings.cache_clear(); "
          "import pytest; sys.exit(pytest.main(['tests', '-q', '-rf', '-p', 'no:cacheprovider']))")


def backend_tests(report: Report) -> None:
    say("Step 3: backend tests (the longest test step) ...")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SUPABASE", "GEMINI", "NEUROMAS_"))}
    log = OUT / "backend-tests.log"
    code, seconds = run([str(PYTHON), "-c", PYTEST], BACKEND, log, timeout=1800, env=env)
    lines = tail(log, 60)
    summary = next((line for line in reversed(lines) if " passed" in line or " failed" in line), "no summary")
    report.result("PASS" if code == 0 else "FAIL", "backend tests", f"{summary.strip(' =')} ({seconds:.0f} s)")
    for line in lines:
        if line.startswith(("FAILED", "ERROR")):
            report.line("      " + line[:220])


def web_tests(report: Report) -> None:
    say("Step 4: web tests ...")
    node = shutil.which("node")
    for name, script, arguments in (("web unit tests", "vitest/vitest.mjs", ["run"]),
                                    ("web type check", "typescript/bin/tsc", ["--noEmit"])):
        log = OUT / (name.replace(" ", "-") + ".log")
        code, seconds = run([node, str(WEB / "node_modules" / script), *arguments], WEB, log)
        summary = next((line.strip() for line in reversed(tail(log)) if line.strip().startswith("Tests ")), "")
        report.result("PASS" if code == 0 else "FAIL", name, f"{summary} ({seconds:.0f} s)".strip())
        if code:
            for line in tail(log):
                report.line("      " + line[:220])


def http(method: str, path: str, token: str | None = None, body: dict | None = None):
    request = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json"})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data, status = response.read(), response.status
    except urllib.error.HTTPError as error:
        data, status = error.read(), error.code
    return status, (time.perf_counter() - start) * 1000, json.loads(data or b"null")


class Demo:
    """START_DEMO, exactly as the .bat runs it, without opening a browser window."""

    def __init__(self, report: Report, label: str):
        self.log = OUT / f"demo-server-{label}.log"
        self.handle = self.log.open("wb")
        start = time.time()
        self.process = subprocess.Popen([str(PYTHON), str(DEMO / "start.py"), "--no-browser"], cwd=ROOT,
                                        stdout=self.handle, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.ready = False
        while time.time() - start < 420 and self.process.poll() is None:
            try:
                urllib.request.urlopen(SITE + "/login", timeout=3).close()
                self.ready = True
                break
            except OSError:
                time.sleep(0.5)
        report.result("PASS" if self.ready else "FAIL", f"demo starts ({label})", f"ready in {time.time() - start:.0f} s")
        if not self.ready:
            for line in tail(self.log):
                report.line("      " + line[:220])

    def memory_mb(self) -> float:
        import psutil

        try:
            root = psutil.Process(self.process.pid)
            return sum(p.memory_info().rss for p in [root, *root.children(recursive=True)]) / 2**20
        except psutil.Error:
            return 0.0

    def stop(self) -> None:
        import psutil

        try:
            root = psutil.Process(self.process.pid)
            family = [*root.children(recursive=True), root]
            for process in family:
                process.terminate()
            psutil.wait_procs(family, timeout=10)
        except psutil.Error:
            pass
        self.handle.close()
        time.sleep(1)


def walkthrough(report: Report) -> None:
    log = OUT / "walkthrough.log"
    code, seconds = run([str(PYTHON), str(DEMO / "walkthrough.py"), str(OUT / "screenshots")], ROOT, log, timeout=600)
    report.result("PASS" if code == 0 else "FAIL", "browser walkthrough of the demo", f"{seconds:.0f} s")
    for line in tail(log, 40):
        report.line("      " + line[:220])


def performance(report: Report, demo: Demo) -> None:
    tokens = {}
    for role, email in (("patient", "asha.demo@example.com"), ("clinician", "doctor.demo@example.com")):
        status, ms, body = http("POST", "/auth/login", body={"email": email, "password": "demo-only"})
        report.result("PASS" if status == 200 else "FAIL", f"{role} sign-in request", f"{status} in {ms:.0f} ms")
        tokens[role] = (body or {}).get("access_token")
    status, _, _ = http("GET", "/patients")
    report.result("PASS" if status == 401 else "FAIL", "patient list refused without sign-in", f"status {status}")
    status, ms, patients = http("GET", "/patients", tokens["patient"])
    only_own = status == 200 and len(patients) == 1
    report.result("PASS" if only_own else "FAIL", "patient sees only her own record", f"{status} in {ms:.0f} ms")
    if not only_own:
        return
    patient_id = patients[0]["id"]
    before = demo.memory_mb()
    times, statuses = [], []
    for token in (tokens["patient"], tokens["clinician"]):
        for _ in range(5):          # stays under the per-user limit of 6 assessments a minute
            status, ms, _ = http("POST", f"/workflows/symptom-assessment/{patient_id}", token,
                                 {"free_text": "My right hand shakes at rest and my walking is slower"})
            times.append(ms)
            statuses.append(status)
    good = all(s == 200 for s in statuses)
    report.result("PASS" if good else "FAIL", "10 repeated assessments",
                  f"typical {sorted(times)[len(times) // 2]:.0f} ms, slowest {max(times):.0f} ms, statuses {sorted(set(statuses))}")
    report.result("INFO", "memory used by the demo servers", f"{before:.0f} MB before, {demo.memory_mb():.0f} MB after")


def server_log_check(report: Report) -> None:
    bad = []
    for log in OUT.glob("demo-server-*.log"):
        bad += [f"{log.name}: {line[:200]}" for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
                if "Traceback" in line or "ERROR" in line or "Error:" in line]
    report.result("PASS" if not bad else "FAIL", "server logs have no errors", f"{len(bad)} line(s)")
    for line in bad[:10]:
        report.line("      " + line)


def inside(report_path: str) -> int:
    report = Report(pathlib.Path(report_path))
    text = report.path.read_text(encoding="utf-8")
    results.extend(("FAIL" if line.startswith("FAIL") else "PASS", line[6:], "") for line in text.splitlines()
                   if line.startswith(("PASS ", "FAIL ")))
    for old in OUT.glob("demo-server-*.log"):
        old.unlink()
    for step in (backend_tests, web_tests):
        try:
            step(report)
        except Exception as error:  # noqa: BLE001 -- record it and carry on
            report.result("FAIL", step.__name__, repr(error)[:200])
    say("Step 5: starting the demo and clicking through it ...")
    for label in ("first start", "second start"):
        demo = Demo(report, label)
        try:
            if demo.ready:
                walkthrough(report) if label == "first start" else performance(report, demo)
        except Exception as error:  # noqa: BLE001
            report.result("FAIL", label, repr(error)[:200])
        finally:
            demo.stop()
    server_log_check(report)
    return finish(report)


if __name__ == "__main__":
    sys.exit(inside(sys.argv[2]) if sys.argv[1:2] == ["--inside"] else outer())
