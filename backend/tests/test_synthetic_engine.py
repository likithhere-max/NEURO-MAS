"""The SYNTHETIC data generator: reproducible, internally consistent, noisy on purpose, and free of leakage."""
import json

import numpy as np
import pandas as pd
import pytest

from ml.research import train
from ml.research.features import MIN_SERIES, risk_features, series_features
from ml.synthetic import build, engine
from ml.synthetic.spec import NON_NEUROLOGICAL, PATTERN_NAMES, SYMPTOM_NAMES, SYMPTOMS, TRAJECTORIES


def test_same_seed_same_patients_whatever_the_cohort_size():
    a, b = engine.cohort(engine.DEV, 200), engine.cohort(engine.DEV, 50)
    pd.testing.assert_frame_equal(a.head(50), b)
    pd.testing.assert_frame_equal(engine.timeline(engine.DEV, 7), engine.timeline(engine.DEV, 7))
    assert engine.medication_course(engine.DEV, 3) == engine.medication_course(engine.DEV, 3)


def test_held_out_cohort_shares_no_patient_and_is_harder():
    dev, other = engine.cohort(engine.DEV, 800), engine.cohort(engine.SHIFTED, 800)
    assert not set(dev.patient_id) & set(other.patient_id)
    assert other[SYMPTOM_NAMES].isna().mean().mean() > dev[SYMPTOM_NAMES].isna().mean().mean()
    assert other.ambiguous.mean() > dev.ambiguous.mean()


def test_values_labels_missingness_and_balance():
    d = engine.cohort(engine.DEV, 3000)
    assert set(d.label_pattern) == set(PATTERN_NAMES) and set(NON_NEUROLOGICAL) <= set(d.label_pattern)
    assert d.label_pattern.value_counts(normalize=True).min() > 0.06
    for s in SYMPTOM_NAMES:
        assert set(d[s].dropna().unique()) <= {0.0, 1.0}
        assert d[s].isna().any()
    assert d.age.between(18, 95).all() and d.severity.dropna().between(0, 10).all()
    assert (d.history_inconsistent == 1).any() and (d.label_secondary != "").any()
    # overlap on purpose: no symptom belongs to a single pattern
    for s in SYMPTOM_NAMES:
        assert d.loc[d[s] == 1, "label_pattern"].nunique() > 1, s


def test_description_never_states_a_symptom_the_record_does_not_have():
    cfg = engine.Config("t", seed=5, phrase_index=0)
    for _, row in engine.cohort(cfg, 100).iterrows():
        said = row.text.split("No ")[0]
        for s in SYMPTOM_NAMES:
            if row[s] != 1:
                assert SYMPTOMS[s][0] not in said, (s, row.text)


def test_timelines_have_gaps_courses_and_events():
    t = engine.timelines(engine.DEV, 150)
    assert set(t.course) == set(TRAJECTORIES) and t.change_event.sum() > 0
    assert len(t) < 150 * 24 and t.severity.between(0, 10).all()
    assert (t.groupby("patient_id").week.apply(lambda w: w.is_monotonic_increasing)).all()


def test_split_is_by_patient_and_windows_never_see_the_future():
    ids = ["a", "b", "c"] * 4
    part = train.split(ids)
    assert len({(i, p) for i, p in zip(ids, part)}) == 3
    share = np.bincount(train.split([f"p{i}" for i in range(5000)]), minlength=4) / 5000
    assert np.allclose(share, [0.60, 0.15, 0.10, 0.15], atol=0.025)

    frame = engine.timeline(engine.DEV, 2)
    frame["course"], frame["escalation_week"] = "stable", -1
    before = train._windows(frame, lambda *a: 0, [11], context=True)[0]
    frame.loc[frame.week > 11, ["severity", "sleep_hours", "adherence", "activity_minutes"]] = 9.0
    pd.testing.assert_frame_equal(before, train._windows(frame, lambda *a: 0, [11], context=True)[0])


def test_series_features_abstain_and_ignore_units():
    weeks = list(range(12))
    values = [3, 3.2, 2.9, 3.1, 3.0, 3.3, 3.2, 3.1, 3.4, 3.6, 5.0, 6.1]
    assert series_features(weeks[: MIN_SERIES - 1], values[: MIN_SERIES - 1]) is None
    a, b = series_features(weeks, values), series_features(weeks, [v * 40 for v in values])
    assert a == pytest.approx(b)
    assert risk_features(weeks, values, {}) is None          # other signals missing: no risk estimate


def test_manifest_describes_every_file(tmp_path):
    manifest = build.build(tmp_path, scale=0.02)
    assert manifest["label"].startswith("SYNTHETIC") and manifest["known_limitations"]
    for e in manifest["datasets"]:
        assert e["data_kind"] == "synthetic" and e["seed"] and e["observations"] >= e["synthetic_patients"] > 0
        assert (tmp_path / e["file"]).exists()
    again = build.build(tmp_path / "again", scale=0.02)
    assert [e["sha256"] for e in again["datasets"]] == [e["sha256"] for e in manifest["datasets"]]
    assert json.loads((tmp_path / "MANIFEST.json").read_text()) == manifest
