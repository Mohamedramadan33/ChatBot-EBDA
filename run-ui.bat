@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ==================================================
echo   EBDA advisor - local chat UI
echo ==================================================

if not exist .venv (
  echo [1/3] creating the virtual environment with Python 3.12 ...
  py -3.12 -m venv .venv 2>nul || python -m venv .venv
)
if not exist .venv\Scripts\activate.bat (
  echo.
  echo Python 3.12 was not found. Install it first, then run this file again:
  echo     winget install -e --id Python.Python.3.12
  echo.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat

echo [2/3] installing requirements ^(first run only, about a minute^) ...
python -m pip install -q --upgrade pip
pip install -q -r requirements-demo.txt
if errorlevel 1 (
  echo.
  echo Install failed. If it stopped on a package build, make sure Python 3.12 is the one
  echo inside .venv: delete the .venv folder, install Python 3.12, and run again.
  pause
  exit /b 1
)

echo [3/3] starting the UI at http://127.0.0.1:7861
echo     ^(close this window to stop the app^)
python ui_simple.py
pause
