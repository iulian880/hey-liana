@echo off
chcp 65001 >nul
title Echo Dot - Wi-Fi
echo Alege reteaua ta de 2.4 GHz sau 5 GHz si scrie parola. Parola nu se vede cand o scrii.
echo.
if not exist "%~dp0models\echolocal-0.0.19.exe" goto :missing
"%~dp0models\echolocal-0.0.19.exe" wifi --force
echo.
echo Poti inchide fereastra.
pause >nul
exit /b

:missing
echo Lipseste models\echolocal-0.0.19.exe. Ia echolocal_windows_x86_64.exe, versiunea 0.0.19, numai de la
echo https://github.com/ygelfand/echolocal/releases/tag/0.0.19 si pune-l acolo cu numele acesta.
pause
exit /b 1
