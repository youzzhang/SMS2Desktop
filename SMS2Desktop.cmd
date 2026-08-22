@echo off
setlocal EnableExtensions
cd /d "%~dp0"

where py.exe >nul 2>&1
if not errorlevel 1 goto use_py

where python.exe >nul 2>&1
if not errorlevel 1 goto use_python

echo SMS2Desktop: Python 3 was not found.
echo Run install.bat first.
pause
exit /b 1

:use_py
py.exe -3 "%~dp0sms2desktop.py" --config "%~dp0config.json" --foreground %*
goto done

:use_python
python.exe "%~dp0sms2desktop.py" --config "%~dp0config.json" --foreground %*

:done
set "EXIT_CODE=%ERRORLEVEL%"
if "%EXIT_CODE%"=="0" goto pause_and_exit
echo SMS2Desktop exited with code %EXIT_CODE%.

:pause_and_exit
pause
exit /b %EXIT_CODE%
