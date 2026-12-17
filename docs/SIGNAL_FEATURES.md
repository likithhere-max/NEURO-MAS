# Measurements the app computes (`backend/app/ml/signals.py`)
Research measurements from one recording. Not validated against clinical instruments; no normal ranges are claimed.

| Feature | Unit | Meaning |
|---|---|---|
| `tremor_rms_ms2` | m/s² | strength of hand shaking |
| `shake_peak_hz` | Hz | main shaking frequency |
| `cadence_spm` | steps/min | walking rate |
| `step_time_cv` | ratio | step-to-step timing variation |
| `step_time_asymmetry` | ratio | left/right timing difference |
| `gait_speed_m_s` | m/s | only when the walked distance is given |
| `voice_f0_hz` | Hz | pitch |
| `voice_f0_sd_semitones` | semitones | pitch variation |
| `voice_jitter_pct` | % | cycle-to-cycle pitch variation |
| `voice_shimmer_pct` | % | cycle-to-cycle loudness variation |
| `voice_hnr_db` | dB | harmonics-to-noise ratio |
| `spiral_deviation` | ratio of max radius | distance from a smooth spiral |
| `spiral_speed_cv` | ratio | drawing speed variation |
| `spiral_duration_s` | s | drawing time |
| `spiral_wobble`, `spiral_shake_peak_hz` | ratio, Hz | oscillation while drawing |

Phone, browser, microphone and posture change these values. Voice values are not comparable with UCI/MDVP values.
