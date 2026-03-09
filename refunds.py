from openpyxl import load_workbook
import os
import secrets
import logging

logger = logging.getLogger(__name__)

logger.debug("Refunds module loaded")

# ---------- Helper Functions ----------
def is_empty(value):
    return value is None or str(value).strip() == ""


def parse_amount(value):
    if value is None:
        return 0
    return float(str(value).replace(",", "").strip())


def new_casino(casino_name, output, description):
    file_name = f"/factory/{output}/{casino_name}.txt"
    logger.debug("Creating file for casino '%s' at %s", casino_name, file_name)
    with open(file_name, "w", encoding="utf-8") as file:
        file.write("Dear Casino Team,\n\n")
        file.write("We would like to inform you about the following situation:\n\n")
        file.write(f"{description}\n\n")
    logger.info("Created casino file: %s", file_name)
    return file_name


def write_player_info(file, row_data, amount_label="Amount to credit"):
    def safe(value):
        return str(value).strip() if value not in (None, "") else "-"

    logger.debug("Writing player info — Player ID: %s, Screen name: %s", safe(row_data[3]), safe(row_data[4]))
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
    logger.info("Constructing text for '%s' — %d credit row(s), %d debit row(s)", casino_name, len(credit_rows), len(debit_rows))
    with open(file_name, "a", encoding="utf-8") as file:
        # credit
        if credit_rows:
            is_ft = casino_name in ft
            logger.debug("Casino '%s' FT status: %s", casino_name, is_ft)
            header = (
                "Following player was credited"
                if is_ft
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
            logger.debug("Writing %d debit row(s) for casino '%s'", len(debit_rows), casino_name)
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
    logger.debug("Finished writing file: %s", file_name)


def isExcelValid(excelFile):
    logger.debug("Validating Excel file: %s", excelFile)
    wb = load_workbook(excelFile)
    ws = wb["Per Game"]

    valid = (
        ws.cell(1,1).value == "Casino Name" and
        ws.cell(1,5).value == "Screen name" and
        ws.cell(1,12).value == "Total Credit/Debit"
    )

    wb.close()
    if valid:
        logger.info("Excel file is valid: %s", excelFile)
    else:
        logger.warning("Excel file failed validation: %s — unexpected headers", excelFile)
    return valid

def scanCasinos(excelFile):
    logger.debug("Scanning casinos from file: %s", excelFile)
    wb = load_workbook(excelFile)
    ws = wb["Per Game"]
    casinos = []
    for x in range(2, ws.max_row + 2):
        value = ws.cell(x,1).value
        if not is_empty(value):
            logger.debug("Found casino at row %d: '%s'", x, value)
            casinos.append(value)
    logger.info("scanCasinos complete - %d casino(s) found in '%s'", len(casinos), excelFile)
    return casinos
        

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
    logger.info("Starting generateDescriptions — file: %s, agent: %s", excelFile, fullName)
    wb = load_workbook(excelFile)
    ws = wb["Per Game"]

    folder_name = secrets.token_hex(10)
    os.makedirs(f"/factory/{folder_name}", exist_ok=True)
    logger.debug("Created output folder: /factory/%s", folder_name)

    current_casino = None
    credit_rows = []
    debit_rows = []
    casinos_processed = 0

    for row_idx in range(3, ws.max_row + 2):
        col1 = ws.cell(row=row_idx, column=1).value
        col5 = ws.cell(row=row_idx, column=5).value
        col12 = ws.cell(row=row_idx, column=12).value

        # Case 1: New casino row
        if not is_empty(col1) and is_empty(col5):
            if current_casino:
                logger.debug("Casino boundary hit at row %d, closing '%s'", row_idx, current_casino)
                construct_text(file_name, credit_rows, debit_rows, ws, ft, fullName)
                casinos_processed += 1
            current_casino = col1
            credit_rows = []
            debit_rows = []
            logger.info("New casino detected at row %d: '%s'", row_idx, current_casino)
            file_name = new_casino(current_casino, folder_name, description)

        # Case 2: Player row
        elif is_empty(col1) and not is_empty(col5):
            if current_casino:
                ws.cell(row=row_idx, column=1).value = current_casino
                amount = parse_amount(col12)
                if amount > 0:
                    logger.debug("Row %d — credit row (amount: %s)", row_idx, amount)
                    credit_rows.append(row_idx)
                elif amount < 0:
                    logger.debug("Row %d — debit row (amount: %s)", row_idx, amount)
                    debit_rows.append(row_idx)
                else:
                    logger.warning("Row %d — player row with zero or unparseable amount, skipping", row_idx)
            else:
                logger.warning("Row %d — player row encountered before any casino header, skipping", row_idx)

        # Case 3: End of relevant data
        elif is_empty(col1) and is_empty(col5):
            if current_casino:
                logger.debug("Empty row at %d, finalizing last casino '%s'", row_idx, current_casino)
                construct_text(file_name, credit_rows, debit_rows, ws, ft, fullName)
                casinos_processed += 1
            break

    logger.info("generateDescriptions complete — %d casino(s) processed, folder: %s", casinos_processed, folder_name)
    return folder_name

#https://jira.evolution.com/issues/?jql=project%20%3D%20%2245330%22%20AND%20issuetype%20%3D%20Payout%20AND%20%22Reference%20to%20ticket%20related%20(TTS)%22%20%3D%20%22https%3A%2F%2Fhelpdesk.evolution.com%2Fticket%2Fview%2F5103320%22
#https://helpdesk.evolution.com/ticket/view/5103320
#https://jira.evolution.com/issues/?jql=project%20%3D%20SDSYNC%20AND%20issuetype%20%3D%20Payout%20AND%20%22Reference%20to%20ticket%20related%20(Jira)%22%20~%20%22https%3A%2F%2Fjira.evolution.com%2Fbrowse%2FTINC-527387%22
#https://jira.evolution.com/browse/TINC-527387