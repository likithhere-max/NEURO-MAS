"""SYNTHETIC files in the published layouts. They test the parsing and refusal rules, not any model quality."""
import json

import numpy as np
import pandas as pd
import pytest

from ml.training import datasets as D
from ml.validation.data import DatasetVerificationError

rng = np.random.default_rng(0)


def _gait(folder, counts=D.GAIT_SUBJECTS):
    for group, n in counts.items():
        for i in range(1, n + 1):
            shift = {"control": 0.0, "als": 0.3, "hunt": 0.6, "park": 0.9}[group]
            series = np.c_[np.arange(20.0), rng.normal(1 + shift, 0.05, (20, 12))]
            np.savetxt(folder / f"{group}{i}.ts", series)
    return folder


def test_gait_folder_is_one_row_per_subject_and_counts_are_enforced(tmp_path):
    df = D.physionet_gait(_gait(tmp_path))
    assert len(df) == 64 and df["subject"].nunique() == 64 and df.shape[1] == 2 + 24
    assert (df["diagnosis"] == "").sum() == 16
    (tmp_path / "park1.ts").unlink()
    with pytest.raises(DatasetVerificationError, match="expected"):
        D.physionet_gait(tmp_path)


def test_unchecked_files_train_only_as_synthetic(tmp_path):
    data = tmp_path / "gait"
    data.mkdir()
    card = D.run("physionet-gait", _gait(data), tmp_path / "out", strict=False, n_boot=20, ensemble=2)
    saved = json.loads((tmp_path / "out" / "model_card.json").read_text())
    assert saved["data_kind"] == "synthetic" and saved["dataset"]["published_counts_checked"] is False
    assert card["trained_labels"] and saved["model_sha256"]


def _speech(path, group_row=True, subjects=(188, 64)):
    ids = np.repeat(np.arange(sum(subjects)), 3)
    cls = np.repeat([1] * subjects[0] + [0] * subjects[1], 3)
    df = pd.DataFrame({"id": ids, "gender": 1, "PPE": rng.random(len(ids)), "class": cls})
    with open(path, "w") as fh:
        if group_row:
            fh.write(",,Baseline Features,\n")
        df.to_csv(fh, index=False, lineterminator="\n")
    return path


def test_speech_file_with_and_without_group_header(tmp_path):
    for group_row in (True, False):
        df = D.uci_470(_speech(tmp_path / "s.csv", group_row))
        assert len(df) == 756 and df["subject"].nunique() == 252
    with pytest.raises(DatasetVerificationError, match="expected 756"):
        D.uci_470(_speech(tmp_path / "s.csv", subjects=(20, 20)))


def test_darwin_classes_shape_and_bad_values(tmp_path):
    f = tmp_path / "data.csv"
    df = pd.DataFrame(rng.random((174, 450)), columns=[f"f{i}" for i in range(450)])
    df.insert(0, "ID", [f"id_{i}" for i in range(174)])
    df["class"] = ["P", "H"] * 87
    df.to_csv(f, index=False)
    assert D.uci_darwin(f)["diagnosis"].value_counts()["Alzheimer disease"] == 87
    df.loc[0, "f0"] = None
    df.to_csv(f, index=False)
    with pytest.raises(DatasetVerificationError, match="missing"):
        D.uci_darwin(f)
    df.assign(**{"class": 1}).to_csv(f, index=False)
    with pytest.raises(DatasetVerificationError, match="class"):
        D.uci_darwin(f)
