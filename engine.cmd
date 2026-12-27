@echo off
setlocal
if exist "%~dp0.reels-studio-install" (
  set "HF_HOME=%~dp0.cache\huggingface"
  set "PYTHONHOME="
  set "PYTHONPATH="
  set "PYTHONNOUSERSITE=1"
  set "PATH=%~dp0.tools\node;%~dp0.tools\ffmpeg\bin;%PATH%"
)
set "PATH=%~dp0.venv\Scripts;%~dp0node_modules\.bin;%PATH%"
set "HYPERFRAMES_NO_TELEMETRY=1"
set "PYTHONUTF8=1"
if not exist "%~dp0.reels-studio-install" goto source
"%~dp0.venv\Scripts\python.exe" "%~dp0studio_update.py" engine %*
exit /b %errorlevel%
:source
"%~dp0.venv\Scripts\python.exe" "%~dp0engine.py" %*
exit /b %errorlevel%
