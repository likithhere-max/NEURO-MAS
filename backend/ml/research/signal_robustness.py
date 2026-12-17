"""
What happens to the four sensor pipelines when a recording is worse than usual. SYNTHETIC recordings measured with
the app's own extractors. Damage to a waveform is not a neurological condition.

    python -m ml.research.signal_robustness

For each condition: how often the extractor measures at all, how far each feature moves on the same recording, and
how the served research model does when it answers. Conditions marked "should be refused" are recordings the app
must not turn into numbers.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.services import synthetic_research
from ml.synthetic import signals as G

N = 300
SEED = 80443217                     # a seed no dataset uses
OUT = Path(__file__).resolve().parents[1] / "research_artifacts" / "signal_robustness.json"


def _noise(level):
    def f(t, a):
        return t, a + np.random.default_rng(1).normal(0, level, a.shape)
    return f


def _drop(share):
    def f(t, a):
        keep = np.random.default_rng(2).random(len(t)) > share
        return t[keep], a[keep]
    return f


def _sound(change):
    def f(x, fs):
        return change(x, fs, np.random.default_rng(3))
    return f


def _lift(points):
    n = len(points)
    return (np.delete(points, np.s_[n // 2:n // 2 + n // 8], axis=0),)


MOTION = {
    "clean": (lambda t, a: (t, a), False),
    "sensor noise": (_noise(0.08), False),
    "strong sensor noise": (_noise(0.3), False),
    "10% of samples lost": (_drop(0.10), False),
    "half the sampling rate": (lambda t, a: (t[::2], a[::2]), False),
    "readings in g, not m/s^2": (lambda t, a: (t, a / 9.81), True),
    "gravity already removed": (lambda t, a: (t, a - [0, 0, 9.81]), True),
    "sensor stuck": (lambda t, a: (t, np.tile(a[0], (len(t), 1))), True),
    "sensor at its limit": (lambda t, a: (t, np.clip((a - [0, 0, 9.81]) * 400 + [0, 0, 9.81], -19.6, 19.6)), True),
}
CONDITIONS = {
    "tremor": MOTION,
    "gait": MOTION,
    "voice": {
        "clean": (_sound(lambda x, fs, r: (x, fs)), False),
        "quiet room noise": (_sound(lambda x, fs, r: (x + r.normal(0, 0.02, len(x)), fs)), False),
        "loud background noise": (_sound(lambda x, fs, r: (x + r.normal(0, 0.12, len(x)), fs)), True),
        "microphone far away": (_sound(lambda x, fs, r: (x * 0.15, fs)), False),
        "8 kHz recording": (_sound(lambda x, fs, r: (x[::2], fs // 2)), False),
        "too loud (clipped)": (_sound(lambda x, fs, r: (np.clip(x * 4, -1, 1), fs)), True),
        "silence": (_sound(lambda x, fs, r: (x * 0, fs)), True),
        "noise only": (_sound(lambda x, fs, r: (r.normal(0, 0.1, len(x)), fs)), True),
    },
    "spiral": {
        "clean": (lambda p: (p,), False),
        "finger jitter": (lambda p: (p + np.c_[np.random.default_rng(4).normal(0, 1.5, (len(p), 2)), np.zeros(len(p))],), False),
        "40% of points lost": (lambda p: (p[np.random.default_rng(5).random(len(p)) > 0.4],), False),
        "coarse timestamps": (lambda p: (np.c_[p[:, :2], np.round(p[:, 2] * 60) / 60],), False),
        "finger lifted": (_lift, True),
    },
}


def measure(modality: str, i: int, condition: str) -> tuple[bool, dict | None]:
    r = np.random.default_rng([SEED, 5, list(G.GENERATORS).index(modality), i])
    altered = bool(r.random() < 0.5)
    return altered, G.GENERATORS[modality](r, altered, CONDITIONS[modality][condition][0])


def run(n: int = N) -> dict:
    report: dict = {"label": "SYNTHETIC / RESEARCH", "recordings_per_condition": n, "seed": SEED, "modalities": {}}
    for modality, conditions in CONDITIONS.items():
        bundle, _, reason = synthetic_research.load(f"signal_{modality}")
        features = G.MODALITY_FEATURES[modality]
        clean = [measure(modality, i, "clean") for i in range(n)]
        rows = {}
        for name, (_, refuse) in conditions.items():
            got = clean if name == "clean" else [measure(modality, i, name) for i in range(n)]
            measured = [(i, a, m) for i, (a, m) in enumerate(got) if m is not None]
            row = {"should_be_refused": refuse, "measured_share": len(measured) / n}
            if measured and not refuse:
                row["median_relative_change"] = {
                    f: round(float(np.median([abs(m.get(f) - clean[i][1].get(f)) / (abs(clean[i][1].get(f)) + 1e-9)
                                              for i, _, m in measured if clean[i][1] and m.get(f) is not None
                                              and clean[i][1].get(f) is not None] or [np.nan])), 3)
                    for f in features}
                if bundle is not None:
                    values = [{f: m.get(f) for f in features} for _, _, m in measured]
                    p = synthetic_research._proba(bundle, values)
                    familiar = np.array([not synthetic_research.unfamiliar(bundle, v) for v in values])
                    answered = (p.max(1) >= bundle["threshold"]) & familiar
                    truth = np.array([int(a) for _, a, _ in measured])
                    right = np.asarray(bundle["classes"])[p.argmax(1)] == truth
                    row["model"] = {"answered_share_of_all": float(answered.sum() / n),
                                    "refused_as_unfamiliar_share": float((~familiar).mean()),
                                    "accuracy_when_answered": float(right[answered].mean()) if answered.any() else None}
            rows[name] = row
        report["modalities"][modality] = rows
    return report


if __name__ == "__main__":
    result = run()
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    for modality, rows in result["modalities"].items():
        for name, r in rows.items():
            m = r.get("model", {})
            print(f"{modality:7} {name:28} measured {r['measured_share']:.2f}{' SHOULD REFUSE' if r['should_be_refused'] else ''}"
                  + (f"  answered {m['answered_share_of_all']:.2f} acc {m['accuracy_when_answered']}" if m else "")
                  + (f"  moved {r['median_relative_change']}" if "median_relative_change" in r and name != 'clean' else ""))
