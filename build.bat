@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"

echo Using: %PY%
echo Building TicketFactory from main.pyw ...
echo.

"%PY%" -m PyInstaller --noconfirm --onefile --windowed --name "TicketFactory" ^
  --icon="myicon.ico" ^
  --add-data "myicon.ico;." ^
  --add-data "vendor\Tesseract-OCR;Tesseract-OCR" ^
  --splash "splash.png" ^
  --paths "." ^
  main.pyw

exit /b %ERRORLEVEL%