@echo off
setlocal
pushd "%~dp0"
call engine.cmd edit
if errorlevel 1 (
  echo Check the message above and try again.
) else (
  echo Finished. Your MP4 and edit notes are in the export folder.
)
popd
pause
