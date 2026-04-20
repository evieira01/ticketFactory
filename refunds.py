from openpyxl import load_workbook
import os
import re
import secrets
import logging
import shutil
import time

factoryFolder = f"{os.path.expanduser("~/Documents")}/factory"

logger = logging.getLogger(__name__)

logger.debug("REFUNDS module loaded")

HEX_FOLDER_PATTERN = re.compile(r"^[a-f0-9]{20}$")
def cleanup_old_hex_folders(base_path, days=14):
    now = time.time()
    cutoff = now - (days * 86400)  #2 weeks
    for name in os.listdir(base_path):
        full_path = os.path.join(base_path, name)
        if not os.path.isdir(full_path): #validate folder name
            continue
        if not HEX_FOLDER_PATTERN.match(name):
            continue
        try:
            #Get creation time
            ctime = os.path.getctime(full_path)
            if ctime < cutoff:
                logger.warning(f"{full_path} is more than 2 weeks old. Deleting...")
                shutil.rmtree(full_path)
                logger.info(f"Deleted {full_path}")

        except Exception as e:
            logger.error(f"Error processing {full_path}: {e}")
cleanup_old_hex_folders(factoryFolder)

# Single-game payout templates use this sheet name. Multiple-games mode accepts any worksheet
# with valid headers (non–Per Game sheets are tried first).
SHEET_NAME_SINGLE = "Per Game"

# Canonical column keys -> acceptable normalized header strings (lowercase, single spaces)
HEADER_SYNONYMS = {
    "casino_name": ("casino name",),
    "player_id": ("player id", "playerid", "external player id", "ext player id"),
    "screen_name": ("screen name", "screenname"),
    "currency": ("currency", "player currency"),
    # Single-game templates use "Total Bet"; multiple-game sheets often use "Player Stake" (both accepted).
    "player_stake": ("total bet", "player stake", "amount of stake"),
    "player_refund": (
        "player refund",
        "refund",
        "total credit/debit",
        "total credit / debit",
    ),
    "transaction_ids": (
        "transaction id",
        "transaction ids",
        "transaction id(s)",
        "transactionids",
        "transactions",
        "transactions id",
        "transactions ids",
        "transactions id(s)",
    ),
    "brand_id": ("brand id", "brand ids", "brandid"),
    "skin_id": ("skin id", "skin ids", "skinid"),
    "player_game_id": (
        "player game id",
        "playergameid",
        "game round id",
        "game round ids",
    ),
}

REQUIRED_FOR_PAYOUT = (
    "casino_name",
    "player_id",
    "screen_name",
    "currency",
    "player_stake",
    "player_refund",
)

# Order for listing missing columns in user-facing messages
_MISSING_COLUMN_MESSAGE_ORDER = (
    "casino_name",
    "player_id",
    "screen_name",
    "currency",
    "player_stake",
    "player_refund",
    "transaction_ids",
    "player_game_id",
)


def _payout_column_short_label(canonical_key: str, multiple_games: bool) -> str:
    if canonical_key == "player_stake":
        return "Stake" if multiple_games else "Total bet"
    return {
        "casino_name": "Casino name",
        "player_id": "Player ID",
        "screen_name": "Screen name",
        "currency": "Currency",
        "player_refund": "Refund",
        "transaction_ids": "Transactions",
        "player_game_id": "Game Round IDs" if multiple_games else "Player Game ID",
    }[canonical_key]


def format_missing_columns_user_message(missing_keys, multiple_games: bool) -> str:
    """Comma-separated list, e.g. Missing: Transactions, Stake, Refund."""
    missing_set = set(missing_keys)
    labels = [
        _payout_column_short_label(k, multiple_games)
        for k in _MISSING_COLUMN_MESSAGE_ORDER
        if k in missing_set
    ]
    for k in missing_set:
        if k not in _MISSING_COLUMN_MESSAGE_ORDER:
            labels.append(_payout_column_short_label(k, multiple_games))
    return "Missing: " + ", ".join(labels) + "."


# ---------- Helper Functions ----------
def clean_casino_key(name):
    """
    Normalize a casino label for matching UI selections to sheet names
    (strip trailing ' (id)' suffix, lowercase), same idea as old_refunds.clean_casino_display.
    """
    if name is None:
        return ""
    s = str(name).strip()
    m = re.match(r"^(.*?)(\s*\([^)]*\))\s*$", s)
    if m:
        s = m.group(1).strip()
    return s.lower()


def is_empty(value):
    return value is None or str(value).strip() == ""


def parse_amount(value):
    """Parse a monetary cell: plain numbers, or strings with labels/currency."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return 0.0
    normalized = s.replace(",", "")
    try:
        return float(normalized)
    except ValueError:
        pass
    m = re.search(r"-?\d+(?:\.\d+)?", normalized)
    if m:
        try:
            return float(m.group(0))
        except ValueError:
            return 0.0
    return 0.0


def format_amount_2dp(value):
    """Format amount for payout .txt lines (2 decimal places)."""
    if value is None:
        return "0.00"
    if isinstance(value, (int, float)):
        return f"{float(value):.2f}"
    return f"{parse_amount(value):.2f}"


def format_stake_for_letter(value):
    """Stake line in payout letters — matches EzBulk write_template_info ({:.2f})."""
    if is_empty(value):
        return "-"
    return f"{parse_amount(value):.2f}"


def sanitize_transaction_ids_for_letter(value):
    """
    Match EzBulk write_template_info: strip [, ], ', split on commas, rejoin cleanly.
    """
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        parts = [str(x).strip() for x in value if str(x).strip()]
        return ", ".join(parts)
    s = str(value).strip()
    if not s:
        return ""
    for ch in "[]'":
        s = s.replace(ch, "")
    parts = [p.strip() for p in s.split(",")]
    parts = [p for p in parts if p]
    return ", ".join(parts)


def refund_signed_numeric(value):
    """
    Signed refund amount for credit vs debit grouping (mirrors EzBulk.extract_numeric_value).
    Positive => credit, negative => debit. Prose with 'credit' / 'debit' forces sign on magnitude.
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().lower()
    if not s or s in {"nan", "none"}:
        return 0.0
    cleaned = re.sub(r"[^0-9,.-]", "", s)
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        return 0.0
    raw = float(match.group())
    if "credit" in s:
        return abs(raw)
    if "debit" in s:
        return -abs(raw)
    return raw


def payout_refund_kind_and_amount(value):
    """Classify refund column; return (kind, magnitude) with magnitude >= 0."""
    n = refund_signed_numeric(value)
    if n == 0.0:
        return (None, 0.0)
    if n < 0:
        return ("debit", abs(n))
    return ("credit", n)


def normalize_header(value):
    if value is None:
        return ""
    return " ".join(str(value).strip().lower().split())


def build_column_map(ws, header_row=1):
    """Map canonical keys to 1-based column indices. First matching column wins."""
    max_col = ws.max_column or 0
    colmap = {}
    used = set()
    for key, synonyms in HEADER_SYNONYMS.items():
        syn_set = {normalize_header(s) for s in synonyms}
        syn_compact = {s.replace(" ", "") for s in syn_set}
        for c in range(1, max_col + 1):
            if c in used:
                continue
            nh = normalize_header(ws.cell(header_row, c).value)
            if not nh:
                continue
            nhc = nh.replace(" ", "")
            if nh in syn_set or nhc in syn_compact:
                colmap[key] = c
                used.add(c)
                break
    return colmap


def _cell(ws, row_idx, colmap, key):
    col = colmap.get(key)
    if col is None:
        return None
    return ws.cell(row=row_idx, column=col).value


def is_excel_headers_valid(colmap, require_transaction_ids):
    multiple_games = bool(require_transaction_ids)
    missing = [k for k in REQUIRED_FOR_PAYOUT if k not in colmap]
    if require_transaction_ids and "transaction_ids" not in colmap:
        missing.append("transaction_ids")
    if require_transaction_ids and "player_game_id" not in colmap:
        missing.append("player_game_id")
    if missing:
        return False, format_missing_columns_user_message(missing, multiple_games)
    return True, None


def player_rows_missing_transaction_ids(ws, colmap, first_data_row=2):
    """Return list of row numbers (1-based) that are player data rows with empty transaction ID."""
    txn_col = colmap.get("transaction_ids")
    if txn_col is None:
        return []
    missing = []
    for r in range(first_data_row, (ws.max_row or 0) + 1):
        c = _cell(ws, r, colmap, "casino_name")
        s = _cell(ws, r, colmap, "screen_name")
        p = _cell(ws, r, colmap, "player_id")
        if is_row_end(c, s, p):
            continue
        if is_casino_header_row(c, s, p):
            continue
        if not is_player_data_row(c, s, p):
            continue
        if is_empty(_cell(ws, r, colmap, "transaction_ids")):
            missing.append(r)
    return missing


def player_rows_missing_game_round_ids(ws, colmap, first_data_row=2):
    """Player rows with empty Game Round IDs / player game id cell (multiple-games payout sheets)."""
    gid_col = colmap.get("player_game_id")
    if gid_col is None:
        return []
    missing = []
    for r in range(first_data_row, (ws.max_row or 0) + 1):
        c = _cell(ws, r, colmap, "casino_name")
        s = _cell(ws, r, colmap, "screen_name")
        p = _cell(ws, r, colmap, "player_id")
        if is_row_end(c, s, p):
            continue
        if is_casino_header_row(c, s, p):
            continue
        if not is_player_data_row(c, s, p):
            continue
        if is_empty(_cell(ws, r, colmap, "player_game_id")):
            missing.append(r)
    return missing


def is_row_end(casino_v, screen_v, player_id_v):
    return is_empty(casino_v) and is_empty(screen_v) and is_empty(player_id_v)


def is_casino_header_row(casino_v, screen_v, player_id_v):
    return (not is_empty(casino_v)) and is_empty(screen_v) and is_empty(player_id_v)


def is_player_data_row(casino_v, screen_v, player_id_v):
    if is_row_end(casino_v, screen_v, player_id_v):
        return False
    if is_casino_header_row(casino_v, screen_v, player_id_v):
        return False
    return (not is_empty(screen_v)) or (not is_empty(player_id_v))


def _is_per_game_sheet_title(name):
    return normalize_header(name) == "per game"


def _sheet_names_multi_game_preference(sheetnames):
    """Prefer non–Per Game sheets so multi-game workbooks do not need a Per Game tab."""
    non_per = [s for s in sheetnames if not _is_per_game_sheet_title(s)]
    per_only = [s for s in sheetnames if _is_per_game_sheet_title(s)]
    return non_per + per_only


def _validate_payout_sheet(ws, require_transaction_ids):
    """Returns (ok, error_message, colmap). colmap is always built when ws is usable."""
    colmap = build_column_map(ws, header_row=1)
    ok, msg = is_excel_headers_valid(colmap, require_transaction_ids)
    if not ok:
        return False, msg, colmap
    if require_transaction_ids:
        bad_rows = player_rows_missing_transaction_ids(ws, colmap, first_data_row=2)
        if bad_rows:
            sample = ", ".join(str(x) for x in bad_rows[:5])
            extra = f" (+{len(bad_rows) - 5} more)" if len(bad_rows) > 5 else ""
            msg = f"Transactions missing or empty on rows {sample}{extra}."
            return False, msg, colmap
        bad_gid = player_rows_missing_game_round_ids(ws, colmap, first_data_row=2)
        if bad_gid:
            sample = ", ".join(str(x) for x in bad_gid[:5])
            extra = f" (+{len(bad_gid) - 5} more)" if len(bad_gid) > 5 else ""
            msg = f"Game Round IDs missing or empty on rows {sample}{extra}."
            return False, msg, colmap
    return True, None, colmap


def select_payout_worksheet(wb, multiple_games: bool):
    """
    Pick the worksheet used for payout parsing/validation.
    Returns (worksheet, colmap, None) on success, or (None, None, error_message).
    """
    if not multiple_games:
        if SHEET_NAME_SINGLE not in wb.sheetnames:
            return None, None, f"Missing {SHEET_NAME_SINGLE!r} sheet."
        ws = wb[SHEET_NAME_SINGLE]
        ok, err, colmap = _validate_payout_sheet(ws, require_transaction_ids=False)
        if not ok:
            return None, None, err
        return ws, colmap, None

    tried_labels = []
    last_err = None
    for name in _sheet_names_multi_game_preference(wb.sheetnames):
        ws = wb[name]
        ok, err, colmap = _validate_payout_sheet(ws, require_transaction_ids=True)
        tried_labels.append(name)
        if ok:
            return ws, colmap, None
        last_err = err
    preview = ", ".join(repr(n) for n in tried_labels[:6])
    more = f" (+{len(tried_labels) - 6} more)" if len(tried_labels) > 6 else ""
    if last_err:
        base = last_err.rstrip(".")
        if len(tried_labels) == 1:
            return None, None, f"{base} (worksheet {tried_labels[0]!r})."
        return None, None, f"{base} (worksheets checked: {preview}{more})."
    return (
        None,
        None,
        f"No valid worksheet (worksheets checked: {preview}{more}).",
    )


def isExcelValid(excelFile, require_transaction_ids=False):
    """
    Validate payout data using header row column names (case-insensitive).
    Single-game mode requires a sheet named "Per Game". Multiple-games mode uses the first
    valid worksheet (Per Game is optional and only used if no other sheet qualifies).
    Returns (ok, error_message). error_message is None when ok is True.
    """
    logger.debug("Validating Excel file: %s", excelFile)
    wb = None
    try:
        wb = load_workbook(excelFile, data_only=True)
        multiple = bool(require_transaction_ids)
        _ws, _colmap, err = select_payout_worksheet(wb, multiple_games=multiple)
        if err:
            logger.warning("Excel file failed validation: %s — %s", excelFile, err)
            return False, err
    except Exception as e:
        logger.warning("Could not validate workbook: %s", e)
        return False, str(e)
    finally:
        if wb is not None:
            wb.close()

    logger.info("Excel file is valid: %s", excelFile)
    return True, None


def new_casino(casino_name, output, description):
    file_name = f"{factoryFolder}/{output}/{casino_name}.txt"
    logger.debug("Creating file for casino '%s' at %s", casino_name, file_name)
    with open(file_name, "w", encoding="utf-8") as file:
        file.write("Dear Casino Team,\n\n")
        file.write("We would like to inform you about the following situation:\n\n")
        file.write(f"{description}\n")
    logger.info("Created casino file: %s", file_name)
    return file_name


def write_player_info(
    file,
    fields,
    amount_label="Amount to credit",
    include_transaction_ids=True,
    multiple_games=False,
):
    def safe(value):
        return str(value).strip() if value not in (None, "") else "-"

    logger.debug(
        "Writing player info — Player ID: %s, Screen name: %s",
        safe(fields.get("player_id")),
        safe(fields.get("screen_name")),
    )
    casino_line = safe(fields.get("casino_display"))
    if "(" in casino_line:
        casino_line = casino_line.split("(")[0].strip()
    file.write(f"Casino: {casino_line}\n")
    file.write(f"Brand ID: {safe(fields.get('brand_id'))}\n")
    file.write(f"Skin ID: {safe(fields.get('skin_id'))}\n")
    file.write(f"Player ID: {safe(fields.get('player_id'))}\n")
    file.write(f"Screen name: {safe(fields.get('screen_name'))}\n")
    if multiple_games:
        file.write(f"Game IDs : {safe(fields.get('player_game_id'))}\n")
    else:
        file.write(f"Player Game ID: {safe(fields.get('player_game_id'))}\n")
    txn = fields.get("transaction_ids")
    if include_transaction_ids and not is_empty(txn):
        txn_clean = sanitize_transaction_ids_for_letter(txn)
        if txn_clean:
            file.write(f"Transaction ID(s): {txn_clean}\n")
    file.write(
        f"Amount of stake: {format_stake_for_letter(fields.get('stake'))} {safe(fields.get('currency'))}\n"
    )
    file.write(f"{amount_label}: {safe(fields.get('refund_display'))} {safe(fields.get('currency'))}\n\n")


def _row_fields(ws, row_idx, colmap):
    def gv(key):
        return _cell(ws, row_idx, colmap, key)

    refund_raw = gv("player_refund")
    stake_raw = gv("player_stake")
    casino_raw = gv("casino_name")
    return {
        "casino_display": casino_raw,
        "brand_id": gv("brand_id"),
        "skin_id": gv("skin_id"),
        "player_id": gv("player_id"),
        "screen_name": gv("screen_name"),
        "player_game_id": gv("player_game_id"),
        "currency": gv("currency"),
        "stake": stake_raw,
        "refund_raw": refund_raw,
        "transaction_ids": gv("transaction_ids"),
    }


def construct_text(
    file_name,
    credit_rows,
    debit_rows,
    ws,
    colmap,
    ft_keys,
    tx_keys,
    multiple_games,
    fullName,
):
    casino_name = os.path.splitext(os.path.basename(file_name))[0]
    ckey = clean_casino_key(casino_name)
    is_ft = ckey in ft_keys
    include_tx = bool(multiple_games) and (ckey in tx_keys)
    logger.info(
        "Constructing text for '%s' — %d credit row(s), %d debit row(s)",
        casino_name,
        len(credit_rows),
        len(debit_rows),
    )
    with open(file_name, "a", encoding="utf-8") as file:
        if credit_rows:
            logger.debug("Casino '%s' FT status: %s", casino_name, is_ft)
            credit_header = (
                "\nPlease note that the following players were credited according to the correct outcome of the game:\n\n"
                if is_ft
                else "\nPlease decide whether you would like to proceed with the following transactions to the players in order to correct the game outcome:\n\n"
            )
            file.write(credit_header)
            credit_amount_label = "Amount credited" if is_ft else "Amount to credit"
            for row_idx in credit_rows:
                fdict = _row_fields(ws, row_idx, colmap)
                _kind, mag = payout_refund_kind_and_amount(fdict["refund_raw"])
                fdict["refund_display"] = format_amount_2dp(mag)
                write_player_info(
                    file,
                    fdict,
                    amount_label=credit_amount_label,
                    include_transaction_ids=include_tx,
                    multiple_games=multiple_games,
                )
        if debit_rows:
            logger.debug("Writing %d debit row(s) for casino '%s'", len(debit_rows), casino_name)
            file.write(
                "\nPlease decide if you would like to debit the following customer(s) in order to correct the game outcome:\n\n"
            )
            for row_idx in debit_rows:
                fdict = _row_fields(ws, row_idx, colmap)
                _kind, mag = payout_refund_kind_and_amount(fdict["refund_raw"])
                fdict["refund_display"] = format_amount_2dp(mag)
                write_player_info(
                    file,
                    fdict,
                    amount_label="Amount to debit",
                    include_transaction_ids=include_tx,
                    multiple_games=multiple_games,
                )
        file.write("\nWe apologize for the inconvenience.\n\nBest regards,\n\n")
        file.write(f"{fullName} | Service Support Specialist\n")
    logger.debug("Finished writing file: %s", file_name)


def scanCasinos(excelFile, require_transaction_ids=False):
    logger.debug("Scanning casinos from file: %s", excelFile)
    wb = load_workbook(excelFile, data_only=True)
    try:
        ws, colmap, err = select_payout_worksheet(wb, multiple_games=bool(require_transaction_ids))
        if err:
            logger.warning("scanCasinos: %s", err)
            return []
        casinos = []
        seen = set()
        for r in range(2, (ws.max_row or 0) + 1):
            c = _cell(ws, r, colmap, "casino_name")
            s = _cell(ws, r, colmap, "screen_name")
            p = _cell(ws, r, colmap, "player_id")
            if is_casino_header_row(c, s, p):
                name = str(c).strip()
                if name not in seen:
                    seen.add(name)
                    casinos.append(name)
            elif is_player_data_row(c, s, p) and not is_empty(c):
                name = str(c).strip()
                if name not in seen:
                    seen.add(name)
                    casinos.append(name)
        logger.info("scanCasinos complete - %d casino(s) found in '%s'", len(casinos), excelFile)
        return casinos
    finally:
        wb.close()


def generateDescriptions(
    excelFile,
    funds_transfer_casinos,
    fullName,
    description,
    require_transaction_ids=False,
    transaction_ids_casinos=None,
):
    """
    excelFile : str
        Path to the Excel file containing the refund data.

    funds_transfer_casinos : list[str]
        Casinos that use funds-transfer credit wording.

    transaction_ids_casinos : list[str] | None
        In multiple-games mode, casinos for which Transaction ID(s) lines are written.
        None or empty means none.

    fullName : str
        Full name of SSS

    description : str
        Description for the payout

    require_transaction_ids : bool
        True for multiple-games mode (sheet need not be named Per Game).

    Returns -> A randomly generated folder name containing all produced .txt files.
    """
    logger.info("Starting generateDescriptions — file: %s, agent: %s", excelFile, fullName)
    wb = load_workbook(excelFile)
    try:
        ws, colmap, err = select_payout_worksheet(wb, multiple_games=bool(require_transaction_ids))
        if err:
            raise ValueError(err)

        multiple_games = bool(require_transaction_ids)
        ft_keys = frozenset(clean_casino_key(c) for c in funds_transfer_casinos if c)
        tx_list = transaction_ids_casinos if transaction_ids_casinos is not None else []
        tx_keys = frozenset(clean_casino_key(c) for c in tx_list if c)

        folder_name = secrets.token_hex(10)
        os.makedirs(f"{factoryFolder}/{folder_name}", exist_ok=True)
        logger.debug("Created output folder: Documents/factory/%s", folder_name)

        current_casino = None
        credit_rows = []
        debit_rows = []
        casinos_processed = 0
        file_name = None
        casino_col = colmap["casino_name"]

        for row_idx in range(2, ws.max_row + 2):
            c = _cell(ws, row_idx, colmap, "casino_name")
            s = _cell(ws, row_idx, colmap, "screen_name")
            p = _cell(ws, row_idx, colmap, "player_id")
            refund_cell = _cell(ws, row_idx, colmap, "player_refund")
            refund_kind, _refund_mag = payout_refund_kind_and_amount(refund_cell)

            if is_row_end(c, s, p):
                if current_casino:
                    logger.debug("Empty row at %d, finalizing last casino '%s'", row_idx, current_casino)
                    if (not credit_rows) and (not debit_rows):
                        logger.warning("No credit or debit found for %s, deleting .TXT", current_casino)
                        os.remove(file_name)
                    else:
                        construct_text(
                            file_name,
                            credit_rows,
                            debit_rows,
                            ws,
                            colmap,
                            ft_keys,
                            tx_keys,
                            multiple_games,
                            fullName,
                        )
                    casinos_processed += 1
                    current_casino = None
                    file_name = None
                    credit_rows = []
                    debit_rows = []
                    break
                # Leading blank rows before the first casino (scanCasinos skips these; loop must too)
                continue

            if is_casino_header_row(c, s, p):
                if current_casino:
                    logger.debug("Casino boundary hit at row %d, closing '%s'", row_idx, current_casino)
                    if (not credit_rows) and (not debit_rows):
                        logger.warning("No credit or debit found for %s, deleting .TXT", current_casino)
                        os.remove(file_name)
                    else:
                        construct_text(
                            file_name,
                            credit_rows,
                            debit_rows,
                            ws,
                            colmap,
                            ft_keys,
                            tx_keys,
                            multiple_games,
                            fullName,
                        )
                    casinos_processed += 1
                current_casino = str(c).strip()
                credit_rows = []
                debit_rows = []
                logger.info("New casino detected at row %d: '%s'", row_idx, current_casino)
                file_name = new_casino(current_casino, folder_name, description)
                continue

            if is_player_data_row(c, s, p):
                row_casino = str(c).strip() if not is_empty(c) else None
                if row_casino:
                    if current_casino is None:
                        current_casino = row_casino
                        file_name = new_casino(current_casino, folder_name, description)
                    elif row_casino != current_casino:
                        if file_name:
                            if (not credit_rows) and (not debit_rows):
                                logger.warning("No credit or debit found for %s, deleting .TXT", current_casino)
                                os.remove(file_name)
                            else:
                                construct_text(
                                    file_name,
                                    credit_rows,
                                    debit_rows,
                                    ws,
                                    colmap,
                                    ft_keys,
                                    tx_keys,
                                    multiple_games,
                                    fullName,
                                )
                            casinos_processed += 1
                        current_casino = row_casino
                        credit_rows = []
                        debit_rows = []
                        file_name = new_casino(current_casino, folder_name, description)
                elif not current_casino:
                    logger.warning("Row %d — player row encountered before any casino header, skipping", row_idx)
                    continue
                else:
                    ws.cell(row=row_idx, column=casino_col).value = current_casino

                if refund_kind == "credit":
                    logger.debug("Row %d — credit row", row_idx)
                    credit_rows.append(row_idx)
                elif refund_kind == "debit":
                    logger.debug("Row %d — debit row", row_idx)
                    debit_rows.append(row_idx)
                else:
                    logger.warning("Row %d — player row with zero or unparseable refund, skipping", row_idx)

        if current_casino and file_name:
            logger.debug("End of sheet, finalizing last casino '%s'", current_casino)
            if (not credit_rows) and (not debit_rows):
                logger.warning("No credit or debit found for %s, deleting .TXT", current_casino)
                os.remove(file_name)
            else:
                construct_text(
                    file_name,
                    credit_rows,
                    debit_rows,
                    ws,
                    colmap,
                    ft_keys,
                    tx_keys,
                    multiple_games,
                    fullName,
                )
            casinos_processed += 1

        logger.info(
            "generateDescriptions complete — %d casino(s) processed, folder: %s",
            casinos_processed,
            folder_name,
        )
        return folder_name
    finally:
        wb.close()

def formatCasinoNames(excelFile):
    """
    Bulk / multiple-games version.
    
    - Ignores 'Per Game' sheets entirely
    - Uses header mapping for casino_name
    - Assumes Column 1 = Casino ID
    - Appends → "Name-ID"
    """

    logger.debug("Appending casino IDs to names (bulk mode) in file: %s", excelFile)

    wb = load_workbook(excelFile)
    try:
        # Only consider non–Per Game sheets
        sheetnames = [s for s in wb.sheetnames if not _is_per_game_sheet_title(s)]

        if not sheetnames:
            raise ValueError("No valid bulk worksheet found (only 'Per Game' present).")

        for name in sheetnames:
            ws = wb[name]

            colmap = build_column_map(ws, header_row=1)

            # Require at least casino_name to proceed
            if "casino_name" not in colmap:
                logger.debug("Skipping sheet '%s' — no casino_name column", name)
                continue

            casino_name_col = colmap["casino_name"]
            casino_id_col = 1  # fixed

            for row in range(2, (ws.max_row or 0) + 1):
                c = _cell(ws, row, colmap, "casino_name")
                s = _cell(ws, row, colmap, "screen_name")
                p = _cell(ws, row, colmap, "player_id")

                if not is_player_data_row(c, s, p):
                    continue

                casino_id = ws.cell(row=row, column=casino_id_col).value
                casino_name = ws.cell(row=row, column=casino_name_col).value

                if is_empty(casino_id) or is_empty(casino_name):
                    continue

                ws.cell(row=row, column=casino_name_col).value = (
                    f"{str(casino_name).strip()}-{str(casino_id).strip()}"
                )

        wb.save(excelFile)
        logger.info("Bulk casino names updated with IDs: %s", excelFile)

    finally:
        wb.close()
