@echo off
python -m pyinstaller --noconfirm --clean --onefile --name "TicketFactory" --icon=myicon.ico --add-data "myicon.ico;." main.pyw
pause