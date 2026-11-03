@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_DIR=%~dp0.venv"
set "PY="

where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python was not found on PATH. Install Python 3 and try again.
  exit /b 1
)

echo Using: %PY%
echo Venv:  "%VENV_DIR%"
echo.

if not exist "%VENV_DIR%\Scripts\python.exe" (
  echo Creating virtual environment...
  %PY% -m venv "%VENV_DIR%"
  if errorlevel 1 (
    echo Failed to create venv.
    exit /b 1
  )
) else (
  echo Virtual environment already exists.
)

echo Upgrading pip...
"%VENV_DIR%\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 exit /b 1

echo Installing project requirements...
"%VENV_DIR%\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 exit /b 1

echo Installing PyQt6 requirements...
"%VENV_DIR%\Scripts\python.exe" -m pip install -r "%~dp0pyqt6\requirements.txt"
if errorlevel 1 exit /b 1

echo.
echo Done. Run run_pyqt.bat to start Ticket Factory ^(PyQt6^).
exit /b 0
