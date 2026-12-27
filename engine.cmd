@echo off
setlocal
set "PATH=%~dp0.venv\Scripts;%~dp0node_modules\.bin;%PATH%"
set "HYPERFRAMES_NO_TELEMETRY=1"
set "PYTHONUTF8=1"
"%~dp0.venv\Scripts\python.exe" "%~dp0engine.py" %*
exit /b %errorlevel%
