@echo off
rem Checks your NVIDIA GPU and trains the neural research models on it. Double-click this file.
rem Uses its own environment (.venv-gpu); your other Python installs and CUDA are not changed.
cd /d "%~dp0\.."
where nvidia-smi >nul 2>nul || (echo No NVIDIA driver found: nvidia-smi is missing. & pause & exit /b 1)
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
if exist .venv-gpu\Scripts\python.exe goto ready
set "PY=python"
if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
if exist .venv\Scripts\python.exe set "PY=.venv\Scripts\python.exe"
"%PY%" -m venv .venv-gpu || (echo Could not create the environment: no working Python found. & pause & exit /b 1)
:ready
call .venv-gpu\Scripts\activate.bat
python -m pip install --upgrade pip
pip install torch --index-url https://download.pytorch.org/whl/cu126 || (echo PyTorch install failed. & pause & exit /b 1)
pip install -r requirements.txt || (echo Package install failed. & pause & exit /b 1)
python -m ml.synthetic.build || (echo Data generation failed. & pause & exit /b 1)
python -m ml.research.benchmark --require-gpu || (echo The GPU check failed. & pause & exit /b 1)
python -m ml.research.gpu_train --require-gpu || (echo Training failed. & pause & exit /b 1)
rem A GPU-trained copy of the course model is written aside; the one the app uses is not replaced.
python -m ml.research.progression_neural --require-gpu --out runs_gpu\progression_gru_check
echo Done. See runs_gpu\HARDWARE_REPORT.md
pause
