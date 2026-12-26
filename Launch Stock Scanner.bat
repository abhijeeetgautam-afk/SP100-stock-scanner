@echo off
setlocal
cd /d "%~dp0"

set "PYTHON="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 --version >nul 2>nul
    if not errorlevel 1 set "PYTHON=py -3"
)

if not defined PYTHON (
    where python >nul 2>nul
    if not errorlevel 1 set "PYTHON=python"
)

if not defined PYTHON (
    echo Python 3.10 or newer is required. Install Python and try again.
    pause
    exit /b 1
)

start "Stock Scanner server" cmd /k "%PYTHON% -m http.server 8000 --directory docs"
timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8000"
