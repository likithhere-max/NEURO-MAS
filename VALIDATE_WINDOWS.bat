@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 demo\validate.py) else (python demo\validate.py)
pause
