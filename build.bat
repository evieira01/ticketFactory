@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"

echo Using: %PY%
echo Building TicketFactory ^(cached unpack launcher^) ...
echo.

"%PY%" build_launcher.py
if errorlevel 1 exit /b %ERRORLEVEL%

echo.
echo Built: dist\TicketFactory.exe
echo First launch installs to Documents\factory\bin — next launches are faster.
exit /b 0
