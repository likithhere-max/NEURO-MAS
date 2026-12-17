"""
Build a medication-response table from treatment dates and repeated measurements, then train with ml.training.labelled.

    python -m ml.training.response exposures.csv readings.csv --metric tremor_rms_ms2 --better lower \
        --min-change 0.1 --out response.csv

exposures.csv : subject, medication, started_on, stopped_on (may be empty)
readings.csv  : subject, metric, value, recorded_at

One row per subject (their first eligible exposure). Outcome 1 = the median of the outcome metric after the start is
better than the median before it by at least --min-change. Features use readings BEFORE the start only.

This predicts who improved while taking a medicine. It does NOT estimate what the medicine caused: there is no
control group, and regression to the mean, disease fluctuation, practice effects and unrecorded changes can all look
like a response. --min-change must come from a clinician for the metric; this code has no default.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from ml.training.labelled import features_from_readings

BASELINE_DAYS, WASH_IN_DAYS, FOLLOW_UP_DAYS, MIN_READINGS = 90, 14, 90, 3
WARNING = ("Outcome is a before/after difference without a control group: it supports prediction research only, "
           "never a claim that the medicine caused the change.")


def build(exposures: pd.DataFrame, readings: pd.DataFrame, *, metric: str, better: str, min_change: float,
          baseline_days: int = BASELINE_DAYS, wash_in_days: int = WASH_IN_DAYS,
          follow_up_days: int = FOLLOW_UP_DAYS, min_readings: int = MIN_READINGS) -> tuple[pd.DataFrame, dict]:
    """(table, report). The report counts every excluded exposure by reason."""
    if better not in ("lower", "higher") or not min_change > 0:
        raise ValueError("better must be 'lower' or 'higher', and min_change must be above 0")
    ex = exposures.copy()
    for col in ("started_on", "stopped_on"):
        ex[col] = pd.to_datetime(ex[col] if col in ex else None, utc=True, errors="coerce")
    rd = readings.copy()
    rd["recorded_at"] = pd.to_datetime(rd["recorded_at"], utc=True)
    rows, excluded, used = [], Counter(), set()
    for e in ex.sort_values(["subject", "started_on"]).itertuples():
        if e.subject in used:
            continue
        if pd.isna(e.started_on):
            excluded["no_start_date"] += 1
            continue
        start = e.started_on
        first, last = start + pd.Timedelta(days=wash_in_days), start + pd.Timedelta(days=follow_up_days)
        if pd.notna(e.stopped_on) and e.stopped_on < first:
            excluded["stopped_before_an_effect_could_be_measured"] += 1
            continue
        if pd.notna(e.stopped_on):
            last = min(last, e.stopped_on)
        window_from = start - pd.Timedelta(days=baseline_days)
        others = ex[(ex.subject == e.subject) & (ex.index != e.Index)]
        changed = (others.started_on.between(window_from, last) | others.stopped_on.between(window_from, last))
        if changed.any():
            excluded["another_medicine_changed_in_the_window"] += 1
            continue
        mine = rd[rd.subject == e.subject]
        outcome = mine[mine.metric == metric]
        before = outcome[(outcome.recorded_at >= window_from) & (outcome.recorded_at < start)].value
        after = outcome[(outcome.recorded_at >= first) & (outcome.recorded_at <= last)].value
        if len(before) < min_readings or len(after) < min_readings:
            excluded["too_few_readings_before_or_after"] += 1
            continue
        change = float(np.median(after) - np.median(before))
        improved = -change if better == "lower" else change
        history = mine[(mine.recorded_at >= window_from) & (mine.recorded_at < start)]
        feats = features_from_readings(history, pd.DataFrame(
            [{"subject": e.subject, "index_date": start, "label": int(improved >= min_change)}])).iloc[0].to_dict()
        ongoing = others[(others.started_on.isna() | (others.started_on < window_from))
                         & (others.stopped_on.isna() | (others.stopped_on > last))]
        feats["other_medicines_unchanged"] = int(len(ongoing))
        feats["medication"] = e.medication               # text: kept for stratifying, never used as a feature
        rows.append(feats)
        used.add(e.subject)
    table = pd.DataFrame(rows)
    report = {"warning": WARNING, "exposures": int(len(ex)), "rows": int(len(table)), "excluded": dict(excluded),
              "positive": int(table["label"].sum()) if len(table) else 0,
              "medications": dict(Counter(table["medication"])) if len(table) else {},
              "settings": {"metric": metric, "better": better, "min_change": min_change, "baseline_days": baseline_days,
                           "wash_in_days": wash_in_days, "follow_up_days": follow_up_days,
                           "min_readings": min_readings}}
    if len(report["medications"]) > 1:
        report["note"] = "Several medicines are pooled. Train one model per medicine unless a clinician says otherwise."
    return table, report


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exposures", type=Path)
    ap.add_argument("readings", type=Path)
    ap.add_argument("--metric", required=True)
    ap.add_argument("--better", required=True, choices=["lower", "higher"])
    ap.add_argument("--min-change", required=True, type=float)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    table, report = build(pd.read_csv(a.exposures), pd.read_csv(a.readings), metric=a.metric, better=a.better,
                          min_change=a.min_change)
    table.to_csv(a.out, index=False)
    a.out.with_suffix(".report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("train: python -m ml.training.labelled", a.out, "--subject subject --label label --time index_date "
          "--task medication_response --data-kind real --out runs/response")


if __name__ == "__main__":
    main()
