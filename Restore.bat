@echo off
setlocal
cd /d "%~dp0"
title Stock Opportunity Agent - Restore
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restore.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo The restore did not complete. Read the message above.
  pause
) else (
  pause
)
exit /b %RC%
