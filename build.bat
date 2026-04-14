@echo off
pyinstaller --noconfirm --clean --onefile --name "TicketFactory" --icon=myicon.ico main.pyw
pause