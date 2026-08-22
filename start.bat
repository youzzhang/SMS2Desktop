@echo off
setlocal EnableExtensions

cd /d "%~dp0"
set "SCRIPT=%~dp0sms2desktop.py"
set "CONFIG=%~dp0config.json"

if not exist "%SCRIPT%" goto missing_script
if not exist "%CONFIG%" goto missing_config

where py.exe >nul 2>&1
if not errorlevel 1 goto run_py

where python.exe >nul 2>&1
if not errorlevel 1 goto run_python
goto missing_python

:run_py
py.exe -3 "%SCRIPT%" --config "%CONFIG%" --foreground %*
goto finished

:run_python
python.exe "%SCRIPT%" --config "%CONFIG%" --foreground %*
goto finished

:missing_script
echo SMS2Desktop: sms2desktop.py was not found.
goto failed

:missing_config
echo SMS2Desktop: config.json was not found.
goto failed

:missing_python
echo SMS2Desktop: Python 3 was not found.
echo Run install.bat first, or install Python 3 and enable Add Python to PATH.
goto failed

:finished
set "EXIT_CODE=%ERRORLEVEL%"
if "%EXIT_CODE%"=="0" goto exit
echo SMS2Desktop exited with code %EXIT_CODE%.
goto exit

:failed
set "EXIT_CODE=1"

:exit
pause
exit /b %EXIT_CODE%
