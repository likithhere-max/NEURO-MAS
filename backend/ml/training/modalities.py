"""
What each kind of model measures. A model may only be fed inputs produced the same way as its training inputs.

Names that look alike are not enough: the app's jitter, shimmer and step timing are computed by app/ml/signals.py and
are NOT the MDVP voice measures of UCI 174 or the foot-switch timings of PhysioNet gaitndd. So app measurements
only ever go to models trained on app measurements (the app-* modalities), and dataset models only accept inputs
in their dataset's own format.
"""
from __future__ import annotations

from dataclasses import dataclass

from ml.validation.data import DISEASE_FEATURES

GAIT_SERIES = ["left_stride", "right_stride", "left_swing", "right_swing", "left_swing_pct", "right_swing_pct",
               "left_stance", "right_stance", "left_stance_pct", "right_stance_pct", "double_support",
               "double_support_pct"]


@dataclass(frozen=True)
class Modality:
    name: str
    kind: str                       # voice | gait | handwriting | tremor | symptoms
    source: str                     # where the inputs come from
    task: str
    features: tuple[str, ...] | None  # None: fixed only by the trained model (large published tables)
    app_measured: bool = False      # True: inputs are the app's own saved measurements


_ALL = [
    Modality("symptoms", "symptoms", "typed symptoms; train with ml.training.diagnosis on your labelled visits",
             "which labelled conditions fit the description", None),
    Modality("app-voice", "voice", "this app's voice recording", "as labelled in your data",
             ("voice_f0_hz", "voice_f0_sd_semitones", "voice_jitter_pct", "voice_shimmer_pct", "voice_hnr_db"), True),
    Modality("app-gait", "gait", "this app's walking recording", "as labelled in your data",
             ("cadence_spm", "step_time_cv", "step_time_asymmetry"), True),
    Modality("app-handwriting", "handwriting", "this app's spiral drawing", "as labelled in your data",
             ("spiral_deviation", "spiral_speed_cv", "spiral_duration_s", "spiral_wobble"), True),
    Modality("app-tremor", "tremor", "this app's phone tremor recording", "as labelled in your data",
             ("tremor_rms_ms2",), True),
    Modality("uci-174", "voice", "MDVP voice measures (UCI 174 format)", "Parkinson disease vs healthy",
             tuple(DISEASE_FEATURES)),
    Modality("uci-470", "voice", "UCI 470 speech feature table", "Parkinson disease vs healthy", None),
    Modality("uci-darwin", "handwriting", "DARWIN tablet handwriting tasks", "Alzheimer disease vs healthy", None),
    Modality("physionet-gait", "gait", "foot-switch stride series (.ts, gaitndd format)",
             "ALS / Huntington / Parkinson vs healthy",
             tuple(f"{s}_{stat}" for stat in ("mean", "cv") for s in GAIT_SERIES)),
]
MODALITIES = {m.name: m for m in _ALL}
