@echo off
setlocal
cd /d "%~dp0"
title Stock Opportunity Agent - Stop
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo The app could not be stopped cleanly. Read the message above.
  pause
) else (
  timeout /t 3 /nobreak >nul
)
exit /b %RC%
