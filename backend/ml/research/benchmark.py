"""
Hardware report and GPU check.

    python -m ml.research.benchmark                 # after python -m ml.synthetic.build
    python -m ml.research.benchmark --require-gpu   # fail instead of measuring the CPU only

Records the machine, runs a small GPU test, then trains the same GRU for the same number of epochs on the CPU and,
when PyTorch can use one, on the GPU, with utilisation and memory sampled. Writes runs_gpu/HARDWARE_REPORT.json and
.md. Without a GPU it says why and measures the CPU only; no GPU number is ever estimated.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn

from ml.research import hardware
from ml.research.gpu_train import CHANNELS, GRU, normalise, sequences, train_step
from ml.research.train import LABEL, split

SEED, EPOCHS, BATCH = 0, 5, 256


def smoke_test(device: torch.device) -> dict:
    """A tensor operation and one training step really on `device`, with mixed precision on CUDA."""
    hardware.seed_everything(SEED)
    a = torch.randn(512, 512, device=device)
    product = a @ a.T
    model = GRU(5, 4).to(device)
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")
    train_step(model, nn.CrossEntropyLoss(), torch.randn(64, 24, 5), torch.randint(0, 4, (64,)), device, scaler, 64)
    grads = [p.grad for p in model.parameters()]
    return {"passed": bool(torch.isfinite(product).all()) and all(g is not None and g.device.type == device.type
                                                                  for g in grads),
            "tensor_device": str(product.device), "parameter_device": str(grads[0].device)}


def timed_training(X, y, device: torch.device) -> dict:
    hardware.seed_everything(SEED)
    model = GRU(X.shape[-1], int(y.max()) + 1).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3)
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")
    loss_fn = nn.CrossEntropyLoss()
    X, y = torch.as_tensor(X), torch.as_tensor(y)
    rng = np.random.default_rng(SEED)
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    piece = BATCH
    with hardware.GpuSampler() as sampler:
        started = time.perf_counter()
        for _ in range(EPOCHS):
            for chunk in np.array_split(rng.permutation(len(X)), max(1, len(X) // BATCH)):
                piece = train_step(model, loss_fn, X[chunk], y[chunk], device, scaler, piece)
                scaler.step(opt)
                scaler.update()
        if device.type == "cuda":
            torch.cuda.synchronize()
        seconds = time.perf_counter() - started
    model.eval()
    with torch.no_grad():
        loss = float(loss_fn(model(X.to(device)).float(), y.to(device)))
    out = {"seconds": round(seconds, 2), "final_loss": round(loss, 6), "rows_per_batch_used": piece,
           "peak_process_memory_mb": hardware.peak_process_memory_mb(),
           "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 1024 ** 2, 1) if device.type == "cuda" else None,
           "nvidia_smi": sampler.summary() if device.type == "cuda" else None}
    del model
    hardware.release_gpu_memory()
    return out


def run(data: Path, require_gpu: bool = False) -> dict:
    info = hardware.detect()
    gpu = hardware.select_device(require_gpu=require_gpu)
    frame = pd.read_csv(data / "longitudinal.csv.gz")
    X, ids = sequences(frame, CHANNELS)
    y = frame.groupby("patient_id", sort=False)["course"].first().loc[ids]
    y = y.astype("category").cat.codes.to_numpy().astype(np.int64)
    X = normalise(X, split(ids))(X).astype(np.float32)
    devices = [torch.device("cpu")] + ([gpu] if gpu.type == "cuda" else [])
    runs = {}
    for device in devices:
        first, again = timed_training(X, y, device), timed_training(X, y, device)
        runs[device.type] = {**first, "smoke_test": smoke_test(device),
                             "repeat_with_same_seed": {"final_loss": again["final_loss"],
                                                       "difference": round(abs(first["final_loss"] - again["final_loss"]), 6)}}
    report = {"label": LABEL, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "machine": info,
              "gpu_used": gpu.type == "cuda", "why_no_gpu": hardware.why_no_gpu(info),
              "task": f"GRU, {len(X)} synthetic patients, {EPOCHS} epochs, batch {BATCH}", "runs": runs}
    if "cuda" in runs:
        report["cpu_to_gpu_time_ratio"] = round(runs["cpu"]["seconds"] / max(runs["cuda"]["seconds"], 1e-9), 2)
    return report


def markdown(report: dict) -> str:
    m = report["machine"]
    smi = m.get("nvidia_driver") or {}
    lines = [f"# Hardware report ({LABEL})", "", f"Created {report['created']}. Task: {report['task']}.", "",
             "| Item | Value |", "|---|---|",
             f"| CPU | {m['cpu']} ({m['logical_cores']} logical cores) |",
             f"| RAM | {m['ram_total_gb']} GB total, {m['ram_free_gb']} GB free at start |",
             f"| GPU | {smi.get('gpu', 'none visible')} |",
             f"| VRAM | {smi.get('vram_total_mb', '-')} MB |",
             f"| NVIDIA driver | {smi.get('driver_version', '-')} |",
             f"| PyTorch | {m['torch']} (built for CUDA {m['cuda_version']}) |",
             f"| CUDA available | {m['cuda_available']} |", ""]
    if not report["gpu_used"]:
        lines += [f"**No GPU was used: {report['why_no_gpu']}.**", ""]
    lines += ["| Device | Seconds | Peak process RAM (MB) | Peak VRAM (MB) | GPU use mean / max | Smoke test | Repeat difference in loss |",
              "|---|---|---|---|---|---|---|"]
    for name, r in report["runs"].items():
        s = r["nvidia_smi"]
        use = f"{s['gpu_utilisation_mean_pct']}% / {s['gpu_utilisation_max_pct']}%" if s else "-"
        lines.append(f"| {name} | {r['seconds']} | {r['peak_process_memory_mb']} | {r['peak_vram_mb'] or '-'} | {use} | "
                     f"{'passed' if r['smoke_test']['passed'] else 'FAILED'} | {r['repeat_with_same_seed']['difference']} |")
    if "cpu_to_gpu_time_ratio" in report:
        lines += ["", f"CPU time divided by GPU time: {report['cpu_to_gpu_time_ratio']} (below 1 means the CPU was faster)."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("data/synthetic/generated"))
    ap.add_argument("--out", type=Path, default=Path("runs_gpu"))
    ap.add_argument("--require-gpu", action="store_true")
    a = ap.parse_args(argv)
    report = run(a.data, a.require_gpu)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "HARDWARE_REPORT.json").write_text(json.dumps(report, indent=2) + "\n")
    text = markdown(report)
    (a.out / "HARDWARE_REPORT.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
