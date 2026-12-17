# Hardware report (SYNTHETIC / RESEARCH / DEMONSTRATION)

## The RTX 3070 has not been used
Nothing in this project has been trained or tested on your GPU. No GPU time, memory or speed figure exists for it.

| Where work could run | What is there | Why not the RTX 3070 |
|---|---|---|
| Linux shell linked to your laptop | Ubuntu virtual machine, 4 cores, 3 GB RAM | no `nvidia-smi` and no GPU device inside the virtual machine |
| Cloud workspace | 2 cores, 7.8 GB RAM | a different computer with no GPU |

Your laptop, **as you described it and not detected here**: Ryzen 7 5800H, RTX 3070 (8 GB), 32 GB RAM, Windows 11.

## To run it on the RTX 3070
Either:
1. In the Claude desktop app open the **Code** tab, choose **Local**, select the `neuro-mas` folder (Git for Windows is
   needed once) and ask it to run `backend\scripts\run_gpu_training.bat` and show the hardware report; or
2. double-click that file yourself.

It makes a separate `.venv-gpu`, installs PyTorch built for CUDA 12.6, runs a GPU smoke test and a CPU-against-GPU
benchmark, then trains. Your driver, CUDA and other environments are not changed. **It has not been run on Windows.**
Results: `backend/runs_gpu/HARDWARE_REPORT.md` and `REPORT.json`.

## What the code does with a GPU
* Picks CUDA when PyTorch can use it, otherwise CPU, and prints which and why (`ml/research/hardware.py`).
* Caps PyTorch at 85% of GPU memory, uses mixed precision, and on out-of-memory processes the batch in smaller pieces
  (same effective batch). Frees GPU memory between experiments.
* Leaves two logical cores free during parallel fits.
* scikit-learn models stay on the CPU: they are small and do not use a GPU.
* The serving app needs no GPU and no PyTorch.

These paths were tested on a CPU only (the out-of-memory one with a simulated error). With data this small the GPU
may well be no faster than the CPU; the benchmark will say.

## Models considered for GPU training
| Model | Benefit expected from a GPU |
|---|---|
| Course and escalation GRUs, symptom MLP | little: small data, seconds on a CPU |
| scikit-learn models | none |
| Voice, gait, spiral, tremor | none today: they are scikit-learn models on a few measured features, not networks on raw signals |

## Measured here (CPU, cloud workspace)
| Item | Value |
|---|---|
| CPU | Intel(R) Xeon(R) Processor @ 2.10GHz (2 logical cores) |
| RAM | 7.8 GB total, 6.9 GB free at start |
| GPU | none visible |
| VRAM | - MB |
| NVIDIA driver | - |
| PyTorch | 2.15.0+cpu (built for CUDA None) |
| CUDA available | False |

**No GPU was used: no NVIDIA driver is visible here (nvidia-smi is missing): this environment has no access to a GPU.**

| Device | Seconds | Peak process RAM (MB) | Peak VRAM (MB) | GPU use mean / max | Smoke test | Repeat difference in loss |
|---|---|---|---|---|---|---|
| cpu | 1.7 | 535.1 | - | - | passed | 0.0 |
