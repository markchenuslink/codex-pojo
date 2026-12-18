@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -c "from backend.team_start import listening; import sys;sys.exit(0 if listening(8443) else 1)"
if not errorlevel 1 (
 echo Port 8443 is already in use. Check https://127.0.0.1:8443
 pause
 exit /b 0
)
ver >nul
if not exist frontend\node_modules\vite call npm.cmd --prefix frontend ci
if errorlevel 1 goto failed
call npm.cmd --prefix frontend run build -- --outDir team-dist
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m backend.team_start 10.168.1.249/24
if not errorlevel 1 exit /b 0
:failed
pause
