@echo off
setlocal
pushd "%~dp0"
set "PYTHONUTF8=1"
set "HYPERFRAMES_NO_TELEMETRY=1"
set "PATH=%~dp0.venv\Scripts;%~dp0node_modules\.bin;%PATH%"
".venv\Scripts\python.exe" studio.py
if errorlevel 1 pause
popd
