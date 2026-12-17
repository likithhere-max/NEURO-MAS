"""
Neural research models on the SYNTHETIC cohorts, on an NVIDIA GPU when there is one (CPU otherwise).

    python -m ml.research.gpu_train                # from backend/, after python -m ml.synthetic.build

Trains a small MLP for the symptom patterns and small GRUs for the symptom course and escalation risk, using the
same patient split as ml/research/train.py, so results sit next to the scikit-learn models. They are comparisons:
the app does not load them. Writes runs_gpu/REPORT.json with the GPU name, VRAM used and every metric.
"""
from __future__ import annotations

import argparse
import copy
import json
import platform
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn

from ml.research import evaluate, hardware
from ml.research.features import profile_matrix
from ml.research.train import LABEL, split

SEED, CHANNELS, WEEKS = 0, ["severity", "sleep_hours", "activity_minutes", "adherence"], 24


class MLP(nn.Module):
    def __init__(self, inputs, outputs):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(inputs, 128), nn.GELU(), nn.Dropout(0.25), nn.Linear(128, 64),
                                 nn.GELU(), nn.Dropout(0.25), nn.Linear(64, outputs))

    def forward(self, x):
        return self.net(x)


class GRU(nn.Module):
    def __init__(self, inputs, outputs):
        super().__init__()
        self.gru = nn.GRU(inputs, 64, num_layers=2, batch_first=True, dropout=0.2)
        self.head = nn.Linear(64, outputs)

    def forward(self, x):
        return self.head(self.gru(x)[0][:, -1])


def train_step(model, loss_fn, x, y, device, scaler, piece: int) -> int:
    """Gradients of the mean loss over one batch, computed `piece` rows at a time. If the GPU runs out of memory the
    piece is halved and the batch redone (gradient accumulation), so the effective batch size does not change.
    Returns the piece size that worked."""
    while True:
        try:
            model.zero_grad(set_to_none=True)
            for i in range(0, len(x), piece):
                xb, yb = x[i:i + piece].to(device), y[i:i + piece].to(device)
                with torch.autocast(device.type, enabled=device.type == "cuda"):
                    loss = loss_fn(model(xb), yb) * (len(xb) / len(x))
                scaler.scale(loss).backward()
            return piece
        except torch.OutOfMemoryError:
            if piece <= 1:
                raise
            xb = yb = loss = None
            hardware.release_gpu_memory()
            piece //= 2
            print(f"GPU out of memory: continuing with {piece} rows at a time", flush=True)


def fit(model, X, y, part, device, *, epochs, batch, folder: Path, lr=2e-3, stop_on=(1, 2)):
    """Early stopping on the `stop_on` patients; the best weights are checkpointed; mixed precision on CUDA."""
    torch.manual_seed(SEED)
    model = model.to(device)
    X, y = torch.as_tensor(X, dtype=torch.float32), torch.as_tensor(y, dtype=torch.long)
    train = np.flatnonzero(part == 0)
    valid = np.flatnonzero(np.isin(part, stop_on))
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-3)
    loss_fn = nn.CrossEntropyLoss()
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")
    best, best_state, stale, piece = float("inf"), None, 0, batch * 2
    rng = np.random.default_rng(SEED)
    for epoch in range(epochs):
        model.train()
        for chunk in np.array_split(rng.permutation(train), max(1, len(train) // batch)):
            piece = train_step(model, loss_fn, X[chunk], y[chunk], device, scaler, piece)
            scaler.step(opt)
            scaler.update()
        value = float(loss_fn(predict_logits(model, X[valid], device), y[valid]))
        if value < best - 1e-4:
            best, best_state, stale = value, copy.deepcopy(model.state_dict()), 0
            torch.save({"state": best_state, "epoch": epoch, "label": LABEL, "data_kind": "synthetic"},
                       folder / "checkpoint.pt")
        else:
            stale += 1
            if stale >= 8:
                break
    model.load_state_dict(best_state)
    return model, epoch + 1


@torch.no_grad()
def predict_logits(model, X, device, batch=2048):
    model.eval()
    return torch.cat([model(X[i:i + batch].to(device)).float().cpu() for i in range(0, len(X), batch)])


def scaled(train_rows, *frames):
    """Median fill and standardise, fitted on training patients only. Adds a 'was missing' column per feature."""
    med = np.nan_to_num(np.nanmedian(train_rows, axis=0))
    filled = np.where(np.isnan(train_rows), med, train_rows)
    mean, std = filled.mean(0), filled.std(0) + 1e-6
    return [np.hstack([(np.where(np.isnan(f), med, f) - mean) / std, np.isnan(f)]).astype(np.float32) for f in frames]


def sequences(frame: pd.DataFrame, channels, end: int = WEEKS - 1):
    """(patients, end+1 weeks, channels + 'week was missing'). Gaps carry the last value forward."""
    ids, seqs = [], []
    for pid, g in frame.groupby("patient_id", sort=False):
        g = g[g["week"] <= end].set_index("week").reindex(range(end + 1))
        missing = g[channels[0]].isna().to_numpy(np.float32)
        values = g[channels].ffill().bfill().fillna(0).to_numpy(np.float32)
        ids.append(pid)
        seqs.append(np.column_stack([values, missing]))
    return np.stack(seqs), np.array(ids)


def normalise(seq, part):
    mean, std = seq[part == 0].mean((0, 1)), seq[part == 0].std((0, 1)) + 1e-6
    return lambda s: (s - mean) / std


def run_task(name, build_model, X, y, part, shifted, device, out, epochs, batch):
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    classes = sorted(set(y.tolist()))
    index = {c: i for i, c in enumerate(classes)}
    yi = np.array([index[v] for v in y])
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    started = time.perf_counter()
    model, epochs_run = fit(build_model(X.shape[-1], len(classes)), X, yi, part, device, epochs=epochs, batch=batch,
                            folder=folder)
    seconds = time.perf_counter() - started
    result = {"training_seconds": round(seconds, 1), "epochs_run": epochs_run,
              "peak_process_memory_mb": hardware.peak_process_memory_mb(),
              "peak_vram_mb": round(torch.cuda.max_memory_allocated() / 1024 ** 2, 1) if device.type == "cuda" else None,
              "split": {k: int((part == i).sum()) for i, k in enumerate(("train", "selection", "calibration", "test"))},
              "evaluation": {}}
    for key, (Xs, ys) in {"test": (X[part == 3], y[part == 3]), "shifted": shifted}.items():
        proba = torch.softmax(predict_logits(model, torch.as_tensor(Xs), device), 1).numpy()
        result["evaluation"][key] = evaluate.report(ys, proba, classes)
    t = result["evaluation"]["test"]
    print(f"{name:34} accuracy={t['accuracy']:.3f} macro_f1={t['macro_f1']:.3f} auc={t['roc_auc_ovr_macro']:.3f} "
          f"{result['training_seconds']}s peak_vram_mb={result['peak_vram_mb']}")
    del model
    hardware.release_gpu_memory()
    return result


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("data/synthetic/generated"))
    ap.add_argument("--out", type=Path, default=Path("runs_gpu"))
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--batch", type=int, default=256, help="lower this if the GPU runs out of memory")
    ap.add_argument("--require-gpu", action="store_true")
    a = ap.parse_args(argv)
    hardware.seed_everything(SEED)
    device = hardware.select_device(require_gpu=a.require_gpu)
    info = hardware.describe(device)
    print("hardware:", info)
    load = lambda n: pd.read_csv(a.data / f"{n}.csv.gz")
    a.out.mkdir(parents=True, exist_ok=True)
    tasks = {}

    d, s = load("symptom_scenarios"), load("symptom_scenarios_shifted")
    part = split(d["patient_id"])
    Xd = profile_matrix(d).to_numpy()
    X, Xs = scaled(Xd[part == 0], Xd, profile_matrix(s).to_numpy())
    tasks["symptom_pattern_mlp"] = run_task("symptom_pattern_mlp", MLP, X, d["label_pattern"].to_numpy(), part,
                                            (Xs, s["label_pattern"].to_numpy()), device, a.out, a.epochs, a.batch)

    long, shift = load("longitudinal"), load("longitudinal_shifted")
    for suffix, channels in (("severity_only", CHANNELS[:1]), ("all_channels", CHANNELS)):
        for name, end in (("course", WEEKS - 1), ("escalation", 13)):
            seq, ids = sequences(long, channels, end)
            sseq, sids = sequences(shift, channels, end)
            frames = [(long, ids), (shift, sids)]
            labels = []
            for frame, order in frames:
                first = frame.groupby("patient_id", sort=False).first().loc[order]
                if name == "course":
                    labels.append((first["course"].to_numpy(), np.ones(len(order), bool)))
                else:      # does an escalation start in weeks end+1..end+4? drop those already started
                    start = first["escalation_week"].to_numpy()
                    keep = ~((start >= 0) & (start <= end))
                    labels.append((((start > end) & (start <= end + 4)).astype(int), keep))
            (y, keep), (ys, skeep) = labels
            seq, ids, y, sseq, ys = seq[keep], ids[keep], y[keep], sseq[skeep], ys[skeep]
            part = split(ids)
            norm = normalise(seq, part)
            key = f"{name}_gru_{suffix}"
            tasks[key] = run_task(key, GRU, norm(seq), y, part, (norm(sseq), ys), device, a.out, a.epochs, a.batch)

    report = {"label": LABEL, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "hardware": info,
              "note": "Synthetic data only. Comparisons with the scikit-learn models; the app does not load these.",
              "tasks": tasks}
    (a.out / "REPORT.json").write_text(json.dumps(report, indent=2))
    print("written:", a.out / "REPORT.json")


if __name__ == "__main__":
    main()
