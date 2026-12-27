@echo off
chcp 65001 >nul
title Asistentul Echo
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 cable\run.py --brain claude %*
pause
