from openpyxl import Workbook, load_workbook
import os
import re
import secrets
import logging
import shutil
import time
from collections import OrderedDict
from pathlib import Path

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
    # Multiple-games mode may append "-<casino_id>" to the exported casino label.
    # Match preferences against both the full label and the base name.
    ckey_base = ckey.rsplit("-", 1)[0] if "-" in ckey else ckey
    is_ft = (ckey in ft_keys) or (ckey_base in ft_keys)
    include_tx = bool(multiple_games) and ((ckey in tx_keys) or (ckey_base in tx_keys))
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

        casinos_processed = 0
        casino_col = colmap["casino_name"]
        casino_id_col = 1
        rows_by_casino = {}
        casino_order = []
        current_context_casino = None

        for row_idx in range(2, ws.max_row + 2):
            c = _cell(ws, row_idx, colmap, "casino_name")
            s = _cell(ws, row_idx, colmap, "screen_name")
            p = _cell(ws, row_idx, colmap, "player_id")
            refund_cell = _cell(ws, row_idx, colmap, "player_refund")
            refund_kind, _refund_mag = payout_refund_kind_and_amount(refund_cell)

            if is_row_end(c, s, p):
                continue

            if is_casino_header_row(c, s, p):
                current_context_casino = str(c).strip()
                continue

            if is_player_data_row(c, s, p):
                row_casino = str(c).strip() if not is_empty(c) else None
                effective_casino = row_casino or current_context_casino
                if not effective_casino:
                    logger.warning("Row %d — player row encountered before any casino header, skipping", row_idx)
                    continue
                if row_casino:
                    current_context_casino = row_casino
                else:
                    # Keep row fields consistent for downstream text building.
                    ws.cell(row=row_idx, column=casino_col).value = effective_casino
                effective_label = effective_casino
                if multiple_games:
                    casino_id = ws.cell(row=row_idx, column=casino_id_col).value
                    if not is_empty(casino_id):
                        effective_label = f"{str(effective_casino).strip()}-{str(casino_id).strip()}"

                bucket = rows_by_casino.get(effective_label)
                if bucket is None:
                    bucket = {"credit": [], "debit": []}
                    rows_by_casino[effective_label] = bucket
                    casino_order.append(effective_label)
                if refund_kind == "credit":
                    logger.debug("Row %d — credit row", row_idx)
                    bucket["credit"].append(row_idx)
                elif refund_kind == "debit":
                    logger.debug("Row %d — debit row", row_idx)
                    bucket["debit"].append(row_idx)
                else:
                    logger.warning("Row %d — player row with zero or unparseable refund, skipping", row_idx)

        for casino_name in casino_order:
            credit_rows = rows_by_casino[casino_name]["credit"]
            debit_rows = rows_by_casino[casino_name]["debit"]
            if (not credit_rows) and (not debit_rows):
                logger.warning("No credit or debit found for %s, skipping .TXT", casino_name)
                continue
            file_name = new_casino(casino_name, folder_name, description)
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


def detect_payout_mode(excel_file):
    """
    Auto-detect Single vs Multiple games.
    Prefers multiple-games when that validation succeeds.
    Returns (multiple_games: bool, error_message: str | None).
    """
    ok_multi, err_multi = isExcelValid(excel_file, require_transaction_ids=True)
    if ok_multi:
        return True, None
    ok_single, err_single = isExcelValid(excel_file, require_transaction_ids=False)
    if ok_single:
        return False, None
    return False, err_multi or err_single or "Could not detect payout mode."


def _split_evenly(items, n):
    """Split items into n chunks as evenly as possible (earlier chunks get remainders)."""
    if n < 1:
        raise ValueError("Number of people must be at least 1.")
    if not items:
        return [[] for _ in range(n)]
    base, rem = divmod(len(items), n)
    chunks = []
    idx = 0
    for i in range(n):
        size = base + (1 if i < rem else 0)
        chunks.append(items[idx : idx + size])
        idx += size
    return chunks


def _collect_divide_player_rows(ws, colmap):
    """Return (player_rows, max_col). Each row is {casino, values} with 1-based column values."""
    max_col = max(ws.max_column or 1, max(colmap.values()) if colmap else 1)
    rows = []
    current_casino = None
    for row_idx in range(2, (ws.max_row or 0) + 1):
        c = _cell(ws, row_idx, colmap, "casino_name")
        s = _cell(ws, row_idx, colmap, "screen_name")
        p = _cell(ws, row_idx, colmap, "player_id")
        if is_row_end(c, s, p):
            continue
        if is_casino_header_row(c, s, p):
            current_casino = str(c).strip()
            continue
        if is_player_data_row(c, s, p):
            row_casino = str(c).strip() if not is_empty(c) else None
            effective = row_casino or current_casino
            if not effective:
                logger.warning(
                    "Divide: row %d player row before any casino header, skipping",
                    row_idx,
                )
                continue
            if row_casino:
                current_casino = row_casino
            values = [ws.cell(row=row_idx, column=col).value for col in range(1, max_col + 1)]
            rows.append({"casino": effective, "values": values})
    return rows, max_col


def _write_divided_workbook(path, header_values, player_rows, sheet_name, casino_col, max_col):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31] if sheet_name else SHEET_NAME_SINGLE

    for col, val in enumerate(header_values, start=1):
        ws.cell(row=1, column=col).value = val

    by_casino = OrderedDict()
    for pr in player_rows:
        by_casino.setdefault(pr["casino"], []).append(pr)

    row_out = 2
    for casino, rows in by_casino.items():
        for col in range(1, max_col + 1):
            ws.cell(row=row_out, column=col).value = None
        ws.cell(row=row_out, column=casino_col).value = casino
        row_out += 1
        for pr in rows:
            for col in range(1, max_col + 1):
                val = pr["values"][col - 1] if col - 1 < len(pr["values"]) else None
                if col == casino_col:
                    ws.cell(row=row_out, column=col).value = None
                else:
                    ws.cell(row=row_out, column=col).value = val
            row_out += 1

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    wb.close()


def divide_refunds(excel_file, num_people, funds_transfer_casinos, output_dir=None):
    """
    Split a payout xlsx into num_people workbooks by casino/wallet.

    One unit = one casino (all of its player rows stay together).
    Normal casinos and funds-transfer casinos are split evenly across people.

    Returns dict:
      paths, multiple_games, normal_total, ft_total, counts_per_file
    Raises ValueError on validation / empty input.
    """
    try:
        n = int(num_people)
    except (TypeError, ValueError) as e:
        raise ValueError("Enter a valid number of people.") from e
    if n < 1:
        raise ValueError("Number of people must be at least 1.")

    multiple_games, detect_err = detect_payout_mode(excel_file)
    if detect_err:
        raise ValueError(detect_err)

    wb = load_workbook(excel_file, data_only=True)
    try:
        ws, colmap, err = select_payout_worksheet(wb, multiple_games=multiple_games)
        if err:
            raise ValueError(err)

        casino_col = colmap["casino_name"]
        max_col = max(ws.max_column or 1, max(colmap.values()))
        header_values = [ws.cell(row=1, column=col).value for col in range(1, max_col + 1)]
        source_sheet_name = ws.title
        player_rows, max_col = _collect_divide_player_rows(ws, colmap)
    finally:
        wb.close()

    if not player_rows:
        raise ValueError("No player refund rows found in the workbook.")

    # One refund unit = one casino/wallet (keep all player rows for that casino together).
    by_casino = OrderedDict()
    for pr in player_rows:
        by_casino.setdefault(pr["casino"], []).append(pr)

    ft_keys = frozenset(clean_casino_key(c) for c in (funds_transfer_casinos or []) if c)
    normal_casinos = []
    ft_casinos = []
    for casino, rows in by_casino.items():
        bucket = {"casino": casino, "rows": rows}
        if clean_casino_key(casino) in ft_keys:
            ft_casinos.append(bucket)
        else:
            normal_casinos.append(bucket)

    normal_chunks = _split_evenly(normal_casinos, n)
    ft_chunks = _split_evenly(ft_casinos, n)

    src = Path(excel_file)
    out_dir = Path(output_dir) if output_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = src.stem

    # Single-game payouts require the sheet to be named exactly "Per Game".
    sheet_name = SHEET_NAME_SINGLE if not multiple_games else (source_sheet_name or "Payouts")

    paths = []
    counts_per_file = []
    for i in range(n):
        assigned = list(normal_chunks[i]) + list(ft_chunks[i])
        combined_rows = []
        for bucket in assigned:
            combined_rows.extend(bucket["rows"])
        out_path = out_dir / f"{stem}_divided_{i + 1}.xlsx"
        _write_divided_workbook(
            str(out_path),
            header_values,
            combined_rows,
            sheet_name,
            casino_col,
            max_col,
        )
        paths.append(str(out_path))
        counts_per_file.append(
            {
                "path": str(out_path),
                "normal": len(normal_chunks[i]),
                "ft": len(ft_chunks[i]),
                "total": len(assigned),
            }
        )
        logger.info(
            "Divide refunds part %d/%d → %s (normal casinos=%d ft casinos=%d)",
            i + 1,
            n,
            out_path,
            len(normal_chunks[i]),
            len(ft_chunks[i]),
        )

    return {
        "paths": paths,
        "multiple_games": multiple_games,
        "normal_total": len(normal_casinos),
        "ft_total": len(ft_casinos),
        "counts_per_file": counts_per_file,
        "output_dir": str(out_dir),
    }
