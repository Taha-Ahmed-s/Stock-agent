@echo off
setlocal
cd /d "%~dp0"
title Stock Opportunity Agent - Backup
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\backup.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo The backup failed. Read the message above.
  pause
) else (
  pause
)
exit /b %RC%
