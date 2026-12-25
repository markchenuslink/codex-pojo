@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m uvicorn backend.hd_connector:app --host 127.0.0.1 --port 8017
