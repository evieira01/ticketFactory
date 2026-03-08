from openpyxl import load_workbook
import os
import secrets


# ---------- Helper Functions ----------
def is_empty(value):
    return value is None or str(value).strip() == ""


def parse_amount(value):
    if value is None:
        return 0
    return float(str(value).replace(",", "").strip())


def new_casino(casino_name, output, description):
    file_name = f"/factory/{output}/{casino_name}.txt"
    with open(file_name, "w", encoding="utf-8") as file:
        file.write("Dear Casino Team,\n\n")
        file.write("We would like to inform you about the following situation:\n\n")
        file.write(f"{description}\n\n")
    return file_name


def write_player_info(file, row_data, amount_label="Amount to credit"):
    def safe(value):
        return str(value).strip() if value not in (None, "") else "-"

    file.write(f"Casino: {safe(row_data[0].split('(')[0])}\n")
    file.write(f"Brand ID: {safe(row_data[1])}\n")
    file.write(f"Skin ID: {safe(row_data[2])}\n")
    file.write(f"Player ID: {safe(row_data[3])}\n")
    file.write(f"Screen name: {safe(row_data[4])}\n")
    file.write(f"Player Game ID: {safe(row_data[5])}\n")
    file.write(f"Amount of stake: {safe(row_data[7])} {safe(row_data[6])}\n")
    file.write(f"{amount_label}: {safe(row_data[11])} {safe(row_data[6])}\n\n")


def construct_text(file_name, credit_rows, debit_rows, ws, ft, fullName):
    casino_name = os.path.splitext(os.path.basename(file_name))[0]
    with open(file_name, "a", encoding="utf-8") as file:
        # credit
        if credit_rows:
            header = (
                "Following player was credited"
                if casino_name in ft
                else "Please decide whether you would like to proceed with crediting the players"
            )
            file.write(header + ":\n\n")
            for row_idx in credit_rows:
                row_data = [
                    ws.cell(row=row_idx, column=i).value
                    for i in range(1, ws.max_column + 1)
                ]
                write_player_info(file, row_data, amount_label="Amount to credit")
        # debit
        if debit_rows:
            file.write(
                "Please decide if you would like to proceed with debiting the players who won according to the invalid game outcome:\n\n"
            )
            for row_idx in debit_rows:
                row_data = [
                    ws.cell(row=row_idx, column=i).value
                    for i in range(1, ws.max_column + 1)
                ]
                row_data[11] = -parse_amount(row_data[11])
                write_player_info(file, row_data, amount_label="Amount to debit")
        file.write("We apologize for the inconvenience.\n")
        file.write("Regards,\n")
        file.write(f"{fullName} | Service Support Specialist")

def isExcelValid(excelFile):
    wb = load_workbook(excelFile)
    ws = wb["Per Game"]

    valid = (
        ws.cell(1,1).value == "Casino Name" and
        ws.cell(1,5).value == "Screen name" and
        ws.cell(1,12).value == "Total Credit/Debit"
    )

    wb.close()
    return valid



# ---------- Main Processing ----------

def generateDescriptions(excelFile, ft, fullName, description):
    """
    excelFile : str
        Path to the Excel file containing the refund data.

    ft : list[str]
        List of FT casinos

    fullName : str
        Full name of SSS

    description : str
        Description for the payout

        
    Returns -> A randomly generated folder name containing all produced .txt files.
    """
    wb = load_workbook(excelFile)
    ws = wb["Per Game"]

    folder_name = secrets.token_hex(10)
    os.makedirs(f"/factory/{folder_name}", exist_ok=True)

    current_casino = None
    credit_rows = []
    debit_rows = []

    for row_idx in range(3, ws.max_row + 2):
        col1 = ws.cell(row=row_idx, column=1).value
        col5 = ws.cell(row=row_idx, column=5).value
        col12 = ws.cell(row=row_idx, column=12).value

        # Case 1: New casino row
        if not is_empty(col1) and is_empty(col5):
            if current_casino:
                construct_text(file_name, credit_rows, debit_rows, ws, ft, fullName)
            current_casino = col1
            credit_rows = []
            debit_rows = []

            file_name = new_casino(current_casino, folder_name, description)

        # Case 2: Player row
        elif is_empty(col1) and not is_empty(col5):
            if current_casino:
                ws.cell(row=row_idx, column=1).value = current_casino
                amount = parse_amount(col12)
                if amount > 0:
                    credit_rows.append(row_idx)
                elif amount < 0:
                    debit_rows.append(row_idx)

        # Case 3: End of relevant data
        elif is_empty(col1) and is_empty(col5):
            if current_casino:
                construct_text(file_name, credit_rows, debit_rows, ws, ft, fullName)
            break

    wb.save(f"test_{folder_name}.xlsx")
    return folder_name