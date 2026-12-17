"""
Monitoring views on top of app/ml/longitudinal.py: chart series, a short-range deterioration projection,
multivariate anomaly detection (Isolation Forest) and a before/after medication-response comparison.

All results describe ONE patient's own data. None is a diagnosis, and every method abstains when the data cannot
support it. Thresholds are provisional engineering defaults, not clinically validated.
"""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

from app.core.metric_semantics import classify_change, metric_polarity
from app.ml.longitudinal import _to_days, analyze_series, clean_series

FORECAST_MIN_N = 8
FORECAST_MIN_SPAN_DAYS = 14
FOREST_MIN_ROWS = 20
FOREST_MIN_FEATURES = 2
RESPONSE_MIN_N = 3
STALE_FACTOR = 3          # overdue once the silence is this many times the usual gap ...
STALE_MIN_DAYS = 14       # ... and at least this long


def recency(t: np.ndarray, today: float | None = None) -> dict:
    """Missing data: has this measurement stopped arriving?"""
    if len(t) == 0:
        return {"days_since_last": None, "usual_gap_days": None, "overdue": False}
    today = datetime.now(timezone.utc).timestamp() / 86400.0 if today is None else today
    since = max(0.0, float(today - t[-1]))
    gap = float(np.median(np.diff(t))) if len(t) > 2 else None
    return {"days_since_last": int(since), "usual_gap_days": None if gap is None else round(gap, 1),
            "overdue": gap is not None and since >= max(STALE_MIN_DAYS, STALE_FACTOR * gap)}


def clinical_meaning(metric: str, baseline: float | None, latest: float | None) -> str:
    """A statistical signal is not clinical deterioration. Only a clinician-approved threshold
    (METRIC_MCID_PATH) can say a change matters; without one the answer is 'not_established'."""
    if baseline is None or latest is None:
        return "not_established"
    change = classify_change(metric, baseline, latest)
    if change["threshold_basis"] != "clinician_approved_mcid":
        return "not_established"
    return {"deteriorating": "meaningful_worsening", "improving": "meaningful_improvement"}.get(
        change["classification"], "below_approved_threshold")


def _iso(day: float) -> str:
    return datetime.fromtimestamp(day * 86400.0, tz=timezone.utc).isoformat()


def forecast(t: np.ndarray, y: np.ndarray, horizon_days: int = 30) -> dict:
    """Theil-Sen line extrapolated `horizon_days`, with an empirical 90% residual band. Abstains on short series and
    never projects further than the observed span."""
    from scipy.stats import theilslopes
    n = len(y)
    span = float(t[-1] - t[0]) if n else 0.0
    if n < FORECAST_MIN_N or span < FORECAST_MIN_SPAN_DAYS:
        return {"status": "abstained",
                "reason": f"need >= {FORECAST_MIN_N} readings spanning >= {FORECAST_MIN_SPAN_DAYS} days (have {n}, {span:.0f} days)"}
    horizon = min(float(horizon_days), span)
    slope, intercept, _, _ = theilslopes(y, t)
    resid = y - (intercept + slope * t)
    lo_q, hi_q = np.quantile(resid, [0.05, 0.95])
    end = float(t[-1] + horizon)
    mid = float(intercept + slope * end)
    return {"status": "projected", "at": _iso(end), "horizon_days": horizon, "value": mid,
            "low": mid + float(lo_q), "high": mid + float(hi_q),
            "note": "straight-line continuation of past readings, not a prediction of disease course"}


def backtest(t: np.ndarray, y: np.ndarray, horizon_days: int = 30) -> dict:
    """Rolling-origin check of the forecast on this patient's own past: predict each later reading from the ones
    before it, and compare with simply assuming 'no change'."""
    line, same = [], []
    for i in range(FORECAST_MIN_N, len(y)):
        past_t, past_y = t[:i], y[:i]
        if past_t[-1] - past_t[0] < FORECAST_MIN_SPAN_DAYS or not 0 < t[i] - past_t[-1] <= horizon_days:
            continue
        from scipy.stats import theilslopes
        slope, intercept, _, _ = theilslopes(past_y, past_t)
        line.append(abs(y[i] - (intercept + slope * t[i])))
        same.append(abs(y[i] - past_y[-1]))
    if len(line) < 3:
        return {"status": "abstained", "reason": "not enough later readings to check the forecast"}
    mae_line, mae_same = float(np.mean(line)), float(np.mean(same))
    return {"status": "assessed", "checks": len(line), "mean_error": mae_line, "mean_error_no_change": mae_same,
            "better_than_no_change": mae_line < mae_same}


def series_view(metric: str, times: list, values: list) -> dict:
    t, y, _ = clean_series(times, values)
    report = analyze_series(metric, times, values)
    ts = report.statistics.get("theil_sen", {}) if report.statistics else {}
    line = None
    if ts.get("status") == "assessed":
        line = [{"at": _iso(t[i]), "value": ts["intercept"] + ts["slope_per_day"] * float(t[i])} for i in (0, -1)]
    pol = metric_polarity(metric)
    return {
        "metric": metric, "polarity": pol,
        "points": [{"at": _iso(a), "value": float(b)} for a, b in zip(t, y)],
        "baseline": report.baseline.get("location_median"),
        "trend_line": line,
        "signals": report.signals,
        "change_points": [s["index"] for s in report.signals if s["kind"] == "level_shift"],
        "deteriorating": any(s.get("adverse") for s in report.signals),
        "forecast": forecast(t, y),
        "forecast_check": backtest(t, y),
        "warnings": report.data_quality_warnings,
        "recency": recency(t),
        "clinical_meaning": clinical_meaning(metric, report.baseline.get("location_median"),
                                             float(y[-1]) if len(y) else None),
    }


def multivariate_anomaly(series: dict[str, tuple[list, list]]) -> dict:
    """Isolation Forest over days on which several metrics were measured together. It is fitted on all EARLIER days
    and asked about the latest one, so the latest day cannot mask itself."""
    from sklearn.ensemble import IsolationForest

    by_day: dict[int, dict[str, list[float]]] = {}
    for metric, (times, values) in series.items():
        t, y, _ = clean_series(times, values)
        for d, v in zip(t, y):
            by_day.setdefault(int(d), {}).setdefault(metric, []).append(float(v))

    # Greedy choice: add metrics (most measured first) while enough complete days remain.
    counts = sorted(series, key=lambda m: -sum(m in r for r in by_day.values()))
    feats: list[str] = []
    days = sorted(by_day)
    for m in counts:
        keep = [d for d in days if all(f in by_day[d] for f in feats + [m])]
        if len(keep) >= FOREST_MIN_ROWS:
            feats.append(m)
            days = keep
    if len(feats) < FOREST_MIN_FEATURES:
        return {"status": "abstained",
                "reason": f"need >= {FOREST_MIN_FEATURES} metrics measured together on >= {FOREST_MIN_ROWS} days"}

    X = np.array([[float(np.median(by_day[d][f])) for f in feats] for d in days])
    history, latest = X[:-1], X[-1:]
    med = np.median(history, axis=0)
    scale = np.median(np.abs(history - med), axis=0) * 1.4826
    sd = history.std(axis=0)
    scale = np.where(scale > 0, scale, np.where(sd > 0, sd, 1.0))
    model = IsolationForest(n_estimators=300, random_state=0).fit(history)
    past = model.score_samples(history)
    score = float(model.score_samples(latest)[0])
    threshold = float(np.quantile(past, 0.02))   # flag only if stranger than 98% of the patient's own past days
    z = (latest[0] - med) / scale
    return {"status": "assessed", "features": feats, "days_used": len(days), "latest_day": _iso(days[-1])[:10],
            "is_unusual": bool(score < threshold), "score": score, "threshold": threshold,
            "contributions": sorted(({"metric": f, "robust_z": float(v)} for f, v in zip(feats, z)),
                                    key=lambda c: -abs(c["robust_z"])),
            "note": "unusual combination for this patient; not a diagnosis"}


def medication_response(metric: str, times: list, values: list, start: str, seed: int = 0) -> dict:
    """Readings before vs on/after `start`. Observational: it cannot show that the medicine caused a change."""
    from scipy.stats import mannwhitneyu

    t, y, _ = clean_series(times, values)
    cut = float(np.floor(_to_days(start)))
    before, after = y[t < cut], y[t >= cut]
    base = {"metric": metric, "start_date": start, "n_before": int(len(before)), "n_after": int(len(after))}
    if len(before) < RESPONSE_MIN_N or len(after) < RESPONSE_MIN_N:
        return {**base, "status": "abstained", "reason": f"need >= {RESPONSE_MIN_N} readings on each side of the start date"}
    rng = np.random.default_rng(seed)
    boots = (np.median(rng.choice(after, (4000, len(after))), axis=1)
             - np.median(rng.choice(before, (4000, len(before))), axis=1))
    diff = float(np.median(after) - np.median(before))
    lo, hi = (float(x) for x in np.quantile(boots, [0.025, 0.975]))
    p = float(mannwhitneyu(before, after, alternative="two-sided").pvalue)
    pol = metric_polarity(metric)
    if lo <= 0 <= hi or p >= 0.05:
        direction = "no_clear_change"
    elif pol == "unknown":
        direction = "changed"
    else:
        direction = "worse" if (diff > 0) == (pol == "higher_worse") else "better"
    return {**base, "status": "assessed", "median_before": float(np.median(before)), "median_after": float(np.median(after)),
            "difference": diff, "ci95": [lo, hi], "p_value": p, "direction": direction,
            "limitations": ["Before/after comparison without a control: time, other medicines, practice effects and "
                            "measurement changes can all explain a difference.",
                            "Do not start, stop or change a medicine based on this."]}
