@echo off
pyinstaller --noconfirm --clean --onefile --name "TicketFactory" --add-data "tables.csv;." --add-data "casinos.csv;." --icon=myicon.ico main.pyw
pause