@echo off
setlocal
cd /d "%~dp0"
title Home Depot daily scheduler
set "HD_DAILY_ONLY=1"
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --no-access-log
if errorlevel 1 pause
