@echo off
chcp 65001 >nul
title Echo - contul Claude
echo Se deschide browserul. Intra in Claude Console si aproba conectarea.
echo.
"%USERPROFILE%\.local\bin\ant.exe" auth login
echo.
echo Poti inchide fereastra.
pause >nul
