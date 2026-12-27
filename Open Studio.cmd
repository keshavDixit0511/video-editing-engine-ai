@echo off
setlocal
pushd "%~dp0"
set "PYTHONUTF8=1"
set "HYPERFRAMES_NO_TELEMETRY=1"
if exist "%~dp0.reels-studio-install" (
  set "HF_HOME=%~dp0.cache\huggingface"
  set "PYTHONHOME="
  set "PYTHONPATH="
  set "PYTHONNOUSERSITE=1"
  set "PATH=%~dp0.tools\node;%~dp0.tools\ffmpeg\bin;%PATH%"
)
set "PATH=%~dp0.venv\Scripts;%~dp0node_modules\.bin;%PATH%"
if exist ".reels-studio-install" (
  ".venv\Scripts\python.exe" studio_update.py launch
) else (
  ".venv\Scripts\python.exe" studio.py
)
if errorlevel 1 pause
popd
