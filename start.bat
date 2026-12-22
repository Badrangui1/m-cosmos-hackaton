@echo off
rem Procurement platform: double-click to start everything (PostgreSQL, web server, browser). Close the window to stop.
rem Everything it keeps (data, Python environment, Claude API key) is in %USERPROFILE%\.procurement_platform
rem Admin commands on the same database:  start.bat manage add-user ...   (see README)
cd /d "%~dp0"
title Procurement platform
set "HOME_DIR=%USERPROFILE%\.procurement_platform"
set "VPY=%HOME_DIR%\venv\Scripts\python.exe"
if not exist "%VPY%" goto make_venv
"%VPY%" -c "" >nul 2>nul && goto run
echo The Python environment is broken; creating it again...
rmdir /s /q "%HOME_DIR%\venv"
:make_venv
set PY=python
where py >nul 2>nul && set PY=py -3
%PY% --version >nul 2>nul || (echo Python is not installed. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^), then start again. & pause & exit /b 1)
echo First start: creating the Python environment...
%PY% -m venv "%HOME_DIR%\venv" || (echo Could not create the Python environment. & pause & exit /b 1)
:run
"%VPY%" -m app.local %*
if errorlevel 1 pause
