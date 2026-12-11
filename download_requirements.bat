@echo off
title Install Download Manager Requirements
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON=py"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python was not found. Install Python 3.10 or newer and try again.
        pause
        exit /b 1
    )
    set "PYTHON=python"
)

echo Installing Python packages from requirements.txt...
%PYTHON% -m pip install --upgrade pip
if errorlevel 1 goto install_failed
%PYTHON% -m pip install -r requirements.txt
if errorlevel 1 goto install_failed

echo.
echo Requirements installed successfully.
pause
exit /b 0

:install_failed
echo.
echo Installation failed. Check your internet connection and Python installation.
pause
exit /b 1
