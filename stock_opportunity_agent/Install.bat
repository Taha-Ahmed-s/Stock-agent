@echo off
setlocal
cd /d "%~dp0"
title Stock Opportunity Agent - Install
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1"
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo Installation did not finish. Read the message above, fix the problem and run Install.bat again.
  pause
) else (
  pause
)
exit /b %RC%
