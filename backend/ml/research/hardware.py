"""
What the training run is really using. Nothing is claimed about a GPU that PyTorch cannot see.

torch is optional: the scikit-learn pipeline imports this module without it.
"""
from __future__ import annotations

import csv
import ctypes
import gc
import logging
import os
import platform
import random
import shutil
import subprocess
import threading

import numpy as np

logger = logging.getLogger("neuromas.hardware")
GPU_MEMORY_FRACTION = 0.85       # leave room for Windows and the desktop on an 8 GB card


def workers() -> int:
    """CPU workers for parallel fits: keep two logical cores free for the editor, the servers and Windows."""
    return max(1, (os.cpu_count() or 2) - 2)


def cpu_model() -> str:
    try:
        if platform.system() == "Windows":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        with open("/proc/cpuinfo") as f:
            return next(line.split(":", 1)[1].strip() for line in f if line.startswith("model name"))
    except (OSError, StopIteration, ImportError):
        return platform.processor() or "unknown"


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong) for n in ("total", "available", "page_total", "page_available", "virtual_total",
                                          "virtual_available", "extended")]


def ram_gb() -> tuple[float | None, float | None]:
    """(total, free) in GiB."""
    try:
        if platform.system() == "Windows":
            status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return round(status.total / 2 ** 30, 1), round(status.available / 2 ** 30, 1)
        with open("/proc/meminfo") as f:
            kb = {line.split(":")[0]: int(line.split()[1]) for line in f}
        return round(kb["MemTotal"] / 2 ** 20, 1), round(kb["MemAvailable"] / 2 ** 20, 1)
    except (OSError, KeyError, AttributeError):
        return None, None


def peak_process_memory_mb() -> float | None:
    try:
        if platform.system() == "Windows":
            class Counters(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
                    (n, ctypes.c_size_t) for n in ("peak_working_set", "working_set", "qpp", "qp", "qnpp", "qnp",
                                                   "pagefile", "peak_pagefile")]
            c = Counters(cb=ctypes.sizeof(Counters))
            kernel, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
            psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb)
            return round(c.peak_working_set / 2 ** 20, 1)
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    except (OSError, AttributeError, ImportError):
        return None


def nvidia_smi(fields: str) -> list[str] | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, f"--query-gpu={fields}", "--format=csv,noheader,nounits"], capture_output=True,
                             text=True, timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    row = next(csv.reader(out.splitlines()), None)
    return None if row is None else [v.strip() for v in row]


def detect() -> dict:
    """Everything the benchmark report records about this machine."""
    total, free = ram_gb()
    info = {"system": f"{platform.system()} {platform.release()}", "cpu": cpu_model(), "logical_cores": os.cpu_count(),
            "ram_total_gb": total, "ram_free_gb": free, "python": platform.python_version()}
    smi = nvidia_smi("name,memory.total,memory.free,driver_version")
    info["nvidia_driver"] = None if smi is None else {
        "gpu": smi[0], "vram_total_mb": smi[1], "vram_free_mb": smi[2], "driver_version": smi[3]}
    for name in ("numpy", "pandas", "scipy", "sklearn", "torch"):
        try:
            info[name] = __import__(name).__version__
        except ImportError:
            info[name] = None
    info.update(cuda_available=False, cuda_version=None, torch_gpu=None)
    if info["torch"]:
        import torch
        info["cuda_version"] = torch.version.cuda
        info["cuda_available"] = bool(torch.cuda.is_available())
        if info["cuda_available"]:
            info["torch_gpu"] = torch.cuda.get_device_name(0)
    return info


def why_no_gpu(info: dict) -> str | None:
    if info["cuda_available"]:
        return None
    if info["nvidia_driver"] is None:
        return "no NVIDIA driver is visible here (nvidia-smi is missing): this environment has no access to a GPU"
    if info["torch"] is None:
        return "PyTorch is not installed in this environment"
    if info["cuda_version"] is None:
        return "this PyTorch build is CPU-only; install a CUDA build in a separate environment"
    return "PyTorch cannot use CUDA: the driver is probably older than the CUDA version PyTorch was built with"


def select_device(require_gpu: bool = False, prefer: str = "auto"):
    """CUDA when PyTorch can use it, otherwise CPU. The choice and the reason are logged."""
    import torch
    info = detect()
    use = prefer != "cpu" and info["cuda_available"]
    if require_gpu and not use:
        raise SystemExit(f"No GPU: {why_no_gpu(info)}. Nothing was trained.")
    device = torch.device("cuda" if use else "cpu")
    if use:
        torch.cuda.set_per_process_memory_fraction(GPU_MEMORY_FRACTION)
        message = f"device=cuda ({info['torch_gpu']}, CUDA {info['cuda_version']})"
    else:
        message = f"device=cpu ({'requested' if prefer == 'cpu' else why_no_gpu(info)})"
    logger.warning(message)
    print(message, flush=True)
    return device


def describe(device) -> dict:
    info = detect()
    out = {"device": device.type, "cpu": info["cpu"], "logical_cores": info["logical_cores"],
           "ram_total_gb": info["ram_total_gb"], "system": info["system"], "python": info["python"],
           "torch": info["torch"], "gpu": None}
    if device.type == "cuda":
        import torch
        p = torch.cuda.get_device_properties(device)
        out.update(gpu=p.name, vram_total_gb=round(p.total_memory / 1024 ** 3, 2), cuda=torch.version.cuda,
                   driver=(info["nvidia_driver"] or {}).get("driver_version"))
    return out


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    try:
        import torch
    except ImportError:
        return
    torch.manual_seed(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def release_gpu_memory() -> None:
    gc.collect()
    try:
        import torch
    except ImportError:
        return
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


class GpuSampler:
    """Polls nvidia-smi while something runs: utilisation and memory in use. Empty without an NVIDIA GPU."""

    def __init__(self, every: float = 0.5):
        self.every, self.samples, self._stop = every, [], threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            row = nvidia_smi("utilization.gpu,memory.used")
            if row is None:
                return
            try:
                self.samples.append((float(row[0]), float(row[1])))
            except ValueError:
                pass
            self._stop.wait(self.every)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=25)

    def summary(self) -> dict | None:
        if not self.samples:
            return None
        use, mem = np.array(self.samples).T
        return {"samples": len(use), "gpu_utilisation_mean_pct": round(float(use.mean()), 1),
                "gpu_utilisation_max_pct": float(use.max()), "gpu_memory_used_max_mb": float(mem.max())}
