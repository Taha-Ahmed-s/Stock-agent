@echo off
setlocal
cd /d "%~dp0"
title Stock Opportunity Agent - Tests
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_tests.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo Some checks failed.
  pause
) else (
  pause
)
exit /b %RC%
