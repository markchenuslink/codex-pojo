@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -c "import socket, sys; sys.exit(socket.create_connection(('127.0.0.1',8002),timeout=1).close())" 2>nul && exit /b 0
.venv\Scripts\python.exe -m uvicorn backend.lowes:app --host 127.0.0.1 --port 8002
