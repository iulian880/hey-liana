@echo off
setlocal EnableExtensions
title Conectare YouTube
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONPATH="
set "PYTHONHOME="
if not exist ".venv\Scripts\python.exe" goto :install
".venv\Scripts\python.exe" "windows\checks.py" account && ".venv\Scripts\python.exe" "windows\checks.py" music
echo.
pause
exit /b

:install
echo Porneste intai INSTALEAZA.cmd.
pause
exit /b 1
