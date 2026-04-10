@echo off
pyinstaller --noconfirm --clean --onefile --name "TicketFactory" --add-data "juegosdeespectaculo.json;." --add-data "catalunya.json;." --add-data "andalucia.json;." --add-data "galicia.json;." --add-data "asturias.json;." --add-data "tables.json;." --add-data "casinos.csv;." --icon=myicon.ico main.pyw
pause