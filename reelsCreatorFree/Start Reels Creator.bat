@echo off
setlocal
title Reels Creator
cd /d "%~dp0"

set "UV=tools\uv\uv.exe"
set "UV_CACHE_DIR=%~dp0tools\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0tools\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "PYTHONUTF8=1"

if exist "%UV%" goto run
echo Setting up Reels Creator for the first time.
echo.
if not exist "tools\uv" mkdir "tools\uv"
curl.exe -fL --retry 5 -o "tools\uv\uv.zip" "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip"
if errorlevel 1 goto failed
certutil -hashfile "tools\uv\uv.zip" SHA256 | findstr /i "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f" >nul
if errorlevel 1 goto failed
tar.exe -xf "tools\uv\uv.zip" -C "tools\uv"
if errorlevel 1 goto failed
del "tools\uv\uv.zip"

:run
"%UV%" run --frozen python setup.py
if errorlevel 1 goto stopped
"%UV%" run --frozen python app.py
goto stopped

:failed
echo.
echo The first download did not work. Check your internet connection and try again.

:stopped
echo.
pause
