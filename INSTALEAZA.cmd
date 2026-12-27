@echo off
setlocal EnableExtensions
title Asistentul pentru Echo Dot
cd /d "%~dp0" || goto :extract
if not exist "windows\install.py" goto :extract
set "PYTHONUTF8=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PY="

echo Caut Python...
call :find
if defined PY goto :run

echo.
echo Lipseste Python. Iau versiunea 3.13 de la python.org, prin winget (circa 30 MB).
where winget >nul 2>nul || goto :nopython
winget install --id Python.Python.3.13 --exact --source winget --scope user
call :find
if not defined PY goto :nopython

:run
%PY% "windows\install.py" %*
set "CODE=%ERRORLEVEL%"
echo.
pause
exit /b %CODE%

:find
for %%V in (3.13 3.14 3.12 3.11) do if not defined PY call :try py -%%V
for %%V in (313 314 312 311) do if not defined PY call :try "%LocalAppData%\Programs\Python\Python%%V\python.exe"
if not defined PY call :try python
exit /b 0

:try
%* -c "import sys; sys.exit(not (sys.maxsize > 2**32 and (3, 11) <= sys.version_info[:2] <= (3, 14)))" >nul 2>nul
if "%ERRORLEVEL%"=="0" set PY=%*
exit /b 0

:nopython
echo.
echo Nu am reusit sa instalez Python. Ia Python 3.13 (64-bit) de la https://www.python.org/downloads/windows/
echo apoi porneste din nou INSTALEAZA.cmd.
pause
exit /b 1

:extract
echo.
echo Dezarhiveaza intai toata arhiva: clic dreapta pe ea, "Extract All...", in C:\
echo Apoi porneste INSTALEAZA.cmd din folderul obtinut.
pause
exit /b 1
