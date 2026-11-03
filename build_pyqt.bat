@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"

echo Using: %PY%
echo Building TicketFactoryQt from pyqt6\main.pyw ...
echo.

"%PY%" -m PyInstaller --noconfirm --onefile --windowed ^
  --name "TicketFactoryQt" ^
  --icon="myicon.ico" ^
  --add-data "myicon.ico;." ^
  --add-data "vendor\Tesseract-OCR;Tesseract-OCR" ^
  --splash "splash.png" ^
  --collect-all PyQt6 ^
  --paths "%~dp0" ^
  --paths "%~dp0pyqt6" ^
  "pyqt6\main.pyw"

exit /b %ERRORLEVEL%
