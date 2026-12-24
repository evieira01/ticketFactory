"""Helpdesk (TTS) dealer list → Desktop/helpdesk_gps.xlsx. Dev only.

TFA fetches the list inside the logged-in browser and posts the JSON here.
No Helpdesk cookies or session values ever reach Ticket Factory.
A successful save is remembered for that calendar day. A failed save is not.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
from datetime import date
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

XLSX_NAME = "helpdesk_gps.xlsx"
STAMP_NAME = "tts_gps.json"
_VALUE_KEYS = ("value", "id", "dealerId", "dealerIdCard", "idCard", "key", "code")
_TEXT_KEYS = ("text", "name", "fullName", "dealerName", "displayName", "label")

_gp_lock = threading.Lock()
_gp_names: dict[str, str] = {}


def is_dev() -> bool:
    """True when Ticket Factory runs from source rather than the packaged exe."""
    return not getattr(sys, "frozen", False)


def _pick(record: dict, keys: tuple[str, ...]) -> Optional[str]:
    return next((k for k in keys if record.get(k) not in (None, "")), None)


def _is_scalar(value: Any) -> bool:
    return not isinstance(value, (dict, list))


def _records(data: Any) -> list:
    """Flatten wrappers / groups down to dealer records or (value, text) pairs."""
    if isinstance(data, dict):
        if _pick(data, _VALUE_KEYS) and _pick(data, _TEXT_KEYS):
            return [data]
        if data and all(_is_scalar(v) for v in data.values()):
            return list(data.items())  # {"77345": "Name", ...}
        return [r for v in data.values() if isinstance(v, (dict, list)) for r in _records(v)]
    if isinstance(data, list):
        if len(data) == 2 and all(_is_scalar(v) for v in data):
            return [tuple(data)]
        out: list = []
        for item in data:
            if isinstance(item, dict):
                out.append(item)
            elif isinstance(item, list):
                out.extend(_records(item))
        return out
    return []


def dealer_table(data: Any) -> tuple[list[str], list[list]]:
    """(headers, rows). Value/Text when recognised, otherwise every raw column."""
    records = _records(data)
    rows: list[list] = []
    for record in records:
        if isinstance(record, tuple):
            rows.append([str(record[0]), str(record[1])])
            continue
        value_key, text_key = _pick(record, _VALUE_KEYS), _pick(record, _TEXT_KEYS)
        if not value_key or not text_key:
            break
        rows.append([str(record[value_key]), str(record[text_key])])
    else:
        return ["Value", "Text"], rows

    dicts = [r for r in records if isinstance(r, dict)]
    headers = list(dict.fromkeys(k for r in dicts for k in r))
    logger.warning("TTS dealer list has unrecognised fields: %s", headers)
    return headers, [
        [v if _is_scalar(v) else json.dumps(v, ensure_ascii=False) for v in (r.get(h) for h in headers)]
        for r in dicts
    ]


def today() -> str:
    return date.today().isoformat()


def stamp_path() -> Path:
    return Path.home() / "Documents" / "factory" / STAMP_NAME


def saved_today(folder: Path) -> bool:
    """True only after a successful dump written for today's date."""
    stamp = _read_stamp()
    if str(stamp.get("date") or "") != today():
        return False
    return (folder / XLSX_NAME).is_file()


def _read_stamp() -> dict:
    path = stamp_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_stamp(count: int) -> None:
    path = stamp_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"date": today(), "count": count, "ok": True}, indent=2) + "\n",
        encoding="utf-8",
    )


def _norm_name(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def ids_for_name(name: str, xlsx: Path) -> list[str]:
    """Dealer ids whose Text matches the scraped Game Presenter name."""
    want = _norm_name(name)
    if not want or not xlsx.is_file():
        return []
    from openpyxl import load_workbook

    wb = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        rows = wb.active.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            return []
        labels = [str(cell or "").strip() for cell in header]
        folded = [label.casefold() for label in labels]
        value_at = next((i for i, label in enumerate(folded) if label in {k.casefold() for k in _VALUE_KEYS} or label == "value"), 0)
        text_at = next((i for i, label in enumerate(folded) if label in {k.casefold() for k in _TEXT_KEYS} or label == "text"), 1 if len(labels) > 1 else 0)
        found: list[str] = []
        for row in rows:
            if not row or text_at >= len(row) or value_at >= len(row):
                continue
            if _norm_name(row[text_at]) != want:
                continue
            raw_id = row[value_at]
            if isinstance(raw_id, float) and raw_id.is_integer():
                raw_id = int(raw_id)
            dealer_id = str(raw_id or "").strip()
            if dealer_id and dealer_id not in found:
                found.append(dealer_id)
        return found
    finally:
        wb.close()


def remember_gp_name(signal_id: str, name: str) -> None:
    sid = str(signal_id or "").strip()
    cleaned = re.sub(r"\s+", " ", str(name or "").strip())
    if not sid or not cleaned:
        return
    with _gp_lock:
        _gp_names[sid] = cleaned


def gp_name_for(signal_id: str) -> str:
    sid = str(signal_id or "").strip()
    if not sid:
        return ""
    with _gp_lock:
        return _gp_names.get(sid, "")


def save_dealers(body: str, folder: Path) -> tuple[Path, int]:
    """Write the workbook; raises ValueError with a message the popup can show."""
    from openpyxl import Workbook

    try:
        data = json.loads(body)
    except (TypeError, ValueError) as e:
        raise ValueError("Helpdesk dealer list is not valid JSON") from e
    headers, rows = dealer_table(data)
    if not rows:
        raise ValueError("Helpdesk returned no dealers")

    wb = Workbook()
    ws = wb.active
    ws.title = "GPs"
    ws.append(headers)
    for row in rows:
        ws.append(row)
    path = folder / XLSX_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        wb.save(path)
    except PermissionError as e:
        raise ValueError(f"Close {XLSX_NAME} in Excel and try again") from e
    except OSError as e:
        raise ValueError(f"Could not write {XLSX_NAME}: {e}") from e
    finally:
        wb.close()
    _write_stamp(len(rows))
    logger.info("TTS dealers written: path=%s rows=%d", path, len(rows))
    return path, len(rows)
