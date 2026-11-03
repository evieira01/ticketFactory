@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"

echo Using: %PY%
echo Building TicketFactory from main.pyw ...
echo.

"%PY%" -m PyInstaller --noconfirm --clean TicketFactory.spec

exit /b %ERRORLEVEL%