@echo off
setlocal

:: Clear previous builds to prevent locking
echo Cleaning old builds...
if exist dist del /q dist\*
if exist build rmdir /s /q build

:: Set path for Windows Store Python
for /f "tokens=*" %%i in ('python -m site --user-site') do set USERSITE=%%i
set PYTHONPATH=%USERSITE%;%PYTHONPATH%

echo.
echo Starting Build...
python -m PyInstaller --noconfirm --onefile --windowed --name "TicketFactory" --icon="myicon.ico" --add-data "myicon.ico;." main.pyw

if %ERRORLEVEL% EQU 0 (
    echo.
    echo SUCCESS! Your file is in the 'dist' folder.
) else (
    echo.
    echo BUILD FAILED. Check if TicketFactory.exe is still running in Task Manager.
)

pause