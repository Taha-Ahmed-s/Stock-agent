@echo off
setlocal
cd /d "%~dp0"
title Stock Opportunity Agent - Start
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launcher.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo The app could not be started. Read the message above, or see logs\launcher.log.
  pause
) else (
  timeout /t 2 /nobreak >nul
)
exit /b %RC%
