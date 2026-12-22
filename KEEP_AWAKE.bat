@echo off
title NEURO-MAS keep awake
echo Keeps the hosted server awake. Leave this window open during the exhibition.
echo It only asks "are you there?" every 5 minutes. No account or patient data is involved.
:loop
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 120 'https://neuro-mas-api.onrender.com/health'; Write-Host (Get-Date -Format 'HH:mm:ss') 'server answered' $r.StatusCode } catch { Write-Host (Get-Date -Format 'HH:mm:ss') 'NO ANSWER - check the internet' }"
timeout /t 300 /nobreak >nul
goto loop
