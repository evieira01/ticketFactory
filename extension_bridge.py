"""File bridge between the Ticket Factory Assist (TFA) Chrome extension and Ticket Factory.

Inbox: ~/Documents/factory/inbox/
  signal_<signal-id>.json  — new captures
  remove_<signal-id>.json  — per-signal delete tombstones
  processed/            — ingested signal files (purged after 3 days)
  active_signals.json   — current Signals list (restored on TF launch; 3-day purge)
  archive.jsonl         — soft-deleted signals (kept 3 days for restore)
  tfa_removals.json     — durable TF→TFA clear queue

Local bridge on 127.0.0.1:8765 (or next free port through 8779):
  HTTP  POST /signal, /remove  (and legacy GET /health, /removals)
  WS    /ws  — push clears instantly; extension reconnects only when down

If another Windows user still has Ticket Factory open, :8765 stays theirs;
this session binds the next free port and stamps bridge.json for TFA.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import shutil
import struct
import threading
import time
import uuid
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse

import tts_dealers

logger = logging.getLogger(__name__)

_SIGNAL_RE = re.compile(r"^signal_(.+)\.json$", re.IGNORECASE)
_REMOVE_RE = re.compile(r"^remove_(.+)\.json$", re.IGNORECASE)


def _signal_record(data: dict, *, require_id: bool = True) -> Optional[dict]:
    """Normalize a signal dict for inbox / active list / archive rows."""
    if not isinstance(data, dict):
        return None
    sid = str(data.get("id") or "").strip()
    if require_id and not sid:
        return None
    out = {
        "id": sid,
        "name": str(data.get("name") or "Unknown"),
        "number": str(data["number"]) if data.get("number") not in (None, "") else None,
        "time": str(data.get("time") or ""),
        "capturedAt": str(data.get("capturedAt") or ""),
        "gameId": str(data.get("gameId") or ""),
        "ticketId": str(data.get("ticketId") or ""),
        "assigneeId": str(data.get("assigneeId") or ""),
        "gameStart": str(data.get("gameStart") or ""),
    }
    return out

BRIDGE_HOST = "127.0.0.1"
DEFAULT_BRIDGE_PORT = 8765
BRIDGE_PORT_MAX = 8779
# Active listen port (may move when another Windows user still holds 8765).
BRIDGE_PORT = DEFAULT_BRIDGE_PORT
ARCHIVE_KEEP_DAYS = 3
# Drop stale signal_*.json under inbox/ and inbox/processed/
INBOX_SIGNAL_KEEP_DAYS = 3
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

_http_server: Optional[HTTPServer] = None
_http_thread: Optional[threading.Thread] = None
_extension_removal_queue: List[str] = []
_removal_lock = threading.Lock()
_inbox_io_lock = threading.Lock()
# Payloads accepted over HTTP/WS that must reach Signals even if the inbox
# file is deleted/locked before the next poll (AV / OneDrive / race).
_pending_signal_payloads: List[dict] = []
_ws_clients: Set[Any] = set()
_ws_lock = threading.Lock()
# Offscreen probes /health then opens /ws; keep a short grace so reconnect flaps
# don't flash the Signals button offline while the socket is mid-handshake.
_EXTENSION_SEEN_GRACE_S = 12.0
_last_extension_seen = 0.0
# One full re-push per TF process (or when the active list is empty). Reconnects
# from theme toggles / SW wakes must not clear TFA's "already sent" marks again.
_full_sync_requested = False


def _mark_extension_seen() -> None:
    global _last_extension_seen
    _last_extension_seen = time.monotonic()


def _ws_accept_key(sec_key: str) -> str:
    digest = hashlib.sha1((sec_key + _WS_GUID).encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def _ws_send_text(sock, text: str) -> None:
    payload = text.encode("utf-8")
    header = bytearray([0x81])
    n = len(payload)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    sock.sendall(bytes(header) + payload)


def _ws_recv_text(sock) -> Optional[str]:
    """Read one text frame. Returns None on close / error."""
    try:
        hdr = sock.recv(2)
        if not hdr or len(hdr) < 2:
            return None
        opcode = hdr[0] & 0x0F
        masked = (hdr[1] & 0x80) != 0
        length = hdr[1] & 0x7F
        if length == 126:
            ext = sock.recv(2)
            if len(ext) < 2:
                return None
            length = struct.unpack("!H", ext)[0]
        elif length == 127:
            ext = sock.recv(8)
            if len(ext) < 8:
                return None
            length = struct.unpack("!Q", ext)[0]
        mask = b""
        if masked:
            mask = sock.recv(4)
            if len(mask) < 4:
                return None
        data = b""
        while len(data) < length:
            chunk = sock.recv(length - len(data))
            if not chunk:
                return None
            data += chunk
        if masked:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if opcode == 0x8:  # close
            return None
        if opcode == 0x9:  # ping → pong
            # echo pong
            try:
                sock.sendall(bytes([0x8A, len(data)]) + data)
            except OSError:
                return None
            return ""
        if opcode != 0x1:  # only text
            return ""
        return data.decode("utf-8", errors="replace")
    except OSError:
        return None


class _WsClient:
    __slots__ = ("sock",)

    def __init__(self, sock):
        self.sock = sock

    def send_dict(self, payload: dict) -> None:
        _ws_send_text(self.sock, json.dumps(payload))


def broadcast_ws(payload: dict) -> int:
    """Push JSON to all connected TFA clients. Returns number of successful sends."""
    dead: list = []
    sent = 0
    with _ws_lock:
        clients = list(_ws_clients)
    for client in clients:
        try:
            client.send_dict(payload)
            sent += 1
        except OSError:
            dead.append(client)
    if dead:
        with _ws_lock:
            for client in dead:
                _ws_clients.discard(client)
                try:
                    client.sock.close()
                except OSError:
                    pass
    return sent


def open_gat_in_extension(game_id: str, *, retry: bool = False) -> bool:
    """Ask TFA to open GAT in the browser where the extension is running."""
    gid = str(game_id or "").strip()
    if not gid:
        return False
    payload = {"type": "open_gat", "gameId": gid}
    if retry:
        payload["retry"] = True
    sent = broadcast_ws(payload)
    if sent:
        logger.info(
            "Asked TFA to open GAT for gameId=%s retry=%s (%s client(s))",
            gid,
            retry,
            sent,
        )
        return True
    logger.info("TFA not connected — cannot open GAT via extension for gameId=%s", gid)
    return False


def retry_gat_scrape_and_capture(game_id: str) -> bool:
    """Re-scrape Start Time and re-capture the GAT screenshot for this gameId."""
    return open_gat_in_extension(game_id, retry=True)


def request_tts_gp_scrape(signal_id: str, game_id: str = "") -> bool:
    """Ask TFA to read the Game Presenter name for this signal."""
    sid = str(signal_id or "").strip()
    if not sid or not tts_dealers.is_dev():
        return False
    sent = broadcast_ws({
        "type": "scrape_tts_gp",
        "signalId": sid,
        "gameId": str(game_id or "").strip(),
    })
    if sent:
        logger.info("Asked TFA to scrape TTS Game Presenter (signal=%s, %s client(s))", sid, sent)
        return True
    logger.info("TFA not connected — cannot scrape TTS Game Presenter for signal=%s", sid)
    return False


def request_extension_reload() -> bool:
    """Ask connected TFA to chrome.runtime.reload() after an on-disk update.

    Only sent on user action (Settings → Install/Update). Never on TF startup.
    """
    sent = broadcast_ws({"type": "reload_extension"})
    if sent:
        logger.info("Asked TFA to reload itself (%s client(s))", sent)
        return True
    logger.info("TFA not connected — cannot reload extension remotely")
    return False


def inbox_dir() -> Path:
    target = Path.home() / "Documents" / "factory" / "inbox"
    target.mkdir(parents=True, exist_ok=True)
    (target / "processed").mkdir(parents=True, exist_ok=True)
    # Avoid FileNotFoundError spam from Game/Signals GAT watches before first scrape.
    starts = target / "game_starts.json"
    if not starts.is_file():
        try:
            starts.write_text('{"starts": {}}\n', encoding="utf-8")
        except OSError:
            pass
    return target


def archive_path() -> Path:
    return inbox_dir() / "archive.jsonl"


def active_signals_path() -> Path:
    """Persisted active Signals list (survives Ticket Factory restart)."""
    return inbox_dir() / "active_signals.json"


def processed_dir() -> Path:
    return inbox_dir() / "processed"


def signal_filter_payload() -> dict:
    """Hide-list shared with Ticket Factory Settings. Signals stay stored either way."""
    import backend

    return {
        "ok": True,
        "names": backend.load_hidden_signal_names(),
    }


def save_signal_filter(data: dict) -> dict:
    """Update the shared custom name list. Each app keeps its own on/off tick."""
    import backend

    if "names" in data:
        raw = data.get("names")
        names = raw if isinstance(raw, list) else []
        backend.save_hidden_signal_names([str(name) for name in names])
    return signal_filter_payload()


def bridge_url() -> str:
    return f"http://{BRIDGE_HOST}:{BRIDGE_PORT}"


def windows_user_name() -> str:
    return (
        os.environ.get("USERNAME")
        or os.environ.get("USER")
        or Path.home().name
        or "unknown"
    )


def _norm_inbox_path(path: str) -> str:
    try:
        return str(Path(path).resolve()).replace("/", "\\").rstrip("\\").casefold()
    except (OSError, ValueError, TypeError):
        return str(path or "").replace("/", "\\").rstrip("\\").casefold()


def _probe_health(port: int) -> Optional[dict]:
    """Best-effort GET /health on a localhost port (other TF session detection)."""
    url = f"http://{BRIDGE_HOST}:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=0.4) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        return data if isinstance(data, dict) and data.get("ok") else None
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return None


def write_tfa_bridge_config() -> None:
    """Stamp host/port/inbox into the Load-unpacked TFA folder for this Windows user."""
    try:
        import tfa_install

        dest = tfa_install.install_tfa_dir()
        if not dest.is_dir():
            return
        cfg = {
            "host": BRIDGE_HOST,
            "port": BRIDGE_PORT,
            "inbox": str(inbox_dir()),
            "windowsUser": windows_user_name(),
        }
        (dest / "bridge.json").write_text(
            json.dumps(cfg, indent=2) + "\n", encoding="utf-8"
        )
    except Exception:  # noqa: BLE001
        logger.exception("Could not write TFA bridge.json")


def extension_connected() -> bool:
    """True when TFA has a live WebSocket, or hit the bridge very recently.

    Probes sockets (drops half-open ones) so a dead Chrome session cannot leave
    Signals lit forever. Grace covers the offscreen health→WS reconnect window.
    """
    if _http_server is None:
        return False
    # Ping prunes dead clients via broadcast_ws OSError handling
    if broadcast_ws({"type": "ping"}) > 0:
        _mark_extension_seen()
        return True
    return (time.monotonic() - _last_extension_seen) < _EXTENSION_SEEN_GRACE_S


def extension_client_count() -> int:
    with _ws_lock:
        return len(_ws_clients)


def save_active_signals(signals: List[dict]) -> None:
    """Write the current Signals screen list so it restores on next launch."""
    clean: list[dict] = []
    for s in signals or []:
        row = _signal_record(s)
        if row is None:
            continue
        clean.append(row)
    _write_json_file(active_signals_path(), {"signals": clean})


def load_active_signals() -> List[dict]:
    path = active_signals_path()
    if not path.is_file():
        return []
    data = _read_json(path)
    if not data:
        return []
    raw = data.get("signals")
    if not isinstance(raw, list):
        return []
    out: list[dict] = []
    for s in raw:
        row = _signal_record(s)
        if row is None or is_sos_dismissed(str(row["id"])):
            continue
        # Keep optional empty fields out of the in-memory list for older callers.
        if not row.get("gameId"):
            row.pop("gameId", None)
        if not row.get("ticketId"):
            row.pop("ticketId", None)
        if not row.get("assigneeId"):
            row.pop("assigneeId", None)
        if not row.get("gameStart"):
            row.pop("gameStart", None)
        out.append(row)
    return sort_signals(out)


def _write_json_file(path: Path, payload: dict) -> None:
    """Atomic write with lock + retries (Windows file locking / antivirus)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, indent=2) + "\n"
    with _inbox_io_lock:
        last_err: Optional[Exception] = None
        for attempt in range(6):
            tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(body)
                os.replace(str(tmp), str(path))
                return
            except OSError as e:
                last_err = e
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
                time.sleep(0.05 * (attempt + 1))
        raise last_err or OSError(f"Failed to write {path}")


def write_signal_payload(data: dict) -> Optional[Path]:
    payload = _signal_record(data or {})
    if payload is None:
        return None
    if not payload.get("capturedAt"):
        payload["capturedAt"] = datetime.now().isoformat()
    path = inbox_dir() / f"signal_{payload['id']}.json"
    _write_json_file(path, payload)
    with _inbox_io_lock:
        # Replace any earlier pending row for the same id (enrichment re-POST).
        sid = str(payload["id"])
        _pending_signal_payloads[:] = [
            row for row in _pending_signal_payloads if str(row.get("id") or "") != sid
        ]
        _pending_signal_payloads.append(dict(payload))
    logger.info("Inbox signal written: %s", path)
    return path


def write_remove_payload(signal_id: str) -> Optional[Path]:
    sid = str(signal_id or "").strip()
    if not sid:
        return None
    path = inbox_dir() / f"remove_{sid}.json"
    _write_json_file(
        path,
        {"id": sid, "action": "remove", "removedAt": datetime.now().isoformat()},
    )
    with _inbox_io_lock:
        _pending_signal_payloads[:] = [
            row for row in _pending_signal_payloads if str(row.get("id") or "") != sid
        ]
    logger.info("Inbox remove written: %s", path)
    return path


def game_starts_path() -> Path:
    """GAT Start Time values keyed by gameId (from TFA scrape)."""
    return inbox_dir() / "game_starts.json"


def _normalize_game_start(value: Any) -> str:
    raw = re.sub(r"\s+", " ", str(value or "").strip())
    if re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", raw, re.I):
        return raw
    dt = parse_signal_time(raw)
    if dt is None:
        return ""
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def write_game_start_payload(data: dict) -> Optional[str]:
    """Store GAT Start Time by gameId and patch any matching active signals."""
    game_id = str((data or {}).get("gameId") or "").strip()
    start = _normalize_game_start((data or {}).get("gameStart"))
    if not game_id or not start:
        return None
    path = game_starts_path()
    # Read+write under the inbox lock so polls/lookups don't hit Permission denied
    # while another thread is replacing game_starts.json (seen in production logs).
    with _inbox_io_lock:
        existing = _read_json(path) or {}
        starts = existing.get("starts") if isinstance(existing.get("starts"), dict) else {}
        if not isinstance(starts, dict):
            starts = {}
        starts = {str(k): str(v) for k, v in starts.items() if k and v}
        starts[game_id] = start
        starts[game_id.lower()] = start
        body = json.dumps({"starts": starts}, indent=2) + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        last_err: Optional[Exception] = None
        for attempt in range(6):
            tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(body)
                os.replace(str(tmp), str(path))
                last_err = None
                break
            except OSError as e:
                last_err = e
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
                time.sleep(0.05 * (attempt + 1))
        if last_err is not None:
            raise last_err
    # Patch active list so Ticket / Signals can pick it up without a re-POST.
    try:
        active = load_active_signals()
        changed = False
        for row in active:
            gid = str(row.get("gameId") or "").strip()
            if gid.lower() != game_id.lower():
                continue
            if str(row.get("gameStart") or "").strip() == start:
                continue
            row["gameStart"] = start
            changed = True
        if changed:
            save_active_signals(active)
    except Exception:  # noqa: BLE001
        logger.debug("Could not patch active signals with gameStart", exc_info=True)
    logger.info("GAT game start stored: gameId=%s start=%s", game_id, start)
    return start


def lookup_game_start(game_id: str) -> Optional[str]:
    """Return scraped GAT Start Time for a gameId, if present."""
    gid = str(game_id or "").strip()
    if not gid:
        return None
    path = game_starts_path()
    if not path.is_file():
        return None
    try:
        with _inbox_io_lock:
            data = _read_json(path) or {}
    except Exception:  # noqa: BLE001
        logger.debug("lookup_game_start failed for %s", gid, exc_info=True)
        return None
    starts = data.get("starts") if isinstance(data.get("starts"), dict) else {}
    if not isinstance(starts, dict):
        return None
    raw = starts.get(gid) or starts.get(gid.lower())
    if not raw:
        # Case-insensitive scan for mixed-case keys from older writes.
        needle = gid.lower()
        for key, value in starts.items():
            if str(key).lower() == needle:
                raw = value
                break
    start = _normalize_game_start(raw)
    return start or None


def gat_crops_dir() -> Path:
    target = inbox_dir() / "gat_crops"
    target.mkdir(parents=True, exist_ok=True)
    return target


def desktop_dir() -> Path:
    home = Path.home()
    for candidate in (home / "Desktop", home / "OneDrive" / "Desktop"):
        if candidate.is_dir():
            return candidate
    return home / "Desktop"


def _gat_crop_alias_name(game_id: str) -> str:
    """Stable display/lookup name: GAT_{game-id}.png"""
    gid = str(game_id or "").strip().lower() or "unknown"
    return f"GAT_{gid}.png"


def _gat_crop_basename(game_id: str, game_start: str = "") -> str:
    gid = re.sub(r"[^a-f0-9]", "", str(game_id or "").lower())[:16] or "unknown"
    start = _normalize_game_start(game_start)
    if start:
        # Matches util.TIME_IN_NAME_RE so downtime-from-screenshots can parse it.
        stamp = start.replace(" UTC", "").strip().replace(":", "-").replace(" ", "_")
        return f"GAT_{stamp}_{gid}.png"
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return f"GAT_{stamp}_{gid}.png"


def write_gat_crop_payload(data: dict) -> Optional[Path]:
    """Decode a PNG crop from TFA and store under inbox/gat_crops/."""
    game_id = str((data or {}).get("gameId") or "").strip()
    raw_b64 = str((data or {}).get("pngBase64") or "").strip()
    if not game_id or not raw_b64:
        return None
    if "," in raw_b64 and raw_b64.lower().startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        png = base64.b64decode(raw_b64, validate=False)
    except Exception:  # noqa: BLE001
        logger.warning("GAT crop decode failed for gameId=%s", game_id)
        return None
    if len(png) < 32 or png[:8] != b"\x89PNG\r\n\x1a\n":
        logger.warning("GAT crop is not a PNG for gameId=%s", game_id)
        return None
    game_start = _normalize_game_start((data or {}).get("gameStart"))
    name = _gat_crop_basename(game_id, game_start)
    path = gat_crops_dir() / name
    # Stable alias so the ticket form can find the latest crop by gameId.
    alias = gat_crops_dir() / _gat_crop_alias_name(game_id)
    legacy_alias = gat_crops_dir() / f"{game_id.lower()}.png"
    meta = {
        "gameId": game_id,
        "gameStart": game_start,
        "path": str(path),
        "alias": str(alias),
        "savedAt": datetime.now().isoformat(timespec="seconds"),
    }
    with _inbox_io_lock:
        path.write_bytes(png)
        alias.write_bytes(png)
        # Drop the old bare game-id filename if present.
        if legacy_alias != alias and legacy_alias.is_file():
            _safe_unlink(legacy_alias)
    _write_json_file(gat_crops_dir() / f"{game_id.lower()}.json", meta)
    logger.info("GAT crop saved: gameId=%s path=%s alias=%s bytes=%s", game_id, path, alias.name, len(png))
    return path


def lookup_gat_crop(game_id: str) -> Optional[Path]:
    """Return the latest GAT crop path for a gameId, if present."""
    gid = str(game_id or "").strip().lower()
    if not gid:
        return None
    for candidate in (
        gat_crops_dir() / _gat_crop_alias_name(gid),
        gat_crops_dir() / f"{gid}.png",  # legacy bare id
    ):
        if candidate.is_file() and candidate.stat().st_size > 32:
            return candidate
    meta_path = gat_crops_dir() / f"{gid}.json"
    if not meta_path.is_file():
        return None
    meta = _read_json(meta_path) or {}
    path = Path(str(meta.get("path") or ""))
    if path.is_file() and path.stat().st_size > 32:
        return path
    return None


def copy_gat_crop_to_desktop(game_id: str, game_start: str = "") -> Optional[Path]:
    """Copy the stored GAT crop onto the Desktop (optional ticket preference)."""
    src = lookup_gat_crop(game_id)
    if src is None:
        return None
    dest_dir = desktop_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = _gat_crop_basename(game_id, game_start or "")
    dest = dest_dir / name
    try:
        shutil.copy2(src, dest)
    except OSError as e:
        logger.warning("Could not copy GAT crop to Desktop: %s", e)
        return None
    logger.info("GAT crop copied to Desktop: %s", dest)
    return dest


def gat_crop_paths_for_game(game_id: str) -> list[Path]:
    """Alias, timestamped PNG, and meta JSON for a gameId (existing files only)."""
    gid = str(game_id or "").strip().lower()
    if not gid:
        return []
    found: list[Path] = []
    seen: set[str] = set()
    meta_path = gat_crops_dir() / f"{gid}.json"
    candidates = [
        gat_crops_dir() / _gat_crop_alias_name(gid),
        gat_crops_dir() / f"{gid}.png",  # legacy
    ]
    if meta_path.is_file():
        meta = _read_json(meta_path) or {}
        stamped = Path(str(meta.get("path") or ""))
        if stamped.is_file():
            candidates.append(stamped)
        candidates.append(meta_path)
    for path in candidates:
        key = str(path.resolve()) if path.exists() else str(path)
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        found.append(path)
    return found


def desktop_gat_crop_paths_for_game(game_id: str, game_start: str = "") -> list[Path]:
    """Desktop GAT_* copies for this gameId (when Save GAT screenshot to Desktop was used)."""
    gid = str(game_id or "").strip().lower()
    short = re.sub(r"[^a-f0-9]", "", gid)[:16]
    if not short:
        return []
    dest_dir = desktop_dir()
    if not dest_dir.is_dir():
        return []
    found: list[Path] = []
    seen: set[str] = set()
    candidates: list[Path] = []
    start = _normalize_game_start(game_start)
    if not start:
        meta = _read_json(gat_crops_dir() / f"{gid}.json") or {}
        start = _normalize_game_start(meta.get("gameStart"))
    if start:
        candidates.append(dest_dir / _gat_crop_basename(gid, start))
    candidates.append(dest_dir / _gat_crop_alias_name(gid))
    try:
        candidates.extend(dest_dir.glob(f"GAT_*_{short}.png"))
    except OSError:
        pass
    for path in candidates:
        try:
            key = str(path.resolve()) if path.exists() else str(path)
        except OSError:
            continue
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        found.append(path)
    return found


def trash_ticket_screenshots(game_id: str, image_paths, *, game_start: str = "") -> int:
    """Clean up after a successful Game/Signals ticket.

    Always moves TF ``inbox/gat_crops`` files for this game to the Recycle Bin.
    If “Move screenshots to Recycle Bin” is on, also trashes form images.
    If that and “Save GAT screenshot to Desktop” are both on, also trashes the
    Desktop GAT copy. Desktop is never touched when save-to-desktop is off.
    """
    import backend
    import util

    prefs = backend.load_signals_preferences()
    trash_form = bool(prefs.get("signal_trash_screenshots_after_create"))
    save_desktop = bool(prefs.get("signal_gat_crop_save_desktop"))

    paths: list = []
    # Always clear the TF-side GAT cache for this gameId.
    paths.extend(gat_crop_paths_for_game(game_id))
    if trash_form:
        paths.extend(image_paths or [])
        if save_desktop:
            paths.extend(desktop_gat_crop_paths_for_game(game_id, game_start))

    moved = util.move_paths_to_recycle_bin(paths)
    if moved:
        logger.info(
            "Trashed %s file(s) after ticket create (gameId=%s trash_form=%s desktop=%s)",
            moved,
            game_id or "—",
            trash_form,
            trash_form and save_desktop,
        )
    return moved


class _BridgeHandler(BaseHTTPRequestHandler):
    # Quiet by default — health/removals are legacy; WS is preferred
    def log_message(self, fmt: str, *args) -> None:
        msg = fmt % args if args else fmt
        if " /health " in msg or " /removals " in msg or " /ws" in msg:
            return
        logger.debug("bridge http: %s", msg)

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # Client (extension) closed early — normal on health polls
            return
        except OSError as e:
            if getattr(e, "winerror", None) in (10053, 10054):
                return
            raise

    def _read_json(self) -> Optional[dict]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
            return data if isinstance(data, dict) else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    def do_OPTIONS(self) -> None:
        try:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            return
        except OSError as e:
            if getattr(e, "winerror", None) in (10053, 10054):
                return
            raise

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
            self._handle_websocket()
            return
        if path in ("/", "/health"):
            # Offscreen always probes /health before opening WS — treat as presence
            _mark_extension_seen()
            with _ws_lock:
                n_ws = len(_ws_clients)
            self._send(
                200,
                {
                    "ok": True,
                    "inbox": str(inbox_dir()),
                    "port": BRIDGE_PORT,
                    "ws": f"ws://{BRIDGE_HOST}:{BRIDGE_PORT}/ws",
                    "clients": n_ws,
                    "windowsUser": windows_user_name(),
                    "dev": tts_dealers.is_dev(),
                },
            )
            return
        if path == "/removals":
            # Legacy poll fallback (WS push is preferred)
            _mark_extension_seen()
            ids = drain_extension_removals()
            self._send(200, {"ok": True, "ids": ids})
            return
        if path == "/signal-filter":
            _mark_extension_seen()
            self._send(200, signal_filter_payload())
            return
        if path == "/tts-gps" and tts_dealers.is_dev():
            _mark_extension_seen()
            saved = tts_dealers.saved_today(desktop_dir())
            self._send(200, {"ok": True, "saved": saved, "date": tts_dealers.today()})
            return
        if path == "/tts-gp" and tts_dealers.is_dev():
            _mark_extension_seen()
            query = parse_qs(urlparse(self.path).query)
            sid = str((query.get("signalId") or [""])[0]).strip()
            name = tts_dealers.gp_name_for(sid)
            ids = tts_dealers.ids_for_name(name, desktop_dir() / tts_dealers.XLSX_NAME) if name else []
            self._send(200, {
                "ok": True,
                "name": name,
                "ids": ids,
                "listReady": tts_dealers.saved_today(desktop_dir()),
            })
            return
        self._send(404, {"ok": False, "error": "not found"})

    def _handle_websocket(self) -> None:
        key = self.headers.get("Sec-WebSocket-Key", "").strip()
        if not key:
            self.send_error(400, "Missing Sec-WebSocket-Key")
            return
        try:
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", _ws_accept_key(key))
            self.end_headers()
        except OSError:
            return

        import socket as _socket

        sock = self.connection
        try:
            sock.setsockopt(_socket.SOL_SOCKET, _socket.SO_KEEPALIVE, 1)
            sock.settimeout(None)
        except OSError:
            pass

        client = _WsClient(sock)
        with _ws_lock:
            # One live TFA client is enough — drop stale duplicates from old SW sessions
            stale = [c for c in _ws_clients if c is not client]
            _ws_clients.clear()
            _ws_clients.add(client)
        _mark_extension_seen()
        for old in stale:
            try:
                old.sock.close()
            except OSError:
                pass
        logger.debug("TFA WebSocket connected (%s client(s))", len(_ws_clients))

        try:
            pending = drain_extension_removals()
            active = load_active_signals()
            known_ids = [
                str(s.get("id")).strip()
                for s in active
                if isinstance(s, dict) and str(s.get("id") or "").strip()
            ]
            # Tell TFA which ids TF already has so a Classic/Tabbed restart does not
            # re-POST the whole list (synced marks may have been wiped by older sync_all).
            client.send_dict({"type": "hello", "ok": True, "knownIds": known_ids})
            global _full_sync_requested
            if not known_ids:
                _full_sync_requested = True
                client.send_dict({"type": "sync_all"})
                logger.info("TFA full sync requested (active list empty)")
            elif not _full_sync_requested:
                _full_sync_requested = True
                logger.info(
                    "TFA connected — %s known signal(s), no full sync",
                    len(known_ids),
                )
            if pending:
                client.send_dict({"type": "remove", "ids": pending})

            while True:
                raw = _ws_recv_text(sock)
                if raw is None:
                    break
                if not raw:
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                kind = str(msg.get("type") or "")
                if kind == "ping":
                    client.send_dict({"type": "pong"})
                elif kind == "signal":
                    written = write_signal_payload(msg)
                    client.send_dict(
                        {
                            "type": "signalAck",
                            "ok": bool(written),
                            "id": msg.get("id"),
                            "path": str(written) if written else None,
                        }
                    )
                elif kind == "remove":
                    sid = str(msg.get("id") or "").strip()
                    written = write_remove_payload(sid) if sid else None
                    client.send_dict(
                        {"type": "removeAck", "ok": bool(written), "id": sid}
                    )
        except OSError:
            pass
        finally:
            with _ws_lock:
                _ws_clients.discard(client)
            try:
                sock.close()
            except OSError:
                pass
            logger.debug("TFA WebSocket disconnected (%s client(s))", len(_ws_clients))

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        data = self._read_json()
        if data is None:
            self._send(400, {"ok": False, "error": "invalid json"})
            return

        if path == "/signal":
            _mark_extension_seen()
            written = write_signal_payload(data)
            if not written:
                self._send(400, {"ok": False, "error": "missing id"})
                return
            self._send(200, {"ok": True, "path": str(written)})
            return

        if path == "/game-start":
            _mark_extension_seen()
            start = write_game_start_payload(data or {})
            if not start:
                self._send(400, {"ok": False, "error": "missing gameId/gameStart"})
                return
            self._send(200, {"ok": True, "gameStart": start})
            return

        if path == "/gat-crop":
            _mark_extension_seen()
            written = write_gat_crop_payload(data or {})
            if not written:
                self._send(400, {"ok": False, "error": "missing/invalid gameId or png"})
                return
            self._send(200, {"ok": True, "path": str(written)})
            return

        if path == "/remove":
            _mark_extension_seen()
            sid = str(data.get("id") or "").strip()
            written = write_remove_payload(sid)
            if not written:
                self._send(400, {"ok": False, "error": "missing id"})
                return
            self._send(200, {"ok": True, "path": str(written)})
            return

        if path == "/signal-filter":
            _mark_extension_seen()
            self._send(200, save_signal_filter(data))
            return

        if path == "/tts-dealers" and tts_dealers.is_dev():
            _mark_extension_seen()
            try:
                written, count = tts_dealers.save_dealers(data.get("body"), desktop_dir())
            except ValueError as e:
                self._send(400, {"ok": False, "error": str(e)})
                return
            self._send(200, {"ok": True, "file": written.name, "count": count})
            return

        if path == "/tts-gp" and tts_dealers.is_dev():
            _mark_extension_seen()
            sid = str(data.get("signalId") or "").strip()
            name = str(data.get("name") or "").strip()
            if not sid or not name:
                self._send(400, {"ok": False, "error": "missing signalId or name"})
                return
            tts_dealers.remember_gp_name(sid, name)
            self._send(200, {"ok": True})
            return

        self._send(404, {"ok": False, "error": "not found"})


class _BridgeServer(ThreadingMixIn, HTTPServer):
    """Threaded so WebSocket clients don't block HTTP. File IO uses locks."""

    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address) -> None:
        import sys

        exc = sys.exc_info()[1]
        if isinstance(
            exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)
        ):
            return
        if isinstance(exc, OSError) and getattr(exc, "winerror", None) in (10053, 10054):
            return
        super().handle_error(request, client_address)


def start_bridge_server() -> str:
    """Start localhost HTTP + WebSocket bridge on a background thread.

    Prefers :8765. If another Windows user's TF still holds a port (common when
    the previous shift did not reboot), bind the next free port through :8779
    and stamp bridge.json so TFA follows this user's inbox.
    """
    global _http_server, _http_thread, BRIDGE_PORT
    inbox_dir()
    if _http_server is not None:
        write_tfa_bridge_config()
        return bridge_url()

    our_inbox = _norm_inbox_path(str(inbox_dir()))
    last_err: Optional[BaseException] = None
    server: Optional[_BridgeServer] = None
    for port in range(DEFAULT_BRIDGE_PORT, BRIDGE_PORT_MAX + 1):
        try:
            server = _BridgeServer((BRIDGE_HOST, port), _BridgeHandler)
            BRIDGE_PORT = port
            break
        except OSError as e:
            last_err = e
            other = _probe_health(port)
            if other and _norm_inbox_path(str(other.get("inbox") or "")) != our_inbox:
                logger.warning(
                    "Port %s is Ticket Factory for another Windows user "
                    "(windowsUser=%s, inbox=%s). Trying next port for %s / %s.",
                    port,
                    other.get("windowsUser") or "?",
                    other.get("inbox"),
                    windows_user_name(),
                    inbox_dir(),
                )
            else:
                logger.info("Port %s busy (%s); trying next", port, e)
            server = None

    if server is None:
        logger.error(
            "Could not bind extension bridge on %s:%s-%s: %s",
            BRIDGE_HOST,
            DEFAULT_BRIDGE_PORT,
            BRIDGE_PORT_MAX,
            last_err,
        )
        raise OSError(
            f"Could not bind extension bridge on {BRIDGE_HOST} "
            f"ports {DEFAULT_BRIDGE_PORT}-{BRIDGE_PORT_MAX}: {last_err}"
        )

    _http_server = server
    _http_thread = threading.Thread(
        target=server.serve_forever,
        name="tf-extension-bridge",
        daemon=True,
    )
    _http_thread.start()
    write_tfa_bridge_config()
    if BRIDGE_PORT != DEFAULT_BRIDGE_PORT:
        logger.warning(
            "Extension bridge listening on %s (default %s held by another session). "
            "TFA uses Documents\\factory\\extension\\tfa\\bridge.json — reload the extension if needed.",
            bridge_url(),
            DEFAULT_BRIDGE_PORT,
        )
    else:
        logger.info(
            "Extension bridge listening on %s (ws=/ws, inbox=%s, user=%s)",
            bridge_url(),
            inbox_dir(),
            windows_user_name(),
        )
    return bridge_url()


def stop_bridge_server() -> None:
    global _http_server, _http_thread
    if _http_server is None:
        return
    try:
        _http_server.shutdown()
    except Exception:
        pass
    _http_server = None
    _http_thread = None


def signal_capture_datetime(signal: dict) -> Optional[datetime]:
    """Return the local capture time, or a dated signal time for older records."""
    captured = str(signal.get("capturedAt") or "").strip()
    if captured:
        try:
            dt = datetime.fromisoformat(captured.replace("Z", "+00:00"))
            return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt
        except (ValueError, OverflowError):
            pass
    value = str(signal.get("time") or "").strip()
    if not value or re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", value):
        return None
    return parse_signal_time(value)


def format_signal_day_heading(day) -> str:
    """Section label for a signal day: TODAY / YESTERDAY / ``02 Nov 2026``."""
    if day is None:
        return "Date unknown"
    today = datetime.now().date()
    if day == today:
        return "TODAY"
    if day == today - timedelta(days=1):
        return "YESTERDAY"
    return day.strftime("%d %b %Y")


def signal_sort_key(signal: dict) -> Tuple:
    """Keep captures grouped by local day, with newest captures first."""
    ts = signal_capture_datetime(signal)
    if ts is None:
        return (1, 0, str(signal.get("id") or ""))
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
    except FileNotFoundError:
        # Normal before the first write — watchers poll this often.
        return None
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


def _dismissed_sos_path() -> Path:
    return inbox_dir() / "dismissed_sos.json"


def is_sos_dismissed(signal_id: str) -> bool:
    sid = str(signal_id or "").strip()
    if not sid.startswith("sos-"):
        return False
    path = _dismissed_sos_path()
    if not path.is_file():
        return False
    data = _read_json(path) or {}
    ids = data.get("ids", [])
    return isinstance(ids, list) and sid in ids


def dismiss_sos(signal_id: str) -> None:
    """Persist a local SOS deletion to prevent a delayed extension sync restoring it."""
    sid = str(signal_id or "").strip()
    if not re.fullmatch(r"sos-[0-9a-f]+", sid):
        raise ValueError("Invalid SOS signal ID")
    path = _dismissed_sos_path()
    data = _read_json(path) if path.is_file() else {"ids": []}
    if data is None:
        raise ValueError("Could not read SOS deletion list")
    ids = data.get("ids", [])
    if not isinstance(ids, list):
        raise ValueError("Invalid SOS deletion list")
    if sid not in ids:
        _write_json_file(_dismissed_sos_path(), {"ids": ids + [sid]})


def _move_signal_to_processed(path: Path) -> None:
    dest = processed_dir() / path.name
    try:
        if dest.exists():
            dest.unlink()
        shutil.move(str(path), str(dest))
    except OSError as e:
        logger.warning("Could not move %s to processed: %s", path, e)
        try:
            _safe_unlink(path)
        except OSError:
            pass


def poll_inbox(known_ids: Optional[Set[str]] = None) -> Dict[str, Any]:
    """
    Process pending bridge payloads + inbox files.
    Returns {
      "added": [signal dicts],
      "removed_ids": [str],
      "expired_ids": [str],
    }
    """
    with _inbox_io_lock:
        known = set(known_ids or ())
        root = inbox_dir()
        added: list[dict] = []
        removed_ids: list[str] = []
        expired_ids: list[str] = []
        # One archive read per poll — is_archived used to re-read the whole file per id.
        archived_ids = {
            str(e.get("id") or "").strip()
            for e in _read_archive_entries()
            if str(e.get("id") or "").strip()
        }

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

        def _accept(data: dict, *, path: Optional[Path] = None) -> None:
            sid = str(data.get("id") or "").strip()
            if not sid:
                if path is not None:
                    _safe_unlink(path)
                return
            if is_sos_dismissed(sid):
                if path is not None:
                    _safe_unlink(path)
                return
            if sid in removed_ids:
                logger.debug("Inbox signal skipped (removed this poll): %s", sid)
                if path is not None:
                    _move_signal_to_processed(path)
                return
            if sid in archived_ids:
                logger.info(
                    "Inbox signal skipped (archived — Clear/sync race): id=%s",
                    sid,
                )
                if path is not None:
                    _move_signal_to_processed(path)
                return
            signal = _signal_record({**data, "id": sid}) or {
                "id": sid,
                "name": "Unknown",
                "number": None,
                "time": "",
                "capturedAt": "",
                "gameId": "",
                "ticketId": "",
                "assigneeId": "",
                "gameStart": "",
            }
            if signal_is_expired(signal):
                logger.info(
                    "Inbox signal dropped (older than %s days): id=%s capturedAt=%s",
                    INBOX_SIGNAL_KEEP_DAYS,
                    sid,
                    signal.get("capturedAt"),
                )
                expired_ids.append(sid)
                if path is not None:
                    _safe_unlink(path)
                return
            already = sid in known
            # Prefer richer pending/file payload over a weaker earlier row this poll.
            added[:] = [row for row in added if str(row.get("id") or "") != sid]
            added.append(signal)
            known.add(sid)
            if path is not None:
                _move_signal_to_processed(path)
            else:
                # Pending-only ingest: still clear any leftover inbox file.
                leftover = root / f"signal_{sid}.json"
                if leftover.is_file():
                    _move_signal_to_processed(leftover)
            if already:
                logger.info(
                    "Extension signal refreshed: table=%s id=%s name=%s time=%s",
                    signal.get("number"),
                    sid,
                    signal.get("name"),
                    signal.get("time"),
                )
            else:
                logger.info(
                    "Extension signal ingested: table=%s id=%s name=%s time=%s",
                    signal.get("number"),
                    sid,
                    signal.get("name"),
                    signal.get("time"),
                )

        # Memory queue first — survives inbox files that vanish before glob (AV/OneDrive).
        pending = list(_pending_signal_payloads)
        _pending_signal_payloads.clear()
        accepted_pending: Set[str] = set()
        for payload in pending:
            sid = str((payload or {}).get("id") or "").strip()
            if not sid:
                continue
            _accept(payload, path=None)
            accepted_pending.add(sid)

        for path in sorted(root.glob("signal_*.json")):
            # Skip our own temp files
            if ".tmp" in path.name:
                continue
            m = _SIGNAL_RE.match(path.name)
            data = _read_json(path)
            if not data:
                # Leave file for next poll — may be mid-write; only drop empty stubs
                try:
                    if path.is_file() and path.stat().st_size == 0:
                        _safe_unlink(path)
                except OSError:
                    pass
                continue
            sid = str(data.get("id") or (m.group(1) if m else "")).strip()
            if sid and sid in accepted_pending:
                # Already ingested from the pending queue this cycle.
                _move_signal_to_processed(path)
                continue
            _accept(data if data else {}, path=path)

        return {"added": added, "removed_ids": removed_ids, "expired_ids": expired_ids}


def format_payout_timestamp(signal: dict) -> Optional[str]:
    """GAT game start only (YYYY-MM-DD HH:MM:SS UTC). Never signal created time."""
    raw_start = str((signal or {}).get("gameStart") or "").strip()
    if raw_start and re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} UTC", raw_start, re.I):
        return re.sub(r"\s+", " ", raw_start)
    dt = parse_signal_time((signal or {}).get("gameStart"))
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _parse_archived_at(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return parse_signal_time(s)


def _read_archive_entries() -> List[dict]:
    path = archive_path()
    if not path.is_file():
        return []
    entries: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("id"):
                    entries.append(data)
    except OSError as e:
        logger.warning("Failed to read archive: %s", e)
    return entries


def is_archived(signal_id: str) -> bool:
    """True if this signal id is currently in archive (soft-deleted)."""
    sid = str(signal_id or "").strip()
    if not sid:
        return False
    return any(str(e.get("id")) == sid for e in _read_archive_entries())


def _write_archive_entries(entries: List[dict]) -> None:
    path = archive_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".jsonl.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            for entry in entries:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        tmp.replace(path)
    except OSError as e:
        logger.warning("Failed to write archive: %s", e)
        _safe_unlink(tmp)


def signal_is_expired(data: dict, keep_days: int = INBOX_SIGNAL_KEEP_DAYS) -> bool:
    """True when capturedAt is older than keep_days. Undated signals are kept."""
    raw = str((data or {}).get("capturedAt") or "").strip()
    if not raw or keep_days < 1:
        return False
    try:
        captured = datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return False
    return captured < datetime.now() - timedelta(days=keep_days)


def _signal_file_age_cutoff(path: Path) -> Optional[datetime]:
    """Best-effort signal age: capturedAt from JSON, else file mtime."""
    data = _read_json(path)
    if data:
        raw = str(data.get("capturedAt") or "").strip()
        if raw:
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
            except ValueError:
                pass
    try:
        return datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return None


def purge_old_inbox_signals(keep_days: int = INBOX_SIGNAL_KEEP_DAYS) -> int:
    """Delete signal_*.json in inbox/ and processed/ older than keep_days.

    Also drops matching rows from active_signals.json. Returns files removed.
    """
    if keep_days < 1:
        return 0
    cutoff = datetime.now() - timedelta(days=keep_days)
    root = inbox_dir()
    removed = 0
    stale_ids: set[str] = set()
    dropped_ids: set[str] = set()

    candidates = list(root.glob("signal_*.json")) + list(processed_dir().glob("signal_*.json"))
    for path in candidates:
        if ".tmp" in path.name:
            continue
        age = _signal_file_age_cutoff(path)
        if age is None or age >= cutoff:
            continue
        m = _SIGNAL_RE.match(path.name)
        if m:
            stale_ids.add(m.group(1))
            dropped_ids.add(m.group(1))
        _safe_unlink(path)
        removed += 1

    if stale_ids:
        try:
            active = load_active_signals()
            kept = [s for s in active if str(s.get("id") or "") not in stale_ids]
            if len(kept) != len(active):
                save_active_signals(kept)
        except (OSError, ValueError, TypeError) as e:
            logger.warning("Could not prune active_signals after inbox purge: %s", e)

    # Also drop active rows older than keep_days even if their json was already gone
    try:
        active = load_active_signals()
        kept_active: list[dict] = []
        dropped_active = 0
        for s in active:
            if signal_is_expired(s, keep_days):
                sid = str(s.get("id") or "").strip()
                if sid:
                    dropped_ids.add(sid)
                dropped_active += 1
                continue
            kept_active.append(s)
        if dropped_active:
            save_active_signals(kept_active)
            logger.info(
                "Active signals purge: removed %s entr(y/ies) older than %s days",
                dropped_active,
                keep_days,
            )
    except (OSError, ValueError, TypeError) as e:
        logger.warning("Active signals age purge failed: %s", e)

    if removed:
        logger.info(
            "Inbox signal purge: removed %s file(s) older than %s days",
            removed,
            keep_days,
        )
    if dropped_ids:
        queue_extension_removal(*sorted(dropped_ids))
    return removed


def purge_archive(keep_days: int = ARCHIVE_KEEP_DAYS) -> int:
    """Drop archive rows older than keep_days. Returns number removed."""
    cutoff = datetime.now() - timedelta(days=max(1, int(keep_days)))
    entries = _read_archive_entries()
    kept: list[dict] = []
    removed = 0
    for entry in entries:
        archived_at = _parse_archived_at(entry.get("archivedAt"))
        if archived_at is not None and archived_at < cutoff:
            removed += 1
            continue
        kept.append(entry)
    if removed:
        _write_archive_entries(kept)
        logger.info("Archive purge: removed %s entr(y/ies) older than %s days", removed, keep_days)
    return removed


def list_archive(keep_days: int = ARCHIVE_KEEP_DAYS) -> List[dict]:
    """Return archived signals (newest first), purging expired rows first."""
    purge_archive(keep_days)
    entries = _read_archive_entries()

    def sort_key(entry: dict):
        dt = _parse_archived_at(entry.get("archivedAt"))
        return dt.timestamp() if dt else 0.0

    return sorted(entries, key=sort_key, reverse=True)


def archive_signal(signal: dict) -> Optional[dict]:
    """Append a signal to archive.jsonl (soft delete). Replaces older row with same id."""
    if not signal or not signal.get("id"):
        return None
    sid = str(signal["id"]).strip()
    if not sid:
        return None

    purge_archive()
    entries = [e for e in _read_archive_entries() if str(e.get("id")) != sid]
    entry = _signal_record({**signal, "id": sid}) or {
        "id": sid,
        "name": "Unknown",
        "number": None,
        "time": "",
        "capturedAt": "",
        "gameId": "",
        "ticketId": "",
        "assigneeId": "",
        "gameStart": "",
    }
    entry["archivedAt"] = datetime.now().isoformat(timespec="seconds")
    entries.append(entry)
    _write_archive_entries(entries)
    logger.info(
        "Signal archived: table=%s name=%s id=%s gameId=%s ticketId=%s",
        entry.get("number"),
        entry.get("name"),
        sid,
        entry.get("gameId") or "",
        entry.get("ticketId") or "",
    )
    return entry


def restore_from_archive(signal_id: str) -> Optional[dict]:
    """Remove one id from archive and return the signal dict (without archivedAt)."""
    sid = str(signal_id or "").strip()
    if not sid:
        return None
    entries = _read_archive_entries()
    found: Optional[dict] = None
    kept: list[dict] = []
    for entry in entries:
        if str(entry.get("id")) == sid and found is None:
            found = entry
            continue
        kept.append(entry)
    if found is None:
        return None
    _write_archive_entries(kept)
    restored = _signal_record({**found, "id": sid}) or {
        "id": sid,
        "name": "Unknown",
        "number": None,
        "time": "",
        "capturedAt": "",
    }
    if not restored.get("gameId"):
        restored.pop("gameId", None)
    if not restored.get("ticketId"):
        restored.pop("ticketId", None)
    if not restored.get("assigneeId"):
        restored.pop("assigneeId", None)
    if not restored.get("gameStart"):
        restored.pop("gameStart", None)
    logger.info("Signal restored from archive: id=%s", sid)
    return restored


def delete_all_from_archive() -> list[str]:
    """Permanently delete every archived signal. Returns the removed ids."""
    entries = _read_archive_entries()
    ids = [str(entry.get("id") or "").strip() for entry in entries]
    ids = [sid for sid in ids if sid]
    if not ids:
        return []
    _write_archive_entries([])
    for sid in ids:
        delete_signal_files(sid)
    logger.info("Archive cleared: %s signal(s) permanently deleted", len(ids))
    return ids


def delete_from_archive(signal_id: str) -> bool:
    """Permanently delete one archived signal."""
    sid = str(signal_id or "").strip()
    if not sid:
        return False
    entries = _read_archive_entries()
    deleted = next((e for e in entries if str(e.get("id")) == sid), None)
    kept = [e for e in entries if str(e.get("id")) != sid]
    if deleted is None:
        return False
    _write_archive_entries(kept)
    delete_signal_files(sid)
    logger.info(
        "Signal permanently deleted from archive: table=%s name=%s id=%s",
        deleted.get("number"),
        deleted.get("name"),
        sid,
    )
    return True


def tfa_removals_path() -> Path:
    """Persisted TF→TFA clear queue (survives Ticket Factory exit)."""
    return inbox_dir() / "tfa_removals.json"


def _read_tfa_removals_file() -> List[str]:
    path = tfa_removals_path()
    if not path.is_file():
        return []
    data = _read_json(path)
    if not data:
        return []
    raw = data.get("ids")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        sid = str(item or "").strip()
        if sid and sid not in seen:
            seen.add(sid)
            out.append(sid)
    return out


def _write_tfa_removals_file(ids: List[str]) -> None:
    path = tfa_removals_path()
    if not ids:
        _safe_unlink(path)
        return
    _write_json_file(path, {"ids": list(ids)})


def queue_extension_removal(*signal_ids: str) -> None:
    """Push clears to TFA over WebSocket; persist so they survive if TFA is offline."""
    global _extension_removal_queue
    new_ids: list[str] = []
    with _removal_lock:
        merged = _read_tfa_removals_file()
        for sid in _extension_removal_queue:
            if sid not in merged:
                merged.append(sid)
        for raw in signal_ids:
            sid = str(raw or "").strip()
            if sid and sid not in merged:
                merged.append(sid)
                new_ids.append(sid)
        _extension_removal_queue = list(merged)
        _write_tfa_removals_file(merged)

    if not new_ids:
        return

    sent = broadcast_ws({"type": "remove", "ids": new_ids})
    logger.info(
        "Queued %s id(s) for TFA clear (ws_clients_notified=%s, pending=%s)",
        len(new_ids),
        sent,
        len(new_ids) if sent == 0 else 0,
    )
    if sent > 0:
        # Live TFA got the push — drop from durable queue
        drop = set(new_ids)
        with _removal_lock:
            left = [x for x in _read_tfa_removals_file() if x not in drop]
            _extension_removal_queue = [
                x for x in _extension_removal_queue if x not in drop
            ]
            _write_tfa_removals_file(left)


def drain_extension_removals() -> List[str]:
    """Return pending TF→TFA removals and clear the durable queue."""
    global _extension_removal_queue
    with _removal_lock:
        merged = _read_tfa_removals_file()
        for sid in _extension_removal_queue:
            if sid not in merged:
                merged.append(sid)
        _extension_removal_queue = []
        _write_tfa_removals_file([])
        return merged
