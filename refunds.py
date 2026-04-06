"""
Refund letter generation from Excel.

Supports:
  - Single game: data on the \"Per Game\" sheet, block layout (casino header row, then player
    rows with empty casino column).
  - Multiple games: first worksheet in the workbook (sheet index 0), same as EzBulk's
    pd.read_excel(path) — bulk exports often omit a tab named \"Per Game\".

Spreadsheets use human-readable headers (e.g. \"Casino Name\", \"Screen name\"); we accept
common aliases (including legacy snake_case) via resolve_column_names().

Multiple-games mode can include \"Transaction IDs\" and per-casino toggles for whether to list
those IDs and whether the letter uses the funds-transfer (FT) wording and filename.
Single-game flow does not emit transaction ID lines even if the column exists.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, FrozenSet, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

logger = logging.getLogger(__name__)

logger.debug("REFUNDS module loaded")

# Output root for refund runs; keep in sync with backend.sendPayouts (TICKET_FACTORY_REFUND_DIR).
FACTORY_REFUND_DIR_ENV = "TICKET_FACTORY_REFUND_DIR"


def get_refund_output_root() -> Path:
    return Path(os.environ.get(FACTORY_REFUND_DIR_ENV, "/factory"))


def refund_output_dir(folder_name: str) -> Path:
    """Absolute path to a completed run folder (for opening in the file manager)."""
    return get_refund_output_root() / folder_name


def make_refund_run_folder_name() -> str:
    """
    Folder name = local date + time when the run starts (filesystem-safe).
    If the same second collides, appends _2, _3, ...
    """
    root = get_refund_output_root()
    base = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    candidate = base
    n = 1
    while (root / candidate).exists():
        n += 1
        candidate = f"{base}_{n}"
    return candidate

# ---------------------------------------------------------------------------
# Sheet and column conventions (Excel uses Title Case / EzBulk-style labels)
# ---------------------------------------------------------------------------

# Single-game exports from internal tools use this sheet name.
PER_GAME_SHEET = "Per Game"


def read_refund_dataframe(excel_file: str, payout_mode: str) -> pd.DataFrame:
    """
    Load the worksheet that contains refund rows.

    - **single**: Read only ``Per Game``. Single-game layouts are published on that tab; if it is
      missing, validation fails (expected for that pipeline).

    - **multiple**: Read the **first sheet** (``sheet_name=0``), matching **EzBulk**, which calls
      ``pd.read_excel(path)`` without a sheet name. Bulk workbooks (e.g. bulk_cancel exports)
      usually put data on the first tab and do not name it ``Per Game``.
    """
    if payout_mode == "multiple":
        logger.debug("Reading first worksheet (bulk / EzBulk-style) from %s", excel_file)
        return pd.read_excel(excel_file, sheet_name=0, header=0)
    logger.debug("Reading %r worksheet from %s", PER_GAME_SHEET, excel_file)
    return pd.read_excel(excel_file, sheet_name=PER_GAME_SHEET, header=0)

# Each standard column name -> acceptable aliases found in real workbooks (order = preference).
# First alias is the canonical header we normalize toward internally.
COLUMN_ALIASES: dict[str, Tuple[str, ...]] = {
    "Casino Name": ("Casino Name", "casino_name"),
    "Screen name": ("Screen name", "screen_name"),
    "Player ID": ("Player ID", "External Player ID", "extplayerid"),
    "Currency": ("Currency", "Player Currency", "currency"),
    "Total Bet": ("Total Bet", "Player Stake", "stake"),
    "Total Credit/Debit": ("Total Credit/Debit", "Player Refund", "total_refund"),
    "Brand ID": ("Brand ID", "brand_id"),
    "Skin ID": ("Skin ID", "skin_id"),
    "Player Game ID": ("Player Game ID", "player_game_id"),
    # Bulk exports often carry round / ticket identifiers; single-game Per Game sheets may omit this.
    "Transaction IDs": ("Transaction IDs", "transactions", "Transaction ID"),
}

REQUIRED_COLUMNS_SINGLE = (
    "Casino Name",
    "Screen name",
    "Player ID",
    "Currency",
    "Total Bet",
    "Total Credit/Debit",
)

REQUIRED_COLUMNS_MULTIPLE = REQUIRED_COLUMNS_SINGLE


# ---------- Small helpers ----------


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    return str(value).strip() == ""


def _strip_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """Trim whitespace on header labels so matching is forgiving."""
    out = df.copy()
    out.columns = [str(c).strip() if c is not None else "" for c in out.columns]
    return out


def resolve_column_names(df: pd.DataFrame) -> pd.DataFrame:
    """
    Rename columns to the canonical EzBulk-style labels (e.g. \"Casino Name\").
    The first matching alias wins; unmatched columns are left as-is.
    """
    df = _strip_column_names(df)
    used_targets: set[str] = set()
    rename_map: dict[str, str] = {}

    for standard, aliases in COLUMN_ALIASES.items():
        if standard in df.columns:
            used_targets.add(standard)
            continue
        for alt in aliases:
            if alt in df.columns:
                rename_map[alt] = standard
                break

    if rename_map:
        df = df.rename(columns=rename_map)
    return df


def required_columns_present(df: pd.DataFrame, for_multiple: bool) -> Tuple[bool, List[str]]:
    """Return (ok, missing_standard_names)."""
    _ = for_multiple  # same set today; kept for future divergence
    missing = [c for c in REQUIRED_COLUMNS_SINGLE if c not in df.columns]
    return (not missing, missing)


def clean_casino_display(name: Any) -> str:
    """
    Strip trailing \" (id)\" suffix, e.g. 'Atlas.br (atlasbr000000001)' -> 'Atlas.br'.
    Matches EzBulk.normalize_casino_names behavior.
    """
    if name is None or (isinstance(name, float) and pd.isna(name)):
        return ""
    s = str(name).strip()
    match = re.match(r"^(.*?)(\s*\([^)]*\))\s*$", s)
    if match:
        return match.group(1).strip()
    return s


def convert_stake_to_float(value: Any) -> float:
    """Parse stake / bet amounts with comma/dot thousands rules (EzBulk-style)."""
    try:
        if isinstance(value, (int, float)) and not (isinstance(value, float) and pd.isna(value)):
            return float(value)
        s = str(value).strip()
        if not s or s.lower() in {"nan", "none"}:
            return 0.0
        cleaned = re.sub(r"[^0-9,.-]", "", s)
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(",", "")
        elif "," in cleaned and "." not in cleaned:
            cleaned = cleaned.replace(",", ".")
        return float(cleaned)
    except (ValueError, TypeError):
        logger.warning("Could not parse stake value: %r", value)
        return 0.0


def extract_numeric_refund(total_refund: Any) -> float:
    """
    Signed amount: positive = credit, negative = debit.
    Honors explicit 'credit' / 'debit' words in the cell when present (EzBulk parity).
    """
    try:
        s = str(total_refund).strip().lower()
        if not s or s in {"nan", "none"} or (isinstance(total_refund, float) and pd.isna(total_refund)):
            return 0.0
        sign = -1.0 if s.startswith("-") else 1.0
        cleaned = re.sub(r"[^0-9,.-]", "", s)
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(",", "")
        elif "," in cleaned and "." not in cleaned:
            cleaned = cleaned.replace(",", ".")
        match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
        if not match:
            return 0.0
        number = float(match.group()) * sign
        if "credit" in s:
            return abs(number)
        if "debit" in s:
            return -abs(number)
        return number
    except (ValueError, AttributeError) as e:
        logger.warning("Error parsing Total Credit/Debit %r: %s", total_refund, e)
        return 0.0


def format_transaction_ids(raw: Any) -> str:
    """Normalize transaction cell to 'id1, id2' text (EzBulk-style)."""
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return ""
    if isinstance(raw, list):
        return ", ".join(str(x).strip() for x in raw)
    s = str(raw).strip()
    s = s.replace("[", "").replace("]", "").replace("'", "")
    parts = [p.strip() for p in s.split(",") if p.strip()]
    return ", ".join(parts)


def _player_id_mask(df: pd.DataFrame) -> pd.Series:
    """Row has at least one of Screen name or Player ID populated."""
    has_screen = df["Screen name"].notna() & (df["Screen name"].astype(str).str.strip() != "")
    has_pid = df["Player ID"].notna() & (df["Player ID"].astype(str).str.strip() != "")
    return has_screen | has_pid


def prepare_single_game_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Block layout: forward-fill \"Casino Name\" and keep only player rows.
    Drops casino-only subtotal/header lines with no player identifiers.
    """
    out = df.copy()
    out["Casino Name"] = out["Casino Name"].ffill()
    out = out[_player_id_mask(out)]
    return out


def prepare_multiple_games_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Flat layout: every player row must carry a casino name."""
    out = df.copy()
    out = out[out["Casino Name"].notna() & (out["Casino Name"].astype(str).str.strip() != "")]
    out = out[_player_id_mask(out)]
    return out


def casino_names_in_order(df: pd.DataFrame) -> List[str]:
    """First-seen order of cleaned casino names (for UI checkboxes)."""
    seen: set[str] = set()
    ordered: List[str] = []
    for raw in df["Casino Name"]:
        cleaned = clean_casino_display(raw)
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            ordered.append(cleaned)
    return ordered


# ---------- Validation / scan (used by main.py) ----------


def validate_excel_file(excel_file: str, payout_mode: str) -> Tuple[bool, str]:
    """
    Returns (ok, detail). detail is empty when ok; otherwise a short message for the UI
    (missing columns, unreadable workbook, sheet not found, etc.).
    """
    logger.debug("Validating Excel file: %s (mode=%s)", excel_file, payout_mode)
    try:
        df = read_refund_dataframe(excel_file, payout_mode)
    except Exception as e:
        logger.warning("Could not read %s: %s", excel_file, e)
        return False, str(e)

    df = resolve_column_names(df)
    ok, missing = required_columns_present(df, payout_mode == "multiple")
    if not ok:
        msg = "Missing column(s): " + ", ".join(missing)
        logger.warning("Excel validation failed — %s", msg)
        return False, msg

    logger.info("Excel file is valid: %s", excel_file)
    return True, ""


def isExcelValid(excel_file: str, payout_mode: str = "single") -> bool:
    """
    True if the relevant worksheet is readable and required columns exist after alias mapping.

    Sheet choice follows :func:`read_refund_dataframe` (``Per Game`` vs first sheet).
    For a user-visible reason when validation fails, use :func:`validate_excel_file`.
    """
    ok, _ = validate_excel_file(excel_file, payout_mode)
    return ok


def scanCasinos(excel_file: str, payout_mode: str = "single") -> List[str]:
    """
    Return cleaned casino names in first-seen order for the payouts checkboxes.
    """
    logger.debug("Scanning casinos from file: %s (mode=%s)", excel_file, payout_mode)
    df = read_refund_dataframe(excel_file, payout_mode)
    df = resolve_column_names(df)
    ok, missing = required_columns_present(df, payout_mode == "multiple")
    if not ok:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")

    if payout_mode == "single":
        df = prepare_single_game_dataframe(df)
    else:
        df = prepare_multiple_games_dataframe(df)

    names = casino_names_in_order(df)
    logger.info("scanCasinos complete — %d casino(s) in '%s'", len(names), excel_file)
    return names


# ---------- TXT generation ----------


def new_casino_file(
    casino_name: str,
    output_dir: Path,
    description: str,
    funds_transfer: bool,
    paragraph_after_reason: Optional[str] = None,
) -> Path:
    """
    Create the intro section; returns path. FT casinos use 'FT - {name}.txt' (EzBulk parity).

    Letter wording for FT vs non-FT (credits/debits, Amount credited vs to credit) matches EzBulk
    for both single and multiple games; backend.sendPayouts strips the 'FT - ' filename prefix when
    resolving BODATA from casinos.csv.

    For multiple-games bulk payouts, paragraph_after_reason is inserted once after the situation
    text and before the credit/debit body (e.g. affected game id/time range).
    """
    base = f"FT - {casino_name}" if funds_transfer else casino_name
    file_path = output_dir / f"{base}.txt"
    logger.debug("Creating file for casino '%s' at %s", casino_name, file_path)
    with open(file_path, "w", encoding="utf-8") as file:
        file.write("Dear Casino Team,\n\n")
        file.write("We would like to inform you about the following situation:\n\n")
        file.write(f"{description}\n\n")
        if paragraph_after_reason and str(paragraph_after_reason).strip():
            file.write(f"{paragraph_after_reason.strip()}\n\n")
    logger.info("Created casino file: %s", file_path)
    return file_path


def _safe_cell(row: pd.Series, column: str) -> str:
    if column not in row.index:
        return "-"
    val = row[column]
    if is_empty(val):
        return "-"
    return str(val).strip()


def write_player_block(
    file,
    row: pd.Series,
    casino_label: str,
    *,
    include_transaction_ids: bool,
    amount_label: str,
    refund_display: str,
) -> None:
    """
    Write one player section. Transaction IDs appear only when include_transaction_ids is True
    (multiple-games mode + per-casino checkbox + column present).
    """
    file.write(f"\nCasino: {casino_label}\n")

    # Optional Brand / Skin when the workbook includes those columns (legacy Per Game layout).
    if "Brand ID" in row.index and not is_empty(row["Brand ID"]):
        file.write(f"Brand ID: {_safe_cell(row, 'Brand ID')}\n")
    if "Skin ID" in row.index and not is_empty(row["Skin ID"]):
        file.write(f"Skin ID: {_safe_cell(row, 'Skin ID')}\n")

    file.write(f"Player ID: {_safe_cell(row, 'Player ID')}\n")
    file.write(f"Screen name: {_safe_cell(row, 'Screen name')}\n")

    if "Player Game ID" in row.index and not is_empty(row["Player Game ID"]):
        file.write(f"Player Game ID: {_safe_cell(row, 'Player Game ID')}\n")

    if include_transaction_ids and "Transaction IDs" in row.index:
        tx = format_transaction_ids(row["Transaction IDs"])
        if tx:
            file.write(f"Transactions ID(s): {tx}\n")

    cur = _safe_cell(row, "Currency")
    stake = convert_stake_to_float(row["Total Bet"])
    file.write(f"Amount of stake: {stake:.2f} {cur}\n")
    file.write(f"{amount_label}: {refund_display} {cur}\n\n")


def append_letters_for_casino(
    file_name: str | Path,
    credit_rows: pd.DataFrame,
    debit_rows: pd.DataFrame,
    *,
    funds_transfer: bool,
    include_transaction_ids: bool,
    full_name: str,
) -> None:
    """
    Append credit and debit sections using EzBulk-style wording for FT vs normal credit blocks.
    """
    with open(Path(file_name), "a", encoding="utf-8") as file:
        if not credit_rows.empty:
            if funds_transfer:
                file.write(
                    "\nPlease note that the following players were credited according to "
                    "the correct outcome of the game:\n"
                )
            else:
                file.write(
                    "\nPlease decide whether you would like to proceed with the following "
                    "transactions to the players in order to correct the game outcome:\n"
                )
            for _, row in credit_rows.iterrows():
                amt = extract_numeric_refund(row["Total Credit/Debit"])
                write_player_block(
                    file,
                    row,
                    casino_label=clean_casino_display(row["Casino Name"]),
                    include_transaction_ids=include_transaction_ids,
                    amount_label="Amount credited" if funds_transfer else "Amount to credit",
                    refund_display=f"{abs(amt):.2f}",
                )

        if not debit_rows.empty:
            file.write(
                "\nPlease decide if you would like to debit the following customer(s) "
                "in order to correct the game outcome:\n"
            )
            for _, row in debit_rows.iterrows():
                amt = extract_numeric_refund(row["Total Credit/Debit"])
                write_player_block(
                    file,
                    row,
                    casino_label=clean_casino_display(row["Casino Name"]),
                    include_transaction_ids=include_transaction_ids,
                    amount_label="Amount to debit",
                    refund_display=f"{abs(amt):.2f}",
                )

        file.write("\nWe apologize for the inconvenience.\n\nBest regards,\n\n")
        file.write(f"{full_name} | Service Support Specialist\n")


def generateDescriptions(
    excel_file: str,
    funds_transfer_casinos: Sequence[str],
    full_name: str,
    description: str,
    *,
    payout_mode: str = "single",
    transaction_ids_casinos: Optional[Iterable[str]] = None,
    paragraph_after_reason: Optional[str] = None,
) -> str:
    """
    Build per-casino .txt files under {TICKET_FACTORY_REFUND_DIR}/<local-date_time>/.

    Returns the folder name (e.g. 2026-04-06_17-30-45). Override root with env
    TICKET_FACTORY_REFUND_DIR (default /factory). Pass the returned name to backend.sendPayouts.

    funds_transfer_casinos:
        Casino names (as shown in the UI) that use FT filename prefix and FT credit wording.

    payout_mode:
        \"single\" — block layout; transaction ID column is never written.
        \"multiple\" — flat rows; transaction IDs are written only for casinos listed in
        transaction_ids_casinos.

    transaction_ids_casinos:
        Subset of casinos for which \"Transactions ID(s):\" lines are included (multiple mode only).

    Excel source:
        Uses :func:`read_refund_dataframe` — **single** = ``Per Game`` tab; **multiple** = first sheet.

    paragraph_after_reason:
        Optional extra paragraph inserted after the situation/reason block and before player lines
        (used for multiple games: affected game id/time range).
    """
    if payout_mode not in ("single", "multiple"):
        raise ValueError(f"Invalid payout_mode: {payout_mode!r}")

    tx_set: FrozenSet[str] = frozenset()
    if transaction_ids_casinos is not None:
        tx_set = frozenset(clean_casino_display(c).lower() for c in transaction_ids_casinos if c)

    ft_set: FrozenSet[str] = frozenset(clean_casino_display(c).lower() for c in funds_transfer_casinos if c)

    logger.info(
        "Starting generateDescriptions — file: %s, agent: %s, mode: %s",
        excel_file,
        full_name,
        payout_mode,
    )

    df = read_refund_dataframe(excel_file, payout_mode)
    df = resolve_column_names(df)
    ok, missing = required_columns_present(df, payout_mode == "multiple")
    if not ok:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")

    if payout_mode == "single":
        df = prepare_single_game_dataframe(df)
        # Single-game letters never list transaction IDs, even if the column exists in the sheet.
        mode_includes_tx = False
    else:
        df = prepare_multiple_games_dataframe(df)
        mode_includes_tx = True

    df["_casino_clean"] = df["Casino Name"].map(clean_casino_display)
    df["_refund_val"] = df["Total Credit/Debit"].map(extract_numeric_refund)

    folder_name = make_refund_run_folder_name()
    output_dir = get_refund_output_root() / folder_name
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.debug("Created output folder: %s", output_dir)

    casinos_processed = 0

    for casino_clean, group in df.groupby("_casino_clean", sort=False):
        if not str(casino_clean).strip():
            continue

        key_lower = str(casino_clean).strip().lower()
        is_ft = key_lower in ft_set
        include_tx = mode_includes_tx and key_lower in tx_set

        credit_rows = group[group["_refund_val"] > 0]
        debit_rows = group[group["_refund_val"] < 0]

        if credit_rows.empty and debit_rows.empty:
            logger.warning("No credit or debit rows for casino %r — skipping file", casino_clean)
            continue

        path = new_casino_file(
            str(casino_clean),
            output_dir,
            description,
            is_ft,
            paragraph_after_reason=paragraph_after_reason,
        )
        append_letters_for_casino(
            path,
            credit_rows,
            debit_rows,
            funds_transfer=is_ft,
            include_transaction_ids=include_tx,
            full_name=full_name,
        )
        casinos_processed += 1

    logger.info(
        "generateDescriptions complete — %d casino(s) processed, folder: %s",
        casinos_processed,
        folder_name,
    )
    return folder_name
