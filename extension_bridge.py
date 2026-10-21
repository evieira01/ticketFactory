"""File bridge between the tfassist Chrome extension and Ticket Factory.

Inbox: ~/Documents/factory/inbox/
  signal_<gameId>.json  — new captures
  remove_<gameId>.json  — per-signal delete tombstones
  processed/            — ingested signal files

Chrome extensions can only auto-download under Downloads/, so on Windows we
also create a directory junction:
  ~/Downloads/factory/inbox  ->  ~/Documents/factory/inbox
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

_SIGNAL_RE = re.compile(r"^signal_(.+)\.json$", re.IGNORECASE)
_REMOVE_RE = re.compile(r"^remove_(.+)\.json$", re.IGNORECASE)


def _downloads_inbox_link() -> Path:
    return Path.home() / "Downloads" / "factory" / "inbox"


def _ensure_downloads_junction(target: Path) -> None:
    """Let chrome.downloads write into Documents via Downloads/factory/inbox."""
    if os.name != "nt":
        return
    link = _downloads_inbox_link()
    try:
        if link.exists():
            try:
                if link.resolve() == target.resolve():
                    return
            except OSError:
                pass
            logger.warning(
                "Downloads junction skipped; %s already exists and does not point at %s",
                link,
                target,
            )
            return
        link.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            logger.info("Created Downloads junction %s -> %s", link, target)
        else:
            logger.warning(
                "Could not create Downloads junction (%s): %s",
                result.returncode,
                (result.stderr or result.stdout or "").strip(),
            )
    except OSError as e:
        logger.warning("Could not create Downloads junction: %s", e)


def inbox_dir() -> Path:
    target = Path.home() / "Documents" / "factory" / "inbox"
    target.mkdir(parents=True, exist_ok=True)
    (target / "processed").mkdir(parents=True, exist_ok=True)
    _ensure_downloads_junction(target)
    return target


def processed_dir() -> Path:
    return inbox_dir() / "processed"


def signal_sort_key(signal: dict) -> Tuple:
    """Sort by signal `time` newest-first; unparsable last; tie-break by id."""
    ts = parse_signal_time(signal.get("time"))
    if ts is None:
        return (1, 0.0, str(signal.get("id") or ""))
    return (0, -ts.timestamp(), str(signal.get("id") or ""))


def parse_signal_time(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    formats = (
        "%Y-%m-%d %H:%M:%S UTC",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M:%S",
        "%H:%M:%S",
        "%H:%M",
    )
    for fmt in formats:
        try:
            dt = datetime.strptime(s, fmt)
            if fmt in ("%H:%M:%S", "%H:%M"):
                now = datetime.now()
                return now.replace(
                    hour=dt.hour,
                    minute=dt.minute,
                    second=getattr(dt, "second", 0),
                    microsecond=0,
                )
            return dt
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def sort_signals(signals: List[dict]) -> List[dict]:
    return sorted(signals, key=signal_sort_key)


def _read_json(path: Path) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Failed to read %s: %s", path, e)
        return None


def _safe_unlink(path: Path) -> None:
    try:
        if path.is_file():
            path.unlink()
    except OSError as e:
        logger.warning("Failed to delete %s: %s", path, e)


def delete_signal_files(signal_id: str) -> None:
    """Delete only files related to one signal id."""
    sid = str(signal_id).strip()
    if not sid:
        return
    root = inbox_dir()
    for path in (
        root / f"signal_{sid}.json",
        root / "processed" / f"signal_{sid}.json",
        root / f"remove_{sid}.json",
    ):
        _safe_unlink(path)
    logger.info("Extension signal removed: id=%s", sid)


def poll_inbox(known_ids: Optional[Set[str]] = None) -> Dict[str, Any]:
    """
    Process inbox files.
    Returns {
      "added": [signal dicts],
      "removed_ids": [str],
    }
    """
    known = set(known_ids or ())
    root = inbox_dir()
    added: list[dict] = []
    removed_ids: list[str] = []

    for path in sorted(root.glob("remove_*.json")):
        m = _REMOVE_RE.match(path.name)
        data = _read_json(path)
        sid = None
        if data and data.get("id"):
            sid = str(data["id"])
        elif m:
            sid = m.group(1)
        if sid:
            removed_ids.append(sid)
            delete_signal_files(sid)
        else:
            _safe_unlink(path)

    for path in sorted(root.glob("signal_*.json")):
        m = _SIGNAL_RE.match(path.name)
        data = _read_json(path)
        if not data:
            _safe_unlink(path)
            continue
        sid = str(data.get("id") or (m.group(1) if m else "")).strip()
        if not sid:
            _safe_unlink(path)
            continue
        if sid in known or sid in removed_ids:
            # Still move/delete so we don't re-read forever
            dest = processed_dir() / path.name
            try:
                shutil.move(str(path), str(dest))
            except OSError:
                _safe_unlink(path)
            continue
        signal = {
            "id": sid,
            "name": str(data.get("name") or "Unknown"),
            "number": str(data["number"]) if data.get("number") not in (None, "") else None,
            "time": str(data.get("time") or ""),
            "capturedAt": str(data.get("capturedAt") or ""),
        }
        added.append(signal)
        known.add(sid)
        dest = processed_dir() / path.name
        try:
            if dest.exists():
                dest.unlink()
            shutil.move(str(path), str(dest))
        except OSError as e:
            logger.warning("Could not move %s to processed: %s", path, e)
        logger.info(
            "Extension signal ingested: table=%s id=%s name=%s time=%s",
            signal.get("number"),
            sid,
            signal.get("name"),
            signal.get("time"),
        )

    return {"added": added, "removed_ids": removed_ids}


def format_payout_timestamp(signal: dict) -> Optional[str]:
    """Best-effort YYYY-MM-DD HH:MM:SS UTC for payouts fields."""
    dt = parse_signal_time(signal.get("time"))
    if dt is None:
        dt = parse_signal_time(signal.get("capturedAt"))
    if dt is None:
        return None
    if dt.tzinfo is not None:
        # normalize display as UTC-looking naive stamp
        dt = dt.replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
