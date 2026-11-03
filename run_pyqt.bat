@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "APP=%~dp0pyqt6\main.pyw"

if not exist "%VENV_PY%" (
  echo No venv found at "%~dp0.venv"
  echo Run install_pyqt_venv.bat first.
  exit /b 1
)

if not exist "%APP%" (
  echo App not found: "%APP%"
  exit /b 1
)

"%VENV_PY%" "%APP%"
exit /b %ERRORLEVEL%
