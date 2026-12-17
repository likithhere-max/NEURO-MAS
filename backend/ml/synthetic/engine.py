"""
Reproducible SYNTHETIC patient generator.

Each patient is drawn from a simulated pattern (ml/synthetic/spec.py), then distorted the way real records are:
some symptoms never asked (unknown), some explicitly denied, unrelated complaints added, severities misreported,
two patterns mixed, histories that contradict themselves. The pattern is a SIMULATED label, not a diagnosis.

Each patient has an own random stream (seed, patient number), so the same seed gives the same patient whatever the
cohort size, and two cohorts with different seeds share no patient.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

from ml.synthetic.spec import HISTORY, PATTERN_NAMES, PATTERNS, SYMPTOM_NAMES, SYMPTOMS, TRAJECTORIES


@dataclass(frozen=True)
class Config:
    name: str
    seed: int
    unasked: float = 0.22       # chance a symptom was never asked about -> unknown
    under_report: float = 0.10  # a present symptom recorded as absent
    spurious: float = 0.035     # an unrelated symptom reported
    mixed: float = 0.12         # a second pattern is also active
    inconsistent: float = 0.04  # history contradicts itself
    age_shift: float = 0.0
    phrase_index: int | None = None   # None: any phrasing
    severity_noise: float = 1.2


DEV = Config("dev", seed=20261213)
# Held-out evaluation: another seed AND a deliberately different world (more gaps, noise and overlap, older).
SHIFTED = Config("shifted", seed=918273, unasked=0.32, under_report=0.16, spurious=0.06, mixed=0.18,
                 inconsistent=0.07, age_shift=4.0, severity_noise=1.8)
# Untouched test cohorts: same rules as DEV, another seed. Nothing is fitted, selected or thresholded on them.
FROZEN = Config("frozen", seed=55440171)
# Cohorts for the second quality sprint. SEALED scores a model chosen on DEV once.
SEALED = Config("sealed", seed=70112533)
IN_DISTRIBUTION = ("dev", "frozen", "sealed")


def _rng(cfg: Config, stream: int, i: int) -> np.random.Generator:
    return np.random.default_rng([cfg.seed, stream, i])


def _duration_phrase(weeks: float) -> str:
    if weeks < 2:
        return "a few days"
    return f"{int(round(weeks))} weeks" if weeks < 10 else f"{int(round(weeks / 4.35))} months"


def patient(cfg: Config, i: int) -> dict:
    r = _rng(cfg, 1, i)
    primary = PATTERN_NAMES[int(r.integers(len(PATTERN_NAMES)))]
    second = None
    if r.random() < cfg.mixed:
        second = str(r.choice([p for p in PATTERN_NAMES if p != primary]))
    age_mu, age_sd, p_sudden, dur_mu, probs = PATTERNS[primary]
    probs = dict(probs)
    if second:
        for k, v in PATTERNS[second][4].items():
            probs[k] = max(probs.get(k, 0.0), 0.6 * v)
    age = int(np.clip(r.normal(age_mu + cfg.age_shift, age_sd), 18, 95))
    history = {h: int(r.random() < 0.08) for h in HISTORY}
    history["diabetes"] |= int(primary == "peripheral_sensory" and r.random() < 0.4)
    history["thyroid_disorder"] |= int(primary == "general_medical" and r.random() < 0.3)
    history["anaemia"] |= int(primary == "general_medical" and r.random() < 0.3)
    history["prior_migraine"] |= int(primary == "episodic_headache" and r.random() < 0.55)
    history["family_tremor"] |= int(primary == "action_tremor" and r.random() < 0.45)

    truth = {s: r.random() < probs.get(s, 0.0) or r.random() < cfg.spurious for s in SYMPTOM_NAMES}
    if not any(truth.values()):
        truth[max(probs, key=probs.get)] = True
    recorded: dict[str, float] = {}
    for s in SYMPTOM_NAMES:
        # unmentioned symptoms are asked less often than the ones the person complains about
        if r.random() < (cfg.unasked * (0.4 if truth[s] else 1.3)):
            recorded[s] = np.nan
        else:
            recorded[s] = float(truth[s] and r.random() >= cfg.under_report)

    sudden = float(r.random() < p_sudden)
    weeks = float(np.clip(r.lognormal(np.log(dur_mu), 0.9), 0.3, 520))
    base_sev = float(np.clip(r.normal(2.5 if primary == "ordinary_variation" else 5.0, 1.8), 1, 9))
    severity = float(np.clip(round(base_sev + r.normal(0, cfg.severity_noise)), 0, 10))
    sleep = float(np.clip(r.normal(5.4 if recorded.get("sleep_problem") == 1 else 7.0, 0.9), 2, 11))
    activity = float(np.clip(r.normal(32 - 2.2 * base_sev, 9), 0, 90))
    function_limit = float(np.clip(round((base_sev - 2) / 2 + r.normal(0, 0.8)), 0, 4))
    on_meds = int(r.random() < (0.9 if primary == "medication_side_effect" else 0.35))
    adherence = float(np.clip(r.beta(8, 2), 0, 1)) if on_meds else np.nan
    recent_med_change = int(on_meds and r.random() < (0.65 if primary == "medication_side_effect" else 0.08))
    inconsistent = int(r.random() < cfg.inconsistent)
    if inconsistent:     # e.g. "it started suddenly" together with "for about two years"
        sudden, weeks = 1.0, max(weeks, 100.0)

    def maybe(v, p=cfg.unasked / 2):
        return np.nan if r.random() < p else v

    row = {"patient_id": f"SYN-{cfg.name}-{i:06d}", "age": age, "sex": "female" if r.random() < 0.52 else "male",
           **recorded, **{f"hx_{k}": float(v) for k, v in history.items()},
           "sudden_onset": maybe(sudden), "duration_weeks": maybe(round(weeks, 1)), "severity": maybe(severity),
           "sleep_hours": maybe(round(sleep, 1), cfg.unasked), "activity_minutes": maybe(round(activity), cfg.unasked),
           "function_limitation": maybe(function_limit), "on_medication": float(on_meds),
           "adherence": adherence if np.isnan(adherence) else round(adherence, 2),
           "recent_medication_change": float(recent_med_change), "history_inconsistent": float(inconsistent),
           "label_pattern": primary, "label_secondary": second or "", "ambiguous": int(second is not None)}
    row["text"] = describe(cfg, i, row)
    return row


def describe(cfg: Config, i: int, row: dict) -> str:
    """A short first-person description that agrees with the structured record (for testing text extraction)."""
    r = _rng(cfg, 2, i)
    pick = lambda s: SYMPTOMS[s][cfg.phrase_index if cfg.phrase_index is not None else int(r.integers(len(SYMPTOMS[s])))]
    said = [pick(s) for s in SYMPTOM_NAMES if row[s] == 1]
    denied = [s for s in SYMPTOM_NAMES if row[s] == 0]
    parts = []
    if said:
        parts.append(str(r.choice(["I have been having ", "Lately I notice ", "I am dealing with "])) + ", ".join(said))
    if not np.isnan(row["duration_weeks"]):
        parts.append(f"It has been going on for {_duration_phrase(row['duration_weeks'])}")
    if denied and r.random() < 0.5:
        parts.append("No " + pick(str(r.choice(denied))))
    return ". ".join(parts) + "." if parts else "I am not feeling quite right."


def cohort(cfg: Config, n: int, start: int = 0) -> pd.DataFrame:
    return pd.DataFrame([patient(cfg, i) for i in range(start, start + n)])


# ---------------------------------------------------------------- longitudinal -----------------------------------
def timeline(cfg: Config, i: int, weeks: int = 24) -> pd.DataFrame:
    """Weekly observations of one patient: severity, sleep, activity, adherence, with gaps and occasional events."""
    r = _rng(cfg, 3, i)
    course = TRAJECTORIES[int(r.integers(len(TRAJECTORIES)))]
    base = float(np.clip(r.normal(4.2, 1.3), 1.5, 7))
    slope = {"stable": r.normal(0, 0.012), "improving": -abs(r.normal(0.11, 0.05)),
             "worsening": abs(r.normal(0.11, 0.05)), "fluctuating": r.normal(0, 0.02)}[course]
    amp = r.uniform(0.9, 1.9) if course == "fluctuating" else r.uniform(0.0, 0.25)
    period, phase = r.uniform(5, 10), r.uniform(0, 2 * np.pi)
    noise = r.uniform(0.25, 0.6) * (1.0 if cfg.name in IN_DISTRIBUTION else 1.4)
    adherence0 = float(np.clip(r.beta(9, 2), 0.3, 1))

    # An escalation episode: a slow build-up (lower adherence and sleep, slight rise), then a step up.
    escalates = r.random() < 0.28
    start = int(r.integers(9, weeks - 3)) if escalates else None
    jump = r.uniform(1.8, 3.5)
    spike = int(r.integers(7, weeks)) if r.random() < 0.15 else None   # one-off bad week, not an escalation

    rows, ar = [], 0.0
    for w in range(weeks):
        ar = 0.45 * ar + r.normal(0, noise)
        build = 0.0 if start is None else float(np.clip((w - (start - 5)) / 5, 0, 1))
        adherence = float(np.clip(adherence0 - 0.28 * build * (w < start + 4 if start else 0) + r.normal(0, .07), 0, 1))
        sev = base + slope * w + amp * np.sin(2 * np.pi * w / period + phase) + ar + 0.9 * build
        event = 0
        if start is not None and start <= w < start + 4:
            sev += jump
            event = int(w == start)
        if spike == w:
            sev += r.uniform(2.0, 3.5)
            event = 1
        sev = float(np.clip(sev, 0, 10))
        rows.append({"patient_id": f"SYN-{cfg.name}-L{i:05d}", "week": w, "severity": round(sev, 2),
                     "sleep_hours": round(float(np.clip(7.3 - 0.22 * sev - 0.5 * build + r.normal(0, .5), 2, 11)), 1),
                     "activity_minutes": round(float(np.clip(38 - 3.2 * sev + r.normal(0, 6), 0, 90))),
                     "adherence": round(adherence, 2), "course": course, "change_event": event,
                     "escalation_week": -1 if start is None else start})
    frame = pd.DataFrame(rows)
    p_miss = (0.08 if cfg.name in IN_DISTRIBUTION else 0.16) + 0.012 * frame["severity"]     # sicker weeks are missed more
    keep = (r.random(weeks) > p_miss.to_numpy()) | (frame["week"] < 2) | (frame["change_event"] == 1)
    return frame[keep].reset_index(drop=True)


def timelines(cfg: Config, n: int, weeks: int = 24) -> pd.DataFrame:
    return pd.concat([timeline(cfg, i, weeks) for i in range(n)], ignore_index=True)


# ---------------------------------------------------------------- medication response ----------------------------
RESPONSES = ("improved", "no_clear_change", "worsened")


def medication_course(cfg: Config, i: int) -> dict:
    """4 baseline weeks, a simulated medicine from week 4, outcome at week 16. NOT evidence about any medicine."""
    r = _rng(cfg, 4, i)
    age = int(np.clip(r.normal(58, 14), 18, 92))
    base = float(np.clip(r.normal(5.5, 1.4), 2, 9))
    adherence = float(np.clip(r.beta(5, 2), 0.05, 1))
    sensitivity = r.normal(0.55, 0.45) - 0.004 * (age - 58)
    drift = r.normal(0.02, 0.05)
    noise = 0.55 if cfg.name in IN_DISTRIBUTION else 0.8
    sev = [base + drift * w - (2.6 * sensitivity * adherence * min(1, (w - 3) / 6) if w >= 4 else 0)
           + r.normal(0, noise) for w in range(17)]
    sev = np.clip(sev, 0, 10)
    before, early, late = sev[:4].mean(), sev[6:10].mean(), sev[14:17].mean()
    change = late - before
    return {"patient_id": f"SYN-{cfg.name}-M{i:05d}", "age": age, "baseline_severity": round(float(before), 2),
            "baseline_variability": round(float(sev[:4].std()), 2), "early_severity": round(float(early), 2),
            "early_change": round(float(early - before), 2),
            "adherence_first_8_weeks": round(float(np.clip(adherence + r.normal(0, 0.08), 0, 1)), 2),
            "label_response": RESPONSES[0] if change <= -1 else RESPONSES[2] if change >= 1 else RESPONSES[1]}


def medication_courses(cfg: Config, n: int) -> pd.DataFrame:
    return pd.DataFrame([medication_course(cfg, i) for i in range(n)])


def describe_config(cfg: Config) -> dict:
    return asdict(cfg)
