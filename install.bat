@echo off
setlocal EnableExtensions

cd /d "%~dp0"

where py.exe >nul 2>&1
if not errorlevel 1 goto run_py

where python.exe >nul 2>&1
if not errorlevel 1 goto run_python

where winget.exe >nul 2>&1
if errorlevel 1 goto no_python

echo SMS2Desktop: Python 3 was not found. Trying winget.
winget.exe install --id Python.Python.3.14 --exact --source winget --accept-source-agreements --accept-package-agreements
if not errorlevel 1 goto find_python_after_install

winget.exe install --id Python.Python.3.13 --exact --source winget --accept-source-agreements --accept-package-agreements
if not errorlevel 1 goto find_python_after_install
goto no_python

:find_python_after_install
where py.exe >nul 2>&1
if not errorlevel 1 goto run_py

where python.exe >nul 2>&1
if not errorlevel 1 goto run_python
goto no_python

:run_py
py.exe -3 "%~dp0install.py"
goto finished

:run_python
python.exe "%~dp0install.py"
goto finished

:no_python
echo SMS2Desktop: Python 3 could not be installed automatically.
echo Install Python 3 from https://www.python.org/downloads/windows/
echo Enable Add Python to PATH, then run install.bat again.
set "EXIT_CODE=1"
goto exit

:finished
set "EXIT_CODE=%ERRORLEVEL%"

:exit
if "%EXIT_CODE%"=="0" goto pause_and_exit
echo SMS2Desktop installer exited with code %EXIT_CODE%.

:pause_and_exit
pause
exit /b %EXIT_CODE%
