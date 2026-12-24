import requests
import keyring
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import os
import webbrowser
import threading
from pathlib import Path
from urllib.parse import quote
import csv
import logging
import time
from typing import Callable, List, Optional
import mimetypes
from contextlib import ExitStack

from windows_tz import WINDOWS_TZ_TO_IANA

# ---------- Logging setup ----------
logger = logging.getLogger(__name__)
logger.debug("BACKEND module loaded")

# ---------- GLOBALS ----------
MAX_WORKERS = 10
WORKER_SEMAPHORE = threading.Semaphore(MAX_WORKERS)
_ticket_timeout_callback = None
_payout_complete_callback = None


def set_ticket_timeout_callback(callback):
    """UI hook: called with a list of user table numbers when ticket creation times out."""
    global _ticket_timeout_callback
    _ticket_timeout_callback = callback


def set_payout_complete_callback(callback):
    """UI hook: called with a result dict when a payout create batch finishes."""
    global _payout_complete_callback
    _payout_complete_callback = callback


def _notify_payout_complete(result: dict) -> None:
    if _payout_complete_callback:
        try:
            _payout_complete_callback(result)
        except Exception as e:
            logger.error("payout complete callback failed: %s", e)


def _notify_ticket_timeout(table_numbers: list) -> None:
    if not table_numbers:
        return
    if _ticket_timeout_callback:
        try:
            _ticket_timeout_callback(list(table_numbers))
        except Exception as e:
            logger.error("ticket timeout callback failed: %s", e)

JIRA_URL = "https://jira.evolution.com/rest/api/2/issue"
JIRA_BROWSE_URL = "https://jira.evolution.com/browse/"
JIRA_ISSUES_SEARCH = "https://jira.evolution.com/issues/?jql="
# Payout project / type filter templates (custom fields match Jira Payout issue configuration).
_PAYOUT_JQL_JIRA_TMPL = (
    'project = "45330" AND issuetype = Payout AND '
    '"Reference to ticket related (Jira)" ~ "{ref}"'
)
_PAYOUT_JQL_TTS_TMPL = (
    'project = "45330" AND issuetype = Payout AND '
    '"Reference to ticket related (TTS)" = "{ref}"'
)
TTS_TICKET_URL_PREFIX = "https://helpdesk.evolution.com/ticket/view/"

# -----------PAT------------
def patDefined():
    api_key = getPAT()
    if api_key is None:
        logger.info("PAT not found")
        return False
    else:
        logger.info("PAT found")
        return True

def getPAT():
    return keyring.get_password("ticketFactory", "PAT")

def setPAT(newPAT):
    if not newPAT:
        logger.warning("New PAT is empty, deleting password")
        keyring.delete_password("ticketFactory", "PAT")
        invalidate_pat_status_cache()
        return False
    keyring.set_password("ticketFactory", "PAT", newPAT)
    logger.info("New PAT saved")
    invalidate_pat_status_cache()
    return True


JIRA_MYSELF_URL = "https://jira.evolution.com/rest/api/2/myself"

# Menu / Payouts re-check at most once per TTL (Verify / Retry can force).
_STATUS_CACHE_TTL_S = 20 * 60
_pat_status_cache: dict = {"status": None, "checked_at": 0.0, "token": None}


def invalidate_pat_status_cache() -> None:
    _pat_status_cache.update(status=None, checked_at=0.0, token=None)


def verifyPatStatus(force: bool = False):
    """
    Probe the stored PAT against Jira REST (GET /myself).

    Returns:
        'empty' — nothing stored in keyring
        'ok' — HTTP 200 and JSON body (token accepted)
        'invalid' — missing/invalid token, non-200, or network error

    Cached for ``_STATUS_CACHE_TTL_S`` unless ``force=True`` or the stored PAT changes.
    """
    pat = getPAT()
    token = str(pat).strip() if pat is not None else ""
    if not token:
        logger.info("PAT: Missing (not stored or empty)")
        invalidate_pat_status_cache()
        return "empty"

    now = time.monotonic()
    cached = _pat_status_cache
    if (
        not force
        and cached.get("status") in ("ok", "invalid")
        and cached.get("token") == token
        and (now - float(cached.get("checked_at") or 0.0)) < _STATUS_CACHE_TTL_S
    ):
        age = now - float(cached["checked_at"])
        logger.info("PAT: using cached status %s (%.0fs old)", cached["status"], age)
        return cached["status"]

    logger.info("Verifying Personal Access Token%s", " (forced)" if force else "")
    try:
        r = requests.get(
            JIRA_MYSELF_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
            timeout=12,
        )
        if r.status_code != 200:
            logger.info("PAT: Invalid (Jira HTTP %s)", r.status_code)
            status = "invalid"
        else:
            try:
                r.json()
            except ValueError:
                logger.info("PAT: Invalid (response was not valid JSON)")
                status = "invalid"
            else:
                logger.info("PAT: Valid")
                status = "ok"
        _pat_status_cache.update(status=status, checked_at=time.monotonic(), token=token)
        return status
    except requests.RequestException as e:
        logger.info("PAT: Invalid (network: %s)", e)
        _pat_status_cache.update(status="invalid", checked_at=time.monotonic(), token=token)
        return "invalid"


_TABLE_CACHE = {"mtime": None, "index": {}}


def _factory_root() -> Path:
    root = os.environ.get("TICKET_FACTORY_DIR", f"{os.path.expanduser('~/Documents')}/factory")
    return Path(root)


def _tables_csv_path() -> Path:
    return _factory_root() / "tables.csv"


def _casinos_csv_path() -> Path:
    return _factory_root() / "casinos.csv"


def casinos_refresh_due(ttl_s: float = _STATUS_CACHE_TTL_S) -> bool:
    """True when casinos.csv is missing/empty or older than ``ttl_s`` (file mtime)."""
    path = _casinos_csv_path()
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return True
        age = time.time() - path.stat().st_mtime
    except OSError:
        return True
    return age >= float(ttl_s)


def _load_table_index_from_csv(path: Path) -> dict:
    """
    Build lookup: table_number(str) ->
      (table_key, floor_key, table_name, studio_code, insight_id, game_type).
    """
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        sample = f.read(2048)
        f.seek(0)
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
        reader = csv.DictReader(f, delimiter=delimiter)
        for row in reader:
            table_number = str(row.get("Table Number", "")).strip()
            table_key = str(row.get("Key", "")).strip()
            floor_key = str(row.get("Floor Key", row.get("Floor", ""))).strip()
            table_name = str(row.get("Name", "")).strip()
            studio_code = str(row.get("Studio Code Key", "")).strip()
            insight_id = str(row.get("ID", "")).strip()
            game_type = str(row.get("Game Type", "")).strip()
            if not table_number or not table_key or not floor_key:
                continue
            out[table_number] = (
                table_key,
                floor_key,
                table_name,
                studio_code,
                insight_id,
                game_type,
            )
    return out


def _get_table_index() -> dict:
    path = _tables_csv_path()
    if not path.exists():
        logger.warning("tables.csv not found at %s", path)
        _TABLE_CACHE["mtime"] = None
        _TABLE_CACHE["index"] = {}
        return _TABLE_CACHE["index"]
    try:
        mtime = path.stat().st_mtime
    except OSError as e:
        logger.error("Could not stat tables.csv at %s: %s", path, e)
        return _TABLE_CACHE["index"]

    if _TABLE_CACHE["mtime"] != mtime:
        try:
            _TABLE_CACHE["index"] = _load_table_index_from_csv(path)
            _TABLE_CACHE["mtime"] = mtime
            logger.info("Loaded %d table entries from %s", len(_TABLE_CACHE["index"]), path)
        except Exception as e:
            logger.error("Failed loading tables.csv from %s: %s", path, e)
            _TABLE_CACHE["index"] = {}
            _TABLE_CACHE["mtime"] = None
    return _TABLE_CACHE["index"]


_ON_DEMAND_CACHE = {}
_ON_DEMAND_CACHE_LOCK = threading.Lock()


def load_table_fetch_mode() -> str:
    mode = _read_payout_preferences_raw().get("table_fetch_mode", "download_all")
    return mode if mode in ("download_all", "on_demand") else "download_all"


def save_table_fetch_mode(mode: str) -> None:
    if mode not in ("download_all", "on_demand"):
        raise ValueError("Invalid table fetch mode")
    _write_payout_preferences_merged({"table_fetch_mode": mode})
    with _ON_DEMAND_CACHE_LOCK:
        _ON_DEMAND_CACHE.clear()


def _lookup_tables(table_numbers):
    """Resolve tables together; cache only verified results for the current studios and PAT."""
    numbers = list(dict.fromkeys(str(number).strip() for number in table_numbers))
    if load_table_fetch_mode() != "on_demand":
        index = _get_table_index()
        return {number: index.get(number) for number in numbers}
    studios = tuple(sorted(x["bodata_key"] for x in load_studio_locations()))
    pat = getPAT()
    if not studios:
        raise ValueError("Select a studio location before looking up a table.")
    if not pat:
        raise ValueError("Configure a PAT before looking up a table.")
    import hashlib
    fingerprint = hashlib.sha256(pat.encode("utf-8")).digest()
    result = {}
    missing = []
    with _ON_DEMAND_CACHE_LOCK:
        for number in numbers:
            key = (studios, number, fingerprint)
            cached = _ON_DEMAND_CACHE.get(key)
            if cached and time.monotonic() - cached[0] < 30:
                result[number] = cached[1]
            else:
                missing.append(number)
    if missing:
        import fetch
        fetched = fetch.find_tables_on_demand(list(studios), missing, pat)
        with _ON_DEMAND_CACHE_LOCK:
            now = time.monotonic()
            for number in missing:
                entry = fetched.get(number)
                result[number] = entry
                if entry is not None:
                    _ON_DEMAND_CACHE[(studios, number, fingerprint)] = (now, entry)
    return result


def _lookup_table(table_number):
    number = str(table_number).strip()
    return _lookup_tables([number]).get(number)


def getTableName(table_number: str):
    entry = _lookup_table(table_number)
    if not entry:
        return -1
    _table_key, _floor_key, table_name, studio_code, *_rest = entry
    return table_name if table_name else -1


def getTableInsightId(table_number: str) -> str | None:
    """Kibana table_id from tables.csv column ID, keyed by table number."""
    entry = _lookup_table(table_number)
    if not entry or len(entry) < 5:
        return None
    insight_id = entry[4]
    return insight_id if insight_id else None


def getTableGameType(table_number: str):
    """Game Type from tables.csv column G, keyed by table number. -1 if missing."""
    entry = _lookup_table(table_number)
    if not entry or len(entry) < 6:
        return -1
    game_type = entry[5]
    return game_type if game_type else -1


logger.info("PAT present at startup: %s", patDefined())  # FIX #9: log PAT status on startup
# -----------TABLE DATA------------


# -----------HELPERS------------
def _get_headers():
    logger.debug("Headers requested")
    return {
        "Authorization": f"Bearer {getPAT()}",
        "Content-Type": "application/json"
    }

def _handle_response(response, caller="request", open_browser=True, images=None):
    """
    Parse Jira create-issue response. Returns issue key on success, None on failure.
    If open_browser is True, opens the new issue in the default browser.
    """
    logger.info("[%s] Response code: %s", caller, response.status_code)
    if not response.ok:
        logger.error("[%s] Request failed with %s: %s", caller, response.status_code, response.text)
        return None
    try:
        data = response.json()
    except ValueError:
        logger.error("[%s] Non-JSON response from Jira: possibly login page or HTML error.", caller)
        return None
    key = data.get("key")
    if key:
        browse_url = f"{JIRA_BROWSE_URL}{key}"
        logger.info("[%s] Created issue %s", caller, key)
        if images != None:
            add_images_to_issue(key, images)
        if open_browser:
            logger.info("[%s] Opening %s", caller, browse_url)
            webbrowser.open(browse_url)
        return key
    logger.error("[%s] No key found in response", caller)
    return None


def _safe_post_issue(payload, caller="request", open_browser=True, images=None) -> int:
    """
    POST create-issue payload. Returns:
      0  success
     -1  bad request / other failure
     -2  timeout
    """
    try:
        response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
        key = _handle_response(response, caller, open_browser=open_browser, images=images)
        return 0 if key else -1
    except requests.Timeout as e:
        logger.error("[%s] timed out: %s", caller, e)
        return -2
    except requests.RequestException as e:
        logger.error("[%s] network error: %s", caller, e)
        return -1


_TABLE_JOB_JOIN_TIMEOUT_S = 55


def _run_parallel_table_jobs(job_specs: list, on_table_done=None) -> dict:
    """
    Run per-table jobs in parallel.
    job_specs: list of (table_num, callable, args, kwargs)
    on_table_done: optional callback(table_num: str, rc: int) after each job finishes.
    Returns {"errors": [table_nums], "timeouts": [table_nums]}.
    """
    results: dict[int, int] = {}
    results_lock = threading.Lock()
    threads: list[tuple[threading.Thread, str, int]] = []

    for index, (table_num, fn, args, kwargs) in enumerate(job_specs):
        def run(tnum=table_num, func=fn, a=args, kw=kwargs, job_index=index):
            rc = func(*a, **kw)
            if rc is None:
                rc = -1
            rc = int(rc)
            with results_lock:
                results[job_index] = rc
            if on_table_done is not None:
                try:
                    on_table_done(str(tnum), rc)
                except Exception as e:
                    logger.error("on_table_done failed for %s: %s", tnum, e)

        thread = threading.Thread(target=run, daemon=True)
        threads.append((thread, str(table_num), index))
        thread.start()

    errors: list[str] = []
    timeouts: list[str] = []
    for thread, table_num, index in threads:
        thread.join(timeout=_TABLE_JOB_JOIN_TIMEOUT_S)
        if thread.is_alive():
            logger.error(
                "Table job did not finish within %ss for table %s",
                _TABLE_JOB_JOIN_TIMEOUT_S,
                table_num,
            )
            timeouts.append(table_num)
            continue
        rc = results.get(index, -1)
        if rc == -2:
            timeouts.append(table_num)
        elif rc != 0:
            errors.append(table_num)
    return {"errors": errors, "timeouts": timeouts}


def normalize_jira_related_reference(link: str) -> str:
    """Value stored on Payout for Jira-related field: full browse URL, or bare PROJECT-123 expanded."""
    s = (link or "").strip()
    if not s:
        return ""
    if s.lower().startswith("http"):
        return s
    if re.match(r"^[A-Za-z][A-Za-z0-9]+-\d+$", s):
        return f"{JIRA_BROWSE_URL}{s}"
    return s


def normalize_tts_related_reference(link: str) -> str:
    """Exact URL expected by 'Reference to ticket related (TTS)'."""
    s = (link or "").strip()
    if not s:
        return ""
    if s.lower().startswith("http"):
        return s
    if s.isdigit():
        return f"{TTS_TICKET_URL_PREFIX}{s}"
    return s


def build_payout_filter_url(related_to: str, link: str) -> Optional[str]:
    """
    Jira issue navigator URL listing Payout issues tied to the same related ticket (Jira or TTS).
    related_to: 'jira' | 'tts' (same as payout payload branch).
    """
    if related_to == "tts":
        ref = normalize_tts_related_reference(link)
        if not ref:
            return None
        jql = _PAYOUT_JQL_TTS_TMPL.format(ref=ref.replace("\\", "\\\\").replace('"', '\\"'))
    else:
        ref = normalize_jira_related_reference(link)
        if not ref:
            return None
        jql = _PAYOUT_JQL_JIRA_TMPL.format(ref=ref.replace("\\", "\\\\").replace('"', '\\"'))
    return f"{JIRA_ISSUES_SEARCH}{quote(jql, safe='')}"

# -----------LOCAL TIME / SHIFT------------
_SHIFT_NAMES = {"92076": "Morning", "92077": "Afternoon", "92078": "Night"}
_local_tz: Optional[ZoneInfo] = None
_local_tz_label: str = ""

# OS zones that don't identify a work location (clock may still show UTC on purpose).
_NEUTRAL_IANA = frozenset({"UTC", "Etc/UTC", "GMT", "Etc/GMT", "Etc/Universal", "Factory"})

# Presets for the timezone picker (UTC offset labels).
def shift_utc_offset_options() -> list[str]:
    opts = ["PC time", "UTC"]
    opts.extend(f"UTC+{h}" for h in range(1, 15))
    opts.extend(f"UTC-{h}" for h in range(1, 13))
    return opts


def parse_utc_offset_label(label: str) -> Optional[int]:
    """Parse UTC, UTC+2, UTC-5 → integer hour offset from UTC."""
    s = str(label).strip().upper().replace(" ", "")
    if s in ("UTC", "UTC+0", "UTC-0"):
        return 0
    plus = re.match(r"^UTC\+(\d{1,2})$", s)
    if plus:
        hours = int(plus.group(1))
        return hours if hours <= 14 else None
    minus = re.match(r"^UTC-(\d{1,2})$", s)
    if minus:
        hours = int(minus.group(1))
        return -hours if hours <= 12 else None
    return None


def format_utc_offset(hours: int) -> str:
    if hours == 0:
        return "UTC"
    if hours > 0:
        return f"UTC+{hours}"
    return f"UTC{hours}"


def reset_local_timezone_cache() -> None:
    global _local_tz, _local_tz_label
    _local_tz = None
    _local_tz_label = ""


def _is_neutral_iana(iana: Optional[str]) -> bool:
    return not iana or iana in _NEUTRAL_IANA


def _apply_local_tz(iana: str, source: str) -> bool:
    global _local_tz, _local_tz_label
    z = _safe_zoneinfo(iana)
    if z is None:
        return False
    _local_tz = z
    _local_tz_label = source
    logger.info("Local timezone from %s: %s", source, z)
    return True


def _apply_utc_offset_hours(hours: int, source: str) -> bool:
    global _local_tz, _local_tz_label
    _local_tz = timezone(timedelta(hours=hours))
    _local_tz_label = source
    logger.info("Local timezone from %s", source)
    return True


def _safe_zoneinfo(iana: str) -> Optional[ZoneInfo]:
    try:
        return ZoneInfo(iana)
    except Exception as e:
        logger.error("ZoneInfo(%r) failed — run: pip install tzdata (%s)", iana, e)
        return None


def _windows_dynamic_tz_info():
    """Read Windows time zone via GetDynamicTimeZoneInformation (Win8+)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        class SYSTEMTIME(ctypes.Structure):
            _fields_ = [
                ("wYear", wt.WORD),
                ("wMonth", wt.WORD),
                ("wDayOfWeek", wt.WORD),
                ("wDay", wt.WORD),
                ("wHour", wt.WORD),
                ("wMinute", wt.WORD),
                ("wSecond", wt.WORD),
                ("wMilliseconds", wt.WORD),
            ]

        class DYNAMIC_TIME_ZONE_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("Bias", wt.LONG),
                ("StandardName", wt.WCHAR * 32),
                ("StandardDate", SYSTEMTIME),
                ("StandardBias", wt.LONG),
                ("DaylightName", wt.WCHAR * 32),
                ("DaylightDate", SYSTEMTIME),
                ("DaylightBias", wt.LONG),
                ("TimeZoneKeyName", wt.WCHAR * 128),
                ("DynamicDaylightTimeDisabled", wt.BOOL),
                ("IanaTimeZoneId", wt.WCHAR * 128),
            ]

        info = DYNAMIC_TIME_ZONE_INFORMATION()
        result = ctypes.windll.kernel32.GetDynamicTimeZoneInformation(ctypes.byref(info))
        if result == 0xFFFFFFFF:
            return None
        return info
    except Exception as e:
        logger.warning("GetDynamicTimeZoneInformation failed: %s", e)
        return None


def _iana_from_windows() -> tuple[Optional[str], str]:
    """Return (iana_name, source_label) from Windows OS settings."""
    info = _windows_dynamic_tz_info()
    if info is not None:
        iana = str(info.IanaTimeZoneId or "").strip()
        if "/" in iana:
            return iana, f"Windows IANA ({iana})"
        win_key = str(info.TimeZoneKeyName or "").strip()
        if win_key:
            mapped = WINDOWS_TZ_TO_IANA.get(win_key)
            if mapped:
                return mapped, f"Windows ({win_key})"

    if sys.platform == "win32":
        try:
            import subprocess

            win_key = subprocess.check_output(["tzutil", "/g"], text=True, timeout=5).strip()
            if win_key:
                mapped = WINDOWS_TZ_TO_IANA.get(win_key)
                if mapped:
                    return mapped, f"tzutil ({win_key})"
                logger.warning("tzutil returned unknown zone %r", win_key)
        except Exception as e:
            logger.debug("tzutil /g failed: %s", e)

        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation",
            ) as key:
                win_name, _ = winreg.QueryValueEx(key, "TimeZoneKeyName")
            win_name = str(win_name).strip()
            mapped = WINDOWS_TZ_TO_IANA.get(win_name)
            if mapped:
                return mapped, f"registry ({win_name})"
            logger.warning("Unknown Windows time zone key %r", win_name)
        except Exception as e:
            logger.warning("Could not read Windows time zone registry: %s", e)

    return None, ""


def _shift_timezone_from_preferences() -> Optional[str]:
    return load_shift_timezone()


def load_shift_timezone() -> Optional[str]:
    """User override from preferences.txt (UTC±N label), or None for auto-detect."""
    data = _read_payout_preferences_raw()
    tz = data.get("shift_timezone")
    if tz and str(tz).strip():
        return str(tz).strip()
    return None


def validate_shift_timezone(value: str) -> bool:
    return parse_utc_offset_label(value) is not None


def save_shift_timezone(value: Optional[str]) -> bool:
    """Persist shift UTC offset; empty clears override and uses auto-detect."""
    raw = (value or "").strip()
    if raw:
        if not validate_shift_timezone(raw):
            return False
        normalized = format_utc_offset(parse_utc_offset_label(raw))
        _write_payout_preferences_merged({"shift_timezone": normalized})
    else:
        _write_payout_preferences_merged({"shift_timezone": None})
    reset_local_timezone_cache()
    return True


def _windows_current_offset_tz() -> Optional[timezone]:
    """Last-resort: fixed offset from Windows Bias (correct for *now*, includes DST)."""
    info = _windows_dynamic_tz_info()
    if info is None:
        return None
    # Bias: minutes to add to local time to get UTC → local = UTC - Bias
    return timezone(timedelta(minutes=-int(info.Bias)))


def get_local_timezone():
    """Resolve shift timezone: user preference → OS (if not UTC) → fallback."""
    global _local_tz, _local_tz_label
    if _local_tz is not None:
        return _local_tz

    tz_env = os.environ.get("TZ")
    if tz_env and _apply_local_tz(tz_env, f"TZ env ({tz_env})"):
        return _local_tz

    pref_tz = _shift_timezone_from_preferences()
    if pref_tz:
        offset_h = parse_utc_offset_label(pref_tz)
        if offset_h is not None:
            _apply_utc_offset_hours(offset_h, f"preferences ({format_utc_offset(offset_h)})")
            return _local_tz

    win_iana, win_source = _iana_from_windows()
    if win_iana and not _is_neutral_iana(win_iana):
        if _apply_local_tz(win_iana, win_source):
            return _local_tz
        offset_tz = _windows_current_offset_tz()
        if offset_tz is not None:
            _local_tz = offset_tz
            _local_tz_label = win_source + " (offset)"
            logger.warning("Using Windows offset for %s — install tzdata for DST", win_iana)
            return _local_tz

    if win_iana and _is_neutral_iana(win_iana):
        logger.info("Windows time zone is %s; set shift timezone in preferences", win_iana)

    try:
        local = datetime.now(timezone.utc).astimezone()
        key = getattr(local.tzinfo, "key", None)
        if key and not _is_neutral_iana(key) and _apply_local_tz(key, f"astimezone ({key})"):
            return _local_tz
    except Exception:
        pass

    if sys.platform == "win32":
        info = _windows_dynamic_tz_info()
        offset_tz = _windows_current_offset_tz()
        if offset_tz is not None and info is not None and int(info.Bias) != 0:
            _local_tz = offset_tz
            _local_tz_label = "Windows offset"
            return _local_tz

    _local_tz = ZoneInfo("UTC")
    _local_tz_label = "UTC (timezone not set)"
    logger.warning(
        "Using UTC for shifts. Set shift timezone (Timezone button) or configure Windows time zone."
    )
    return _local_tz


def get_local_timezone_label() -> str:
    get_local_timezone()
    return _local_tz_label or str(getattr(_local_tz, "key", _local_tz))


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _utc_dt_from_jira_string(ts: str) -> datetime:
    base = ts[:19].replace("T", " ")
    return datetime.strptime(base, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def _to_local(dt_utc: datetime) -> datetime:
    return _as_utc(dt_utc).astimezone(get_local_timezone())


def _night_shift_uses_previous_date(local_dt: datetime) -> bool:
    """00:00–06:50 local still belongs to the night shift that started ~22:50 yesterday."""
    hour, minute = local_dt.hour, local_dt.minute
    return hour < 6 or (hour == 6 and minute <= 50)


def get_shift_date(dt_utc: datetime) -> date:
    local = _to_local(dt_utc)
    shift_day = local.date()
    if _night_shift_uses_previous_date(local):
        shift_day -= timedelta(days=1)
    return shift_day


def get_shift_name(dt_utc: datetime) -> str:
    return _SHIFT_NAMES[_compute_shift(dt_utc)]


def get_local_tz_abbr(dt_utc: Optional[datetime] = None) -> str:
    if dt_utc is None:
        dt_utc = datetime.now(timezone.utc)
    pref = load_shift_timezone()
    if pref:
        offset_h = parse_utc_offset_label(pref)
        if offset_h is not None:
            return format_utc_offset(offset_h)
    tz = get_local_timezone()
    if isinstance(tz, timezone):
        off = tz.utcoffset(_as_utc(dt_utc))
        if off is not None:
            return format_utc_offset(int(off.total_seconds() // 3600))
    local = _to_local(_as_utc(dt_utc))
    abbr = local.strftime("%Z")
    if abbr and len(abbr) <= 6 and " " not in abbr:
        return abbr
    return "UTC"


def get_shift_display(dt_utc: Optional[datetime] = None) -> dict:
    if dt_utc is None:
        dt_utc = datetime.now(timezone.utc)
    dt_utc = _as_utc(dt_utc)
    label = get_local_timezone_label()
    return {
        "name": get_shift_name(dt_utc),
        "date": get_shift_date(dt_utc).isoformat(),
        "tz_abbr": get_local_tz_abbr(dt_utc),
        "using_utc_fallback": label == "UTC (timezone not set)",
    }


_shift_ui_refresh_hook: Optional[Callable[[], None]] = None


def register_shift_ui_refresh(hook: Callable[[], None]) -> None:
    """Register a callback to refresh the shift label before ticket shift lookup."""
    global _shift_ui_refresh_hook
    _shift_ui_refresh_hook = hook


def _run_shift_ui_refresh() -> None:
    if _shift_ui_refresh_hook is None:
        return
    try:
        _shift_ui_refresh_hook()
    except Exception as e:
        logger.debug("Shift UI refresh failed: %s", e)


def _compute_shift(dt_utc):
    hour = _to_local(dt_utc).hour
    if 15 <= hour < 23:
        logger.debug("Requested shift type, returning AFTERNOON - 92077")
        return "92077"
    elif hour >= 23 or hour < 7:
        logger.debug("Requested shift type, returning NIGHT - 92078")
        return "92078"
    logger.debug("Requested shift type, returning MORNING - 92076")
    return "92076"


def get_shift(dt_utc):
    _run_shift_ui_refresh()
    return _compute_shift(dt_utc)


# -----------HELPERS------------

def add_images_to_issue(issue_key, image_paths, batch_size=10, max_batch_bytes=50 * 1024 * 1024):
    """Attach several local image files to a Jira issue using as few requests as possible.

    Files are validated first, then uploaded in batches (several files per POST)
    over a single reused connection.

    Returns a list of the attachment dicts Jira created. Files that were invalid
    or whose batch failed are logged and skipped.
    """
    logger.info("Request to add %d image(s) to issue %s", len(image_paths), issue_key)

    # --- Validate everything up front, without touching the network ---
    valid = []  # list of (path, filename, mime, size)
    for path in image_paths:
        if not os.path.isfile(path):
            logger.error("Image file not found: %s", path)
            continue
        size = os.path.getsize(path)
        if size == 0:
            logger.error("Image file is empty: %s", path)
            continue
        filename = os.path.basename(path)
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        valid.append((path, filename, mime, size))

    if not valid:
        return []

    # --- Group into batches by file count and total size ---
    batches, current, current_bytes = [], [], 0
    for item in valid:
        size = item[3]
        if current and (len(current) >= batch_size or current_bytes + size > max_batch_bytes):
            batches.append(current)
            current, current_bytes = [], 0
        current.append(item)
        current_bytes += size
    if current:
        batches.append(current)

    url = f"{JIRA_URL}/{issue_key}/attachments"
    headers = {
        "Authorization": f"Bearer {str(getPAT()).strip()}",  # fetched once, not per file
        "Accept": "application/json",
        "X-Atlassian-Token": "no-check",  # required; don't set Content-Type
    }

    results = []
    with requests.Session() as session:
        session.headers.update(headers)

        for i, batch in enumerate(batches, start=1):
            names = [b[1] for b in batch]
            logger.debug("Uploading batch %d/%d: %s", i, len(batches), names)
            try:
                with ExitStack() as stack:
                    files = [
                        ("file", (filename, stack.enter_context(open(path, "rb")), mime))
                        for path, filename, mime, _ in batch
                    ]
                    resp = session.post(
                        url,
                        files=files,
                        timeout=(5, 120),  # (connect, read) - batches can be slow
                    )
                resp.raise_for_status()
                attached = resp.json()
                results.extend(attached)
                logger.info("Attached %d file(s) to %s: %s", len(attached), issue_key, names)

            except requests.exceptions.HTTPError as e:
                status = e.response.status_code
                body = e.response.text[:500]
                if status == 401:
                    logger.error("Auth failed (401) attaching to %s - check the PAT", issue_key)
                elif status == 403:
                    logger.error(
                        "Forbidden (403) attaching to %s - missing 'Create Attachments' "
                        "permission or X-Atlassian-Token issue. Body: %s", issue_key, body,
                    )
                elif status == 404:
                    logger.error("Issue %s not found or not visible (404). Body: %s", issue_key, body)
                elif status == 413:
                    logger.error(
                        "Batch too large (413) for %s - lower max_batch_bytes. Files: %s",
                        issue_key, names,
                    )
                else:
                    logger.error("HTTP %s attaching %s to %s. Body: %s", status, names, issue_key, body)

            except requests.exceptions.Timeout:
                logger.error("Timeout attaching %s to %s", names, issue_key)
            except requests.exceptions.ConnectionError:
                logger.exception("Connection error attaching %s to %s", names, issue_key)
            except ValueError:
                logger.exception("Non-JSON response from Jira for %s on %s", names, issue_key)
            except Exception:
                logger.exception("Unexpected error attaching %s to %s", names, issue_key)

    logger.info("Finished: %d/%d file(s) attached to %s", len(results), len(valid), issue_key)
    return results


def mute_request(table, floor, formatted_datetime, shift, studioCode):
    logger.info("New MUTE_REQUEST for table %s", table)
    with WORKER_SEMAPHORE:
        date_only = formatted_datetime[:10]
        shift_date = get_shift_date(_utc_dt_from_jira_string(formatted_datetime)).isoformat()
        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "36"},
                "summary": "Table incident",
                "priority": {"id": "3"},
                "customfield_64796": {"id": "92710"},  # incident -> sound off
                "customfield_64799": {"id": "92723"},  # sound off details -> request by TM
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": studioCode}],
                "customfield_64652": [{"key": floor}],
                "customfield_64653": [{"key": table}],
                "customfield_64242": {"id": "91582"},
                "customfield_64244": {"id": "91589"},
                "customfield_18156": date_only,
                "customfield_64643": formatted_datetime,
                "customfield_17258": {"id": "17707"},
                "customfield_22051": {"id": shift},
                "customfield_16861": shift_date
            }
        }
        return _safe_post_issue(payload, "mute_request")


def auto_request(table, floor, formatted_datetime, shift, studioCode, studioName):
    logger.info("New AUTO_REQUEST for table %s", table)
    with WORKER_SEMAPHORE:
        date_only = formatted_datetime[:10]
        shift_date = get_shift_date(_utc_dt_from_jira_string(formatted_datetime)).isoformat()
        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "18202"},
                "summary": "Table incident",
                "priority": {"id": "3"},

                "customfield_54540": [{"key": "BODATA-1345079"}], #BO env
                "customfield_64241": [{"key": table}], #Affected table
                "customfield_51948": studioName,
                "customfield_31580": {"id": "72890"}, #Game incident -> Roulette games
                "customfield_64741": {"id": "92197"}, #What happened? -> LR in auto
                "customfield_64242": {"id": "91582"}, #Current state -> ongoing
                "customfield_64243": {"id": "91585"}, #Game resolution -> not affected
                "customfield_64244": {"id": "91589"}, #Resolve immediately -> no
                "customfield_18156": date_only, #Date of event
                "customfield_64643": formatted_datetime, #Issue start time
                "customfield_17258": {"id": "17707"}, #Table Availability -> not affected
                "customfield_64647": [{"id": "92063"}], #ANNOUNCEMENT NEEDED
                "customfield_64648": {"id": "92072"}, #OPERATIONAL ISSUE
                "customfield_22051": {"id": shift}, #Shift type
                "customfield_16861": shift_date #Shift date
            }
        }
        return _safe_post_issue(payload, "auto_request")

def payoutRequest(
    licensee,
    table,
    timeStamp,
    dateEvent,
    dateNow,
    gameID,
    description,
    relatedTo,
    link,
    shift,
    created_keys,
    keys_lock,
    casino_label=None,
    outcome=None,
    outcome_lock=None,
):
    """
    Create one payout ticket. Returns 0 on success, -1 on failure.
    On success appends the issue key to created_keys.
    """
    label = casino_label or str(table)
    logger.info("New PAYOUT_REQUEST for casino %s (table %s)", label, table)

    def _set_outcome(rc: int):
        if outcome is not None and outcome_lock is not None:
            with outcome_lock:
                outcome[label] = rc

    with WORKER_SEMAPHORE:
        game_ids = [g.strip() for g in str(gameID).split(",") if g.strip()]
        if not game_ids:
            game_ids = [str(gameID).strip()]
        if len(game_ids) >= 2:
            game_id_field = [game_ids[0], game_ids[-1]]
        else:
            game_id_field = [game_ids[0]]
        time_text = str(timeStamp).strip()
        if " - " in time_text:
            time_stamp_field = time_text
        elif len(game_ids) >= 2 and "," in time_text:
            time_parts = [x.strip() for x in time_text.split(",") if x.strip()]
            if len(time_parts) >= 2:
                time_stamp_field = f"{time_parts[0]} - {time_parts[-1]}"
            else:
                time_stamp_field = time_text
        else:
            time_stamp_field = time_text
        payload = {
            "fields": {
                "project": {"id": "45330"},
                "issuetype": {"id": "34403"},
                "summary": "Payout",

                "customfield_54540": [{"key": "BODATA-1345079"}], #boEnv
                "customfield_64606": [{"key": licensee}], #Licensee
                "customfield_64241": [{"key": table}], #Affected table
                "customfield_64607": {"id": "92891"}, #Game ID type -> gameID

                "customfield_64640": time_stamp_field, #Game Time Stamp
                "customfield_18156": dateEvent.isoformat(), #Date of event
                "customfield_54048": game_id_field, #Game Id
                "description": description, #description
                "customfield_64609": {"id": "92896"}, #Calculation type -> Refund tool
                "customfield_22051": {"id": shift}, #Shift type
                "customfield_16861": dateNow.isoformat(), #Shift date
                "customfield_64863": f'backoffice#/ext/bo-frontend/angular/#/gat/view/{gameID}',
            }
        }
        if relatedTo == "tts":
            payload["fields"]["customfield_69477"] = {"id": "99235"}
            payload["fields"]["customfield_64610"] = normalize_tts_related_reference(link)
        else:
            payload["fields"]["customfield_69477"] = {"id": "99236"}
            payload["fields"]["customfield_69240"] = normalize_jira_related_reference(link)
        MAX_RETRIES = 6
        BASE_DELAY = 1  # seconds
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            except requests.RequestException as e:
                logger.error("Network error in payout_request for casino %s: %s", label, e)
                _set_outcome(-1)
                return -1
            except Exception as e:
                logger.error("Unexpected error in payoutRequest for casino %s: %s", label, e)
                _set_outcome(-1)
                return -1
            if response.status_code == 429:
                wait = BASE_DELAY * (3 ** (attempt - 1))  # 3, 9, 27, 81 seconds
                logger.warning("[payout_request] Rate limited (attempt %d/%d), retrying in %ds", attempt, MAX_RETRIES, wait)
                time.sleep(wait)
                continue
            key = _handle_response(response, "payout_request", open_browser=False)
            if key:
                with keys_lock:
                    created_keys.append(key)
                _set_outcome(0)
                return 0
            logger.error("payout_request handler reported failure for casino %s", label)
            _set_outcome(-1)
            return -1
        logger.error("payout_request exhausted all %d retries for casino %s, giving up", MAX_RETRIES, label)
        _set_outcome(-1)
        return -1

def close_request(table, floor, formatted_datetime, shift, tableName, studioCode, studioName):
    logger.info("New CLOSE_REQUEST for table %s", table)
    tableNameFormated = tableName.split("-", 1)[0]
    with WORKER_SEMAPHORE:
        date_only = formatted_datetime[:10]
        shift_date = get_shift_date(_utc_dt_from_jira_string(formatted_datetime)).isoformat()
        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "36"},
                "summary": "Table incident",
                "priority": {"id": "3"},
                "customfield_64796": {"id": "92709"},
                "customfield_64862": {"id": "93202"},
                "customfield_64801": [{"id": "92737"}],
                "customfield_18186": [{"id": "93276"}],
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": studioCode}],
                "customfield_64652": [{"key": floor}],
                "customfield_64653": [{"key": table}],
                "customfield_51948": studioName,
                "customfield_65442": tableNameFormated,
                "customfield_64242": {"id": "91582"},
                "customfield_64244": {"id": "91589"},
                "customfield_64647": [{"id": "92063"}], #ANNOUNCEMENT NEEDED
                "customfield_64648": {"id": "92072"}, #OPERATIONAL ISSUE
                "customfield_18156": date_only,
                "customfield_17258": {"id": "17706"},
                "customfield_12763": [{"id": "30602"}],
                "customfield_64644": formatted_datetime,
                "customfield_22051": {"id": shift},
                "customfield_16861": shift_date
            }
        }
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            result = _handle_response(response, "close_request")
            if result is None:
                logger.error("close_request handler reported failure for table %s", table)
                return -1
            return 0
        except requests.Timeout as e:
            logger.error("close_request timed out for table %s: %s", table, e)
            return -2
        except requests.RequestException as e:
            logger.error("Network error in close_request for table %s: %s", table, e)
            return -1

def _valid_request_time_range(start_time, end_time):
    """Reject invalid or reversed Jira timestamps before creating any ticket."""
    try:
        start = datetime.fromisoformat(start_time)
        end = datetime.fromisoformat(end_time)
        valid = start <= end
    except (ValueError, TypeError):
        valid = False
    if not valid:
        logger.error("Ticket blocked: invalid time range start=%s end=%s", start_time, end_time)
    return valid


def issue_request(table, floor, startTime, endTime, gameID, shift, issue_type, tableName, description, studioCode, studioName, timeStamp, images, table_number=None, shakers=None, winning_number=None, card_issue=None, table_equipment=None, dealer_module=None, integrity_signal=None):
    if not _valid_request_time_range(startTime, endTime):
        return -1
    logger.info("New issue_request for table %s", table)
    tableNameFormated = tableName.split("-", 1)[0] if tableName else ""
    game_id = str(gameID or "").strip()
    with WORKER_SEMAPHORE:
        date_only = startTime[:10]
        shift_date = get_shift_date(_utc_dt_from_jira_string(startTime)).isoformat()

        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "18202"},
                "summary": "Table incident",
                "description": description,
                "priority": {"id": "4"},

                "customfield_54540": [{"key": "BODATA-1345079"}],  # BO Environment
                "customfield_64241": [{"key": table}],  # Affected table (assets)
                "customfield_51948": studioName,  # Studio

                "customfield_64242": {"id": "91583"},  # Current state -> Resolved
                "customfield_64243": {"id": "91586"},  # Game Resolution -> Resolved
                "customfield_64244": {"id": "91588"},  # Resolve immediately -> Yes
                "customfield_18156": date_only,  # Date of event
                "customfield_22051": {"id": shift},  # Shift type (local tz via get_shift)
                "customfield_16861": shift_date,  # Shift date
            }
        }
        if game_id:
            payload["fields"]["customfield_54048"] = [game_id]  # Game Id
            if timeStamp:
                payload["fields"]["customfield_64640"] = timeStamp  # Game time stamp
            payload["fields"]["customfield_64863"] = (
                f"backoffice#/ext/bo-frontend/angular/#/gat/view/{game_id}"
            )
        if tableNameFormated:
            payload["fields"]["customfield_10649"] = tableNameFormated  # Table Name
        if table_number:
            payload["fields"]["customfield_18301"] = str(table_number)  # Table Number

        match issue_type:
            case 0:
                # Crazy Pachinko — Sensor malfunction TOP (discovered via Custom Field pack)
                payload["fields"].update({
                    "customfield_31580": {"id": "72887"},  # Game incident -> Pachinko bonus round
                    "customfield_64750": {"id": "92428"},  # What happened with Pachinko? -> Sensor(s) malfunction
                    "customfield_64773": [{"id": "92643"}],  # Affected component -> Top sensor
                    "customfield_64584": [{"id": "92821"}],  # Top Sensor actions -> 1. Result entered manually
                })
            case 1:
                # Crazy Pachinko — Sensor malfunction BOTTOM (Custom Field pack)
                payload["fields"].update({
                    "customfield_31580": {"id": "72887"},  # Game incident -> Pachinko bonus round
                    "customfield_64750": {"id": "92428"},  # What happened with Pachinko? -> Sensor(s) malfunction
                    "customfield_64773": [{"id": "92637"}],  # Affected component -> Bottom sensor
                    "customfield_64590": [{"id": "92837"}],  # Bottom sensor actions -> Correct result entered manually
                })
            case 2:
                # Crazy Pachinko — Puck stuck (Custom Field pack; ignore unrelated Dice/Bingo/Opsdesk noise)
                payload["fields"].update({
                    "customfield_31580": {"id": "72887"},  # Game incident -> Pachinko bonus round
                    "customfield_64750": {"id": "92426"},  # What happened with Pachinko? -> Puck stuck in the wall
                    "customfield_64773": [{"id": "92641"}],  # Affected component -> Puck
                    "customfield_64569": [{"id": "92780"}],  # Puck jumped/dropped actions -> REDROP was made
                })
            case 3:
                # Crazy Pachinko — Puck fell (Custom Field pack; ignore unrelated Dice/Bingo/Opsdesk noise)
                payload["fields"].update({
                    "customfield_31580": {"id": "72887"},  # Game incident -> Pachinko bonus round
                    "customfield_64750": {"id": "92423"},  # What happened with Pachinko? -> Puck fell out from the wall
                    "customfield_64773": [{"id": "92641"}],  # Affected component -> Puck
                    "customfield_64569": [{"id": "92780"}],  # Puck jumped/dropped actions -> REDROP was made
                })
            case 4:
                # Crazy Pachinko — Puck not delivered to GH (pack meta said "Puck fell" but 64750=92419)
                payload["fields"].update({
                    "customfield_31580": {"id": "72887"},  # Game incident -> Pachinko bonus round
                    "customfield_64750": {"id": "92419"},  # What happened with Pachinko? -> CP - Puck not delivered to GH
                    "customfield_64773": [{"id": "92638"}, {"id": "92641"}],  # Elevator + Puck
                    "customfield_64597": [{"id": "92866"}],  # Elevator actions -> Puck removed by hand
                })
            case 5:
                payload["fields"].update({  # Elevator stopped working
                    "customfield_31580": {"id": "72887"}, #Crazy pachinko bonus round
                    "customfield_64750": {"id": "92415"}, #What happened with pachinko? -> Elevator stopped working
                    "customfield_64773": [{"id": "92638"}], #Affected component -> elevator
                    "customfield_64597": [{"id": "92866"}], #Actions taken bottom -> puck removed by hand.
                })
            case 6:
                payload["fields"].update({  # Puck angle
                    "customfield_31580": {"id": "72887"}, #Crazy pachinko bonus round
                    "customfield_64750": {"id": "92417"}, #What happened with pachinko? -> angle
                    "customfield_64773": [{"id": "92641"}], #Affected component -> puck
                })
            case 9: #dice_recognition
                payload["fields"].update({
                    "customfield_31580": {"id": "72883"},
                    "customfield_64553": [{"id": "92023"}],
                    "customfield_64556": [{"id": "92035"}],
                    "customfield_64745": {"id": "92258"},
                    "customfield_64769": [{"id": "92603"}],
                })
            case 10: #dice_jumped
                payload["fields"].update({
                    "customfield_31580": {"id": "72883"},
                    "customfield_64553": [{"id": "92019"}],
                    "customfield_64555": [{"id": "92029"}, {"id": "92030"}],
                    "customfield_64556": [{"id": "92035"}],
                    "customfield_64745": {"id": "92252"},
                    "customfield_64769": [{"id": "92604"}],
                })
            case 11: #balls_not_floating (numeric / Game screen)
                payload["fields"].update({
                    "customfield_31580": {"id": "72875"},
                    "customfield_64243": {"id": "91586"},
                    "customfield_64746": {"id": "92384"},
                    "customfield_64763": [{"id": "92514"}],
                    "description": "Video turned off, balls were mixed, video turned back on. Game resumed.",
                })
            case 12: #No ball at top
                payload["fields"].update({
                    "customfield_31580": {"id": "72875"}, # Game incidentRequired -> Bingo Games
                    "customfield_64746": {"id": "92396"},  # What happened with Bingo Games? -> No ball at the top
                    "description": "No ball reached top valve. SSS resumed the game.",
                })
            case 13: #ball fell back into the bulb (cancelled)
                payload["fields"].update({
                    "customfield_31580": {"id": "72875"},  # Game incidentRequired -> Bingo Games
                    "customfield_64746": {"id": "92379"},  # What happened with Bingo Games?Required -> Ball fell back in to the BULB
                    "customfield_64243": {"id": "91584"},  # Game ResolutionRequired -> Cancelled
                    "description": "One ball reached the top valve but fell back into the bulb. The game was cancelled.",
                })
            case 8: #dice on edge
                payload["fields"].update({
                    "customfield_31580": {"id": "72883"}, 
                    "customfield_64553": [{"id": "92019"}],
                    "customfield_64745": {"id": "92254"},
                    "customfield_64769": [{"id": "92604"}],
                })
            case 7:
                payload["fields"].update({
                    "customfield_31580": {"id": "72887"},
                    "customfield_64750": {"id": "92428"},
                    "customfield_64773": [{"id": "92643"}, {"id": "92637"}],
                    "customfield_64584": [{"id": "92821"}],
                    "customfield_64590": [{"id": "92837"}],
                })
            case "blackjack_card_change_blue":
                payload["fields"].update({
                    "customfield_31580": {"id": "72876"},  # Card Games
                    "customfield_64743": {"id": "92216"},  # Card change/Shuffle issues
                    "customfield_64768": [{"id": "92587"}],  # Cards Blue
                })
            case "sbj_trap_door" | "sbj_disposal_box":
                # Scalable Blackjack — Trap door / Disposal box
                ci = card_issue if isinstance(card_issue, dict) else {}
                color = str(ci.get("color") or "blue").strip().casefold()
                if color not in ("blue", "red"):
                    logger.error("Scalable BJ ticket needs Cards Blue or Red")
                    return -1
                components = [{"id": "92587" if color == "blue" else "92588"}]
                payload["fields"].update({
                    "customfield_31580": {"id": "72876"},  # Game incident -> Card Games
                })
                if color == "blue":
                    payload["fields"]["customfield_18226"] = [{"id": "19534"}]  # cards placed correctly
                else:
                    payload["fields"]["customfield_18146"] = [{"id": "19533"}]  # cards placed correctly
                if issue_type == "sbj_trap_door":
                    trap_id = str(ci.get("trap_issue_id") or "").strip()
                    if trap_id not in ("95166", "95167", "95168"):
                        logger.error("Invalid trap door issue id: %s", trap_id)
                        return -1
                    if ci.get("trap_door"):
                        components.append({"id": "92600"})  # Trap door
                    if ci.get("trap_door_button"):
                        components.append({"id": "92601"})  # Trap door Button
                        payload["fields"]["customfield_20540"] = [{"id": "24592"}]  # Pressed to open
                    payload["fields"].update({
                        "customfield_64743": {"id": "92242"},  # What happened -> Trap door issue
                        "customfield_66640": {"id": trap_id},
                        "customfield_64768": components,
                    })
                else:
                    disposal_id = str(ci.get("disposal_issue_id") or "").strip()
                    if disposal_id not in ("95169", "95170", "95171", "95172"):
                        logger.error("Invalid disposal box issue id: %s", disposal_id)
                        return -1
                    payload["fields"].update({
                        "customfield_64743": {"id": "92228"},  # What happened -> Disposal Box Issue
                        "customfield_66641": {"id": disposal_id},
                        "customfield_64768": components,
                    })
            case "shaker_issue":
                if not shakers or any(n not in (1, 2, 3, 4) for n in shakers):
                    logger.error("Invalid shaker numbers: %s", shakers)
                    return -1
                payload["fields"].update({
                    "customfield_31580": {"id": "72883"},
                    "customfield_64553": [{"id": "92019"}],
                    "customfield_64555": [{"id": "92029"}, {"id": "92030"}],
                    "customfield_64556": [{"id": "92035"}],
                    "customfield_64745": {"id": "92373"},
                    "customfield_64769": [{"id": "92602"}],
                    "customfield_66042": [{"id": str(94363 + n)} for n in shakers],
                })
            case "balls_not_floating" | "balls_not_floating_undo":
                payload["fields"].update({
                    "customfield_31580": {"id": "72875"},
                    "customfield_64243": {"id": "91586" if issue_type == "balls_not_floating_undo" else "91584"},
                    "customfield_64746": {"id": "92384"},
                    "customfield_64763": [{"id": "92514"}],
                })
                if issue_type == "balls_not_floating_undo":
                    payload["fields"]["customfield_64854"] = [{"id": "92295"}]
                    payload["fields"]["description"] = (
                        "Video turned off, balls were mixed, video turned back on. Game resumed."
                    )
            case "ball_stuck_valve":
                payload["fields"].update({
                    "customfield_31580": {"id": "72875"},
                    "customfield_64746": {"id": "111861"},
                    "customfield_64763": [{"id": "92514"}],
                    "customfield_64854": [{"id": "92295"}],
                })
            case "roulette_wrong_number":
                payload["fields"].update({
                    "customfield_31580": {"id": "72890"},
                    "customfield_64243": {"id": "91587"},
                    "customfield_64741": {"id": "92204"},
                    "customfield_64766": [{"id": "92560"}],
                    "customfield_18140": [{"id": "18860"}],
                })
            case "integrity_signal_false":
                # Integrity signal - False/ No issue found (BJ + Roulette)
                ig = integrity_signal if isinstance(integrity_signal, dict) else {}
                components = []
                if ig.get("integrity"):
                    components.append({"id": "106369"})  # INTEGRITY signal
                if ig.get("integrity_2"):
                    components.append({"id": "106370"})  # INTEGRITY 2 signal
                if not components:
                    logger.error("Integrity ticket needs INTEGRITY and/or INTEGRITY 2")
                    return -1
                actions = []
                if ig.get("game_resumed"):
                    actions.append({"id": "106371"})  # Game resumed
                if ig.get("game_settled_bo"):
                    actions.append({"id": "106372"})  # Game settled in BO
                if not actions:
                    logger.error("Integrity ticket needs at least one action taken")
                    return -1
                payload["fields"].update({
                    "customfield_31580": {"id": "106368"},  # Integrity signal - False/ No issue found
                    "customfield_75242": components,
                    "customfield_73940": actions,
                })
            case "roulette_winning_not_captured":
                # Winning number did not capture (field pack 64741=92203)
                wn = winning_number if isinstance(winning_number, dict) else {}
                auto = bool(wn.get("auto_capture"))
                nano = bool(wn.get("nano_poler"))
                if not auto and not nano:
                    logger.error("Winning number ticket needs Auto Capture and/or Nano-Poler")
                    return -1
                components = []
                if auto:
                    components.append({"id": "92560"})  # Auto Capture
                if nano:
                    components.append({"id": "92569"})  # Nano-Poler
                payload["fields"].update({
                    "customfield_31580": {"id": "72890"},  # Game incident -> Roulette Games
                    "customfield_64741": {"id": "92203"},  # What happened -> Winning number did not capture
                    "customfield_64766": components,
                })
                if auto:
                    actions = []
                    if wn.get("game_recalculated"):
                        actions.append({"id": "18860"})  # 1. game re-calculated
                    if wn.get("winning_number_entered"):
                        actions.append({"id": "18861"})  # 2. winning number entered
                    if not actions:
                        logger.error("Auto Capture selected without actions")
                        return -1
                    payload["fields"]["customfield_18140"] = actions
                if nano:
                    # Nano-Poler selected ⇒ re-plug is implied
                    payload["fields"]["customfield_18194"] = [{"id": "19135"}]
            case "roulette_wheel":
                # Wheel does not respond (field pack: 64741=92200, Nano-Poler + re-plug)
                payload["fields"].update({
                    "customfield_31580": {"id": "72890"},  # Game incident -> Roulette Games
                    "customfield_64741": {"id": "92200"},  # What happened -> Wheel does not respond
                    "customfield_64766": [{"id": "92569"}],  # Affected component -> Nano-Poler
                    "customfield_18194": [{"id": "19135"}],  # Nano-poler actions -> 1. re-plug
                })
            case "roulette_launch" | "roulette_sensor":
                payload["fields"].update({
                    "customfield_31580": {"id": "72890"},
                    "customfield_64741": {"id": "92198"},
                    "customfield_64766": [{"id": "92550" if issue_type == "roulette_launch" else "92555"}],
                })
                if issue_type == "roulette_launch":
                    payload["fields"]["customfield_18312"] = {"id": "19560"}
                else:
                    payload["fields"]["customfield_18316"] = {"id": "19568"}
            case "ball_fell_into_bulb" | "ball_fell_into_bulb_resolved":
                payload["fields"].update({
                    "customfield_31580": {"id": "72875"},
                    "customfield_64243": {
                        "id": "91586" if issue_type == "ball_fell_into_bulb_resolved" else "91584"
                    },
                    "customfield_64746": {"id": "92379"},
                    "customfield_64763": [{"id": "92514"}],
                })
            case "table_equipment_monitor_video":
                # Table Equipment — Monitor stopped receiving video signal
                te = table_equipment if isinstance(table_equipment, dict) else {}
                components = []
                if te.get("dealer_pc"):
                    components.append({"id": "19021"})
                if te.get("hdmi_receiver"):
                    components.append({"id": "19024"})
                if te.get("hdmi_transmitter"):
                    components.append({"id": "19025"})
                if te.get("power_cable"):
                    components.append({"id": "34343"})
                if not components:
                    logger.error("Table equipment ticket needs at least one affected component")
                    return -1
                resolution_id = str(te.get("resolution_id") or "").strip()
                if not game_id:
                    resolution_id = "91585"  # Not affected when no game is linked
                elif resolution_id not in ("91584", "91586", "91585"):
                    resolution_id = "91586"
                payload["fields"].update({
                    "customfield_31580": {"id": "72893"},  # Game incident -> Table Equipment
                    "customfield_18191": {"id": "25928"},  # Monitor stopped receiving video signal
                    "customfield_18176": components,
                    "customfield_64243": {"id": resolution_id},
                })
                # Actions taken are implied by the selected components.
                if te.get("dealer_pc"):
                    payload["fields"]["customfield_18196"] = [{"id": "19137"}]  # hard re-boot
                if te.get("hdmi_receiver"):
                    payload["fields"]["customfield_18199"] = [{"id": "19142"}]  # re-plug
                if te.get("hdmi_transmitter"):
                    payload["fields"]["customfield_18200"] = [{"id": "19143"}]  # re-plug
                if te.get("power_cable"):
                    payload["fields"]["customfield_64574"] = [{"id": "92790"}]  # re-plug
            case "dealer_module_browser_crash" | "dealer_module_dm_closed":
                # Dealer Module — Browser Crash / DM Closed
                dm = dealer_module if isinstance(dealer_module, dict) else {}
                if not dm.get("module"):
                    logger.error("Dealer Module ticket needs Module component")
                    return -1
                resolution_id = str(dm.get("resolution_id") or "").strip()
                if game_id:
                    if resolution_id not in ("91584", "91585", "91586"):
                        resolution_id = "91586"
                else:
                    # No game ID → Resolved / Canceled only (Not affected not allowed)
                    if resolution_id not in ("91584", "91586"):
                        resolution_id = "91586"
                what_happened = (
                    "19080" if issue_type == "dealer_module_dm_closed" else "19203"
                )  # DM Closed vs Browser Crash
                payload["fields"].update({
                    "customfield_31580": {"id": "72882"},  # Game incident -> Dealer Module
                    "customfield_18189": {"id": what_happened},
                    "customfield_18174": [{"id": "19007"}],  # Affected component -> Module
                    "customfield_18205": [{"id": "19151"}],  # Module actions -> re-open
                    "customfield_64243": {"id": resolution_id},
                })
            case _:
                logger.error("Invalid issue type: %s", issue_type)
                return -1

        # Signals/Game downtime: same start/end → not affected; else unavailability window
        if startTime == endTime:
            payload["fields"].update({
                    "customfield_64643": startTime,  # Issue start time
                    "customfield_18169": endTime,  # Issue end time
                    "customfield_17258": {"id": "17707"},  # Table Availability -> not affected
                })
        else:
            payload["fields"].update({
                    "customfield_17258": {"id": "17706"},  # Table Availability -> Affected
                    "customfield_12763": [{"id": "30602"}],  # All platforms
                    "customfield_64644": startTime,  # Unavailability start
                    "customfield_64645": endTime,  # Unavailability end
                })

        return _safe_post_issue(payload, "issue_request", images=images)

def dt_request(table, floor, startTime, endTime, gameID, shift, dt_type, tableName, description, studioCode, studioName):
    if not _valid_request_time_range(startTime, endTime):
        return -1
    logger.info("New DT_REQUEST for table %s", table)
    tableNameFormated = tableName.split("-", 1)[0]
    with WORKER_SEMAPHORE:
        date_only = startTime[:10]
        shift_date = get_shift_date(_utc_dt_from_jira_string(startTime)).isoformat()
        match dt_type:
            case 0: type_code = "92759"  # SOS
            case 1: type_code = "93285"  # T3
            case 2: type_code = "93286"  # Wheel
            case 3: type_code = "93273"  # Layout
            case 4: type_code = "93260"  # Facility
            case 6: type_code = "92754"  # Promo DT -> Decoration installation
            case _:
                logger.error("Invalid DT type: %s", dt_type)
                return -1

        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "36"},
                "summary": "Table incident",
                "priority": {"id": "3"},
                "customfield_64796": {"id": "92709"},
                "customfield_64862": {"id": "93202"},
                "customfield_64801": [{"id": "92737"}],
                "customfield_18186": [{"id": type_code}],
                "customfield_51948": studioName,
                "customfield_65442": tableNameFormated,
                "customfield_54048": [gameID],
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": studioCode}],
                "customfield_64652": [{"key": floor}],
                "customfield_64653": [{"key": table}],
                "customfield_64242": {"id": "91583"},
                "customfield_64244": {"id": "91588"},
                "customfield_18156": date_only,
                "customfield_17258": {"id": "17706"},
                "customfield_12763": [{"id": "30602"}],
                "customfield_64644": startTime,
                "customfield_64645": endTime,
                "customfield_22051": {"id": shift},
                "customfield_16861": shift_date,
                "description": description
            }
        }
        if dt_type == 6:
            # Promo DT: announcement + game resolution always set.
            payload["fields"]["customfield_64647"] = [{"id": "92063"}]  # Announcement needed? -> Yes
            payload["fields"]["customfield_64648"] = {"id": "92073"}  # Promotion maintenance
            payload["fields"]["customfield_64243"] = {"id": "91585"}  # Game Resolution -> Not affected
        elif gameID.strip():
            payload["fields"]["customfield_64243"] = {"id": "91586"}

        return _safe_post_issue(payload, "dt_request")

def cleaning_request(
    table,
    floor,
    startTime,
    endTime,
    gameID,
    shift,
    tableName,
    studioCode,
    studioName,
    table_number=None,
    notify_timeout=False,
):
    """Create one daily-cleaning ticket. Returns 0 / -1 / -2. UI owns timeout popups."""
    if not _valid_request_time_range(startTime, endTime):
        return -1
    logger.info("New CLEANING_REQUEST for table %s", table)
    tableNameFormated = tableName.split("-", 1)[0]
    with WORKER_SEMAPHORE:
        date_only = startTime[:10]
        shift_date = get_shift_date(_utc_dt_from_jira_string(startTime)).isoformat()
        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "36"},
                "summary": "Table incident",
                "priority": {"id": "3"},
                "customfield_64796": {"id": "92707"},
                "customfield_64797": {"id": "92712"},  # table closed
                "customfield_51948": studioName,
                "customfield_65442": tableNameFormated,
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": studioCode}],
                "customfield_64652": [{"key": floor}],
                "customfield_64653": [{"key": table}],
                "customfield_64242": {"id": "91583"},
                "customfield_64244": {"id": "91588"},
                "customfield_18156": date_only,
                "customfield_17258": {"id": "17706"},
                "customfield_12763": [{"id": "30602"}],
                "customfield_64644": startTime,
                "customfield_64645": endTime,
                "customfield_22051": {"id": shift},
                "customfield_16861": shift_date
            }
        }
        return _safe_post_issue(payload, "cleaning_request")


def cleaning(tables, startTime, endTime, on_table_done=None):
    """Create daily cleaning tickets; returns {"errors": [...], "timeouts": [...]}."""
    if not tables:
        return {"errors": [], "timeouts": []}

    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dtA_utc)

    jobs = []
    for x in tables:
        logger.info("Request to daily cleaning for table %s", x)
        currentTable, currentGF, studioCode = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
            continue
        studioName = getStudioName(studioCode)
        tableName = getTableName(x)
        jobs.append(
            (
                str(x),
                cleaning_request,
                (
                    currentTable,
                    currentGF,
                    formattedA,
                    formattedB,
                    "",
                    shift,
                    tableName,
                    studioCode,
                    studioName,
                ),
                {"table_number": x, "notify_timeout": False},
            )
        )
    return _run_parallel_table_jobs(jobs, on_table_done=on_table_done)

def mute(tables, startTime, on_table_done=None):
    """Create mute tickets; returns {"errors": [...], "timeouts": [...]}."""
    if not tables:
        return {"errors": [], "timeouts": []}
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    jobs = []
    for x in tables:
        logger.info("Request to mute table %s at %s", x, formatted)
        currentTable, currentGF, studioCode = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
            continue
        jobs.append(
            (
                str(x),
                mute_request,
                (currentTable, currentGF, formatted, shift, studioCode),
                {},
            )
        )
    return _run_parallel_table_jobs(jobs, on_table_done=on_table_done)


def autoRoulette(tables, startTime, on_table_done=None):
    """Create LR auto tickets; returns {"errors": [...], "timeouts": [...]}."""
    if not tables:
        return {"errors": [], "timeouts": []}
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    jobs = []
    for x in tables:
        logger.info("Request to autoRoulette table %s at %s", x, formatted)
        currentTable, currentGF, studioCode = getTable(x)
        studioName = getStudioName(studioCode)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
            continue
        jobs.append(
            (
                str(x),
                auto_request,
                (currentTable, currentGF, formatted, shift, studioCode, studioName),
                {},
            )
        )
    return _run_parallel_table_jobs(jobs, on_table_done=on_table_done)


def close(tables, startTime, on_table_done=None):
    """Create close tickets; returns {"errors": [...], "timeouts": [...]}."""
    if not tables:
        return {"errors": [], "timeouts": []}
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    jobs = []
    for x in tables:
        logger.info("Request to close table %s at %s", x, formatted)
        currentTable, currentGF, studioCode = getTable(x)
        studioName = getStudioName(studioCode)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
            continue
        tableName = getTableName(x)
        jobs.append(
            (
                str(x),
                close_request,
                (currentTable, currentGF, formatted, shift, tableName, studioCode, studioName),
                {},
            )
        )
    return _run_parallel_table_jobs(jobs, on_table_done=on_table_done)

def gameIssue(table, startTime, endTime, gameID, issue_type, timestamp, images, description="", shakers=None, winning_number=None, card_issue=None, table_equipment=None, dealer_module=None, integrity_signal=None):
    """Create one gameIssue ticket; returns 0 / -1 / -2."""
    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    logger.info("Request to game issue table %s at %s", table, formattedA)
    currentTable, currentGF, studioCode = getTable(table)
    studioName = getStudioName(studioCode)
    if currentTable == -1:
        logger.warning("Table %s not found, ignoring", table)
        return -1
    tableName = getTableName(table)
    shift = get_shift(dtA_utc)
    result_box = {"rc": -1}

    def run():
        result_box["rc"] = issue_request(
            currentTable,
            currentGF,
            formattedA,
            formattedB,
            gameID,
            shift,
            issue_type,
            tableName,
            description,
            studioCode,
            studioName,
            timestamp,
            images,
            table_number=table,
            shakers=shakers,
            winning_number=winning_number,
            card_issue=card_issue,
            table_equipment=table_equipment,
            dealer_module=dealer_module,
            integrity_signal=integrity_signal,
        )

    thread = threading.Thread(target=run, daemon=True)
    logger.debug("Spawning thread for issueType (type %s) on table %s", issue_type, table)
    thread.start()
    thread.join(timeout=_TABLE_JOB_JOIN_TIMEOUT_S)
    if thread.is_alive():
        logger.error("issue did not finish within %ss for table %s", _TABLE_JOB_JOIN_TIMEOUT_S, table)
        return -2
    return int(result_box.get("rc", -1))


def dt(table, startTime, endTime, gameID, dt_type, description=""):
    """Create one downtime/cleaning ticket; returns 0 / -1 / -2."""
    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    logger.info("Request to downtime table %s at %s", table, formattedA)
    currentTable, currentGF, studioCode = getTable(table)
    studioName = getStudioName(studioCode)
    if currentTable == -1:
        logger.warning("Table %s not found, ignoring", table)
        return -1
    tableName = getTableName(table)
    shift = get_shift(dtA_utc)
    result_box = {"rc": -1}

    def run():
        if dt_type != 5:
            result_box["rc"] = dt_request(
                currentTable,
                currentGF,
                formattedA,
                formattedB,
                gameID,
                shift,
                dt_type,
                tableName,
                description,
                studioCode,
                studioName,
            )
        else:
            result_box["rc"] = cleaning_request(
                currentTable,
                currentGF,
                formattedA,
                formattedB,
                gameID,
                shift,
                tableName,
                studioCode,
                studioName,
                table_number=table,
                notify_timeout=False,
            )

    thread = threading.Thread(target=run, daemon=True)
    logger.debug("Spawning thread for dt (type %s) on table %s", dt_type, table)
    thread.start()
    thread.join(timeout=_TABLE_JOB_JOIN_TIMEOUT_S)
    if thread.is_alive():
        logger.error("dt did not finish within %ss for table %s", _TABLE_JOB_JOIN_TIMEOUT_S, table)
        return -2
    return int(result_box.get("rc", -1))


def dts(tables, startTime, endTime, gameID, dt_type, description="", on_table_done=None):
    """Create downtime tickets for many tables; returns {"errors": [...], "timeouts": [...]}."""
    if not tables:
        return {"errors": [], "timeouts": []}

    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dtA_utc)

    jobs = []
    for x in tables:
        logger.info("Request to downtime table %s at %s", x, formattedA)
        currentTable, currentGF, studioCode = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
            continue
        studioName = getStudioName(studioCode)
        tableName = getTableName(x)
        if dt_type != 5:
            jobs.append(
                (
                    str(x),
                    dt_request,
                    (
                        currentTable,
                        currentGF,
                        formattedA,
                        formattedB,
                        gameID,
                        shift,
                        dt_type,
                        tableName,
                        description,
                        studioCode,
                        studioName,
                    ),
                    {},
                )
            )
        else:
            jobs.append(
                (
                    str(x),
                    cleaning_request,
                    (
                        currentTable,
                        currentGF,
                        formattedA,
                        formattedB,
                        gameID,
                        shift,
                        tableName,
                        studioCode,
                        studioName,
                    ),
                    {"table_number": x, "notify_timeout": False},
                )
            )
    return _run_parallel_table_jobs(jobs, on_table_done=on_table_done)

def factory_root_dir() -> Path:
    """Root folder for refund output and preferences.txt (override with TICKET_FACTORY_DIR)."""
    factoryFolder = f"{os.path.expanduser("~/Documents")}/factory"
    return Path(os.environ.get("TICKET_FACTORY_DIR", factoryFolder))


def payout_preferences_path() -> Path:
    return factory_root_dir() / "preferences.txt"


def _read_payout_preferences_raw() -> dict:
    path = payout_preferences_path()
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError, TypeError) as e:
        logger.warning("Could not read payout preferences from %s: %s", path, e)
        return {}


def load_payout_preferences():
    """Read payout UI state from preferences.txt (JSON)."""
    data = _read_payout_preferences_raw()
    return {
        "funds_transfer_casinos": list(data.get("funds_transfer_casinos", [])),
        "transaction_ids_casinos": list(data.get("transaction_ids_casinos", [])),
        "open_individual_payout_tabs": bool(data.get("open_individual_payout_tabs", False)),
    }


def _write_payout_preferences_merged(updates: dict) -> None:
    root = factory_root_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.error("Could not create factory directory %s: %s", root, e)
        return
    path = payout_preferences_path()
    base = _read_payout_preferences_raw()
    for key, value in updates.items():
        if value is None:
            base.pop(key, None)
        else:
            base[key] = value
    if "funds_transfer_casinos" in base:
        base["funds_transfer_casinos"] = sorted(base["funds_transfer_casinos"])
    if "transaction_ids_casinos" in base:
        base["transaction_ids_casinos"] = sorted(base["transaction_ids_casinos"])
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(base, f, indent=2)
        logger.info("Saved payout preferences to %s", path)
    except OSError as e:
        logger.error("Could not write payout preferences to %s: %s", path, e)


def save_payout_preferences(funds_transfer_casinos, transaction_ids_casinos):
    """Persist casino checkbox lists; preserves other keys (e.g. open_individual_payout_tabs)."""
    _write_payout_preferences_merged(
        {
            "funds_transfer_casinos": list(funds_transfer_casinos),
            "transaction_ids_casinos": list(transaction_ids_casinos),
        }
    )


def save_open_individual_payout_tabs_preference(enabled: bool):
    """Persist 'also open each payout issue' checkbox."""
    _write_payout_preferences_merged({"open_individual_payout_tabs": bool(enabled)})


def load_hide_divide_refunds() -> bool:
    """Show Divide Refunds unless the user has chosen to hide it."""
    value = _read_payout_preferences_raw().get("hide_divide_refunds", False)
    return value if isinstance(value, bool) else False


def save_hide_divide_refunds(enabled: bool) -> None:
    _write_payout_preferences_merged({"hide_divide_refunds": bool(enabled)})


def load_ui_shell() -> str:
    """Which UI shell to launch: ``classic`` or ``tabbed``.

    Missing / unreadable / gibberish preferences always fall back to classic.
    Legacy values ``fusion`` / ``default`` are accepted as aliases.
    """
    from app_info import (  # local import avoids cycles
        UI_SHELL_ALIASES,
        UI_SHELL_CHOICES,
        UI_SHELL_CLASSIC,
    )

    raw = _read_payout_preferences_raw().get("ui_shell", UI_SHELL_CLASSIC)
    value = str(raw or "").strip().lower()
    value = UI_SHELL_ALIASES.get(value, value)
    return value if value in UI_SHELL_CHOICES else UI_SHELL_CLASSIC


def save_ui_shell(shell: str) -> str:
    """Persist UI shell preference; returns the value actually stored (after validation)."""
    from app_info import UI_SHELL_ALIASES, UI_SHELL_CHOICES, UI_SHELL_CLASSIC

    value = str(shell or "").strip().lower()
    value = UI_SHELL_ALIASES.get(value, value)
    if value not in UI_SHELL_CHOICES:
        value = UI_SHELL_CLASSIC
    _write_payout_preferences_merged({"ui_shell": value})
    return value


def load_classic_accent() -> str:
    """Classic shell accent color key (blue / yellow / green / pink / red)."""
    from app_info import CLASSIC_ACCENT_CHOICES, CLASSIC_ACCENT_DEFAULT

    raw = _read_payout_preferences_raw().get("classic_accent", CLASSIC_ACCENT_DEFAULT)
    value = str(raw or "").strip().lower()
    return value if value in CLASSIC_ACCENT_CHOICES else CLASSIC_ACCENT_DEFAULT


def save_classic_accent(accent: str) -> str:
    """Persist Classic accent; returns the value actually stored (after validation)."""
    from app_info import CLASSIC_ACCENT_CHOICES, CLASSIC_ACCENT_DEFAULT

    value = str(accent or "").strip().lower()
    if value not in CLASSIC_ACCENT_CHOICES:
        value = CLASSIC_ACCENT_DEFAULT
    _write_payout_preferences_merged({"classic_accent": value})
    return value


def load_pachinko_description_mode() -> str:
    """How Pachinko sensor descriptions are entered."""
    mode = _read_payout_preferences_raw().get("pachinko_description_mode", "zones")
    return mode if mode in ("zones", "description", "none") else "zones"


def save_pachinko_description_mode(mode: str) -> None:
    if mode not in ("zones", "description", "none"):
        raise ValueError("Invalid Pachinko description mode")
    _write_payout_preferences_merged({"pachinko_description_mode": mode})


RECENT_DESCRIPTIONS_MAX = 3
# Flat sections: one list each. Game/Signals use nested per-game-type buckets.
# ``maintenance`` is the old shared T3/Promo list; reads fold it into T3.
DESCRIPTION_HISTORY_SECTIONS = ("game", "t3", "promo", "payouts")
DESCRIPTION_HISTORY_FLAT_SECTIONS = ("t3", "promo", "payouts")


def description_history_path() -> Path:
    """Separate from preferences.txt — recent description MRU only."""
    return factory_root_dir() / "description_history.txt"


def _normalize_description_section(section: str) -> str:
    key = str(section or "").strip().lower()
    if key in ("signal", "signals", "ticket"):
        return "game"
    if key in ("t3", "t3 request", "downtime", "maintenance"):
        return "t3"
    if key in ("promo", "promo dt", "promodt"):
        return "promo"
    if key in ("payout", "refund", "reason"):
        return "payouts"
    if key in DESCRIPTION_HISTORY_SECTIONS:
        return key
    return "game"


def _normalize_history_list(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        text = str(item or "").strip()
        if text and text not in out:
            out.append(text)
        if len(out) >= RECENT_DESCRIPTIONS_MAX:
            break
    return out


def _normalize_game_history(raw) -> dict[str, list[str]]:
    """Game section: {bucket: [desc, ...]}. Migrate a legacy flat list into pachinko."""
    import issue_types

    known = {
        "blackjack", "scalable_blackjack", "pachinko", "bacbo", "ball_game", "roulette",
        "lightning_roulette", "other",
    }
    if isinstance(raw, list):
        legacy = _normalize_history_list(raw)
        return {"pachinko": legacy} if legacy else {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, value in raw.items():
        bucket = str(key) if str(key) in known else issue_types.history_bucket(str(key))
        items = _normalize_history_list(value)
        if not items:
            continue
        out[bucket] = _normalize_history_list((out.get(bucket) or []) + items)
    return out


def _read_description_history_file() -> dict:
    """Load history file. ``game`` is a bucket map; other sections are flat lists."""
    empty = {"game": {}, "t3": [], "promo": [], "payouts": []}
    path = description_history_path()
    if not path.is_file():
        return empty
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError, TypeError) as e:
        logger.warning("Could not read description history from %s: %s", path, e)
        return empty
    if isinstance(data, list):
        empty["game"] = _normalize_game_history(data)
        return empty
    if not isinstance(data, dict):
        return empty
    t3 = _normalize_history_list(data.get("t3"))
    # Descriptions saved before T3 and Promo DT had separate lists.
    if not t3:
        t3 = _normalize_history_list(data.get("maintenance"))
    out = {
        "game": _normalize_game_history(data.get("game")),
        "t3": t3,
        "promo": _normalize_history_list(data.get("promo")),
        "payouts": _normalize_history_list(data.get("payouts")),
    }
    # Older single-list format under ``descriptions``
    if not out["game"] and isinstance(data.get("descriptions"), list):
        out["game"] = _normalize_game_history(data.get("descriptions"))
    # Older flat ``game`` list already handled inside _normalize_game_history
    return out


def _write_description_history_file(sections: dict) -> None:
    root = factory_root_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.error("Could not create factory directory %s: %s", root, e)
        return
    payload = {
        "game": _normalize_game_history(sections.get("game")),
        "t3": _normalize_history_list(sections.get("t3")),
        "promo": _normalize_history_list(sections.get("promo")),
        "payouts": _normalize_history_list(sections.get("payouts")),
    }
    path = description_history_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except OSError as e:
        logger.warning("Could not write description history to %s: %s", path, e)


def load_recent_descriptions(section: str = "game", game_type: str | None = None) -> list[str]:
    """Last descriptions for one section (MRU, max 3). Game/Signals also filter by game type."""
    import issue_types

    key = _normalize_description_section(section)
    data = _read_description_history_file()
    if key in DESCRIPTION_HISTORY_FLAT_SECTIONS:
        return list(data.get(key) or [])
    bucket = issue_types.history_bucket(game_type)
    game_map = data.get("game") or {}
    if not isinstance(game_map, dict):
        return _normalize_history_list(game_map)
    return list(game_map.get(bucket) or [])


def remember_recent_description(
    text: str,
    section: str = "game",
    game_type: str | None = None,
) -> None:
    """Push a used description to the front of that section / game-type list."""
    import issue_types

    cleaned = str(text or "").strip()
    if not cleaned:
        return
    key = _normalize_description_section(section)
    sections = _read_description_history_file()
    if key in DESCRIPTION_HISTORY_FLAT_SECTIONS:
        previous = sections.get(key) or []
        sections[key] = _normalize_history_list([cleaned] + [t for t in previous if t != cleaned])
    else:
        bucket = issue_types.history_bucket(game_type)
        game_map = sections.get("game") if isinstance(sections.get("game"), dict) else {}
        previous = list(game_map.get(bucket) or [])
        game_map[bucket] = _normalize_history_list([cleaned] + [t for t in previous if t != cleaned])
        sections["game"] = game_map
    _write_description_history_file(sections)


SIGNALS_OPEN_MODES = ("Jira", "GAT")


def normalize_signals_open_mode(mode) -> str:
    """Jira / GAT. Legacy 'Ticket' maps to Jira. Removed 'TTS' maps to GAT."""
    cleaned = str(mode or "Jira").strip()
    if cleaned == "Ticket":
        cleaned = "Jira"
    elif cleaned == "TTS":
        cleaned = "GAT"
    return cleaned if cleaned in SIGNALS_OPEN_MODES else "Jira"


def load_signals_preferences():
    """Load Signals display and ticket preferences."""
    data = _read_payout_preferences_raw()
    if "signals_open_mode" not in data:
        # Persist default so Settings / Signals share the same stored value.
        _write_payout_preferences_merged({"signals_open_mode": "Jira"})
        mode = "Jira"
    else:
        raw = str(data.get("signals_open_mode") or "Jira").strip()
        mode = normalize_signals_open_mode(raw)
        if mode != raw:
            _write_payout_preferences_merged({"signals_open_mode": mode})
    return {
        "signals_open_mode": mode,
        "signal_ticket_downtime": bool(data.get("signal_ticket_downtime", False)),
        "signal_downtime_from_screenshots": bool(data.get("signal_downtime_from_screenshots", False)),
        "signal_gat_crop_save_desktop": bool(data.get("signal_gat_crop_save_desktop", False)),
        "signal_trash_screenshots_after_create": bool(
            data.get("signal_trash_screenshots_after_create", True)
        ),
        "hide_custom_signals": bool(data.get("hide_custom_signals", data.get("hide_game_stalled", False))),
        "hide_duplicate_signals": bool(data.get("hide_duplicate_signals", False)),
    }


def save_signals_open_mode(mode: str):
    _write_payout_preferences_merged({"signals_open_mode": normalize_signals_open_mode(mode)})


def save_hide_custom_signals_preference(enabled: bool):
    _write_payout_preferences_merged({"hide_custom_signals": bool(enabled)})


def save_hide_duplicate_signals_preference(enabled: bool):
    _write_payout_preferences_merged({"hide_duplicate_signals": bool(enabled)})


def normalize_signal_name(name: str) -> str:
    """Use the same form for display names containing spaces or underscores."""
    return "_".join(str(name or "").strip().upper().split())


DEFAULT_HIDDEN_SIGNAL_NAMES = ("GAME_STALLED", "SCHEDULE_MISMATCH", "GP_INACTIVE", "GAME_STALLED_REMINDER")


def load_hidden_signal_names() -> list[str]:
    names = _read_payout_preferences_raw().get("hidden_signal_names", list(DEFAULT_HIDDEN_SIGNAL_NAMES))
    if not isinstance(names, list):
        names = list(DEFAULT_HIDDEN_SIGNAL_NAMES)
    return list(dict.fromkeys(normalize_signal_name(name) for name in names
                              if isinstance(name, str) and normalize_signal_name(name)))


def save_hidden_signal_names(names: list[str]) -> None:
    clean = list(dict.fromkeys(normalize_signal_name(name) for name in names
                               if isinstance(name, str) and normalize_signal_name(name)))
    _write_payout_preferences_merged({"hidden_signal_names": clean})


def save_signal_ticket_downtime_preference(enabled: bool):
    _write_payout_preferences_merged({"signal_ticket_downtime": bool(enabled)})


def save_signal_downtime_from_screenshots_preference(enabled: bool):
    _write_payout_preferences_merged({"signal_downtime_from_screenshots": bool(enabled)})


def save_signal_gat_crop_save_desktop_preference(enabled: bool):
    _write_payout_preferences_merged({"signal_gat_crop_save_desktop": bool(enabled)})


def save_signal_trash_screenshots_after_create_preference(enabled: bool):
    _write_payout_preferences_merged({"signal_trash_screenshots_after_create": bool(enabled)})


def load_studio_locations():
    """Studio picks from preferences.txt: list of {"name", "bodata_key"}."""
    data = _read_payout_preferences_raw()
    locs = data.get("studio_locations", [])
    if not isinstance(locs, list):
        return []
    out = []
    for item in locs:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        key = item.get("bodata_key")
        if name is not None and key is not None and str(name).strip() and str(key).strip():
            out.append({"name": str(name).strip(), "bodata_key": str(key).strip()})
    return out


def save_studio_locations(entries: list) -> None:
    """Persist selected studios (name + BODATA key pairs)."""
    clean = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        key = item.get("bodata_key")
        if name is not None and key is not None and str(name).strip() and str(key).strip():
            clean.append({"name": str(name).strip(), "bodata_key": str(key).strip()})
    _write_payout_preferences_merged({"studio_locations": clean})


def sendPayouts(
    code,
    table,
    timeStamp,
    gameID,
    relatedTo,
    link,
    open_individual_payout_tabs=False,
    only_casinos=None,
):
    """
    Create payout tickets from Documents/factory/{code}/*.txt.
    only_casinos: optional iterable of file stems to retry; None = all files.
    Notifies set_payout_complete_callback with attempted/created/failed when done.
    """
    def _abort(reason: str, failed=None):
        logger.error("sendPayouts aborted - %s", reason)
        _notify_payout_complete(
            {
                "folder_code": code,
                "table": table,
                "timeStamp": timeStamp,
                "gameID": gameID,
                "relatedTo": relatedTo,
                "link": link,
                "open_individual_payout_tabs": open_individual_payout_tabs,
                "attempted": len(failed or []),
                "created": 0,
                "failed": list(failed or []),
                "created_keys": [],
                "error": reason,
            }
        )

    timeNow = datetime.now(timezone.utc)
    currentTable, currentGF, studioCode = getTable(table)
    if currentTable == -1:
        _abort(f"table '{table}' not found", failed=list(only_casinos or []))
        return
    time_text = str(timeStamp).strip()
    first_time = time_text
    if " - " in time_text:
        first_time = time_text.split(" - ", 1)[0].strip()
    elif "," in time_text:
        first_time = time_text.split(",", 1)[0].strip()
    dateEvent = datetime.strptime(first_time, "%Y-%m-%d %H:%M:%S %Z").date()
    shift = get_shift(timeNow)
    dateNow = get_shift_date(timeNow)
    logger.info("Request to create payouts %s", code)
    factoryFolder = f"{os.path.expanduser('~/Documents')}/factory"
    folder = Path(f"{factoryFolder}/{code}/")
    if not folder.exists():
        _abort(f"folder not found: {folder}", failed=list(only_casinos or []))
        return
    files = list(folder.glob("*.txt"))
    if only_casinos is not None:
        allow = {str(c) for c in only_casinos}
        files = [f for f in files if f.stem in allow]
    if not files:
        _abort(f"no .txt files found in folder: {folder}", failed=list(only_casinos or []))
        return
    created_keys: List[str] = []
    keys_lock = threading.Lock()
    outcome: dict = {}
    outcome_lock = threading.Lock()
    threads: List[tuple] = []
    expected: List[str] = []
    pre_failed: List[str] = []

    for file in files:
        casino_label = file.stem
        expected.append(casino_label)
        transformed = casino_label.replace(" (", "-").replace(")", "")
        with open(file, encoding="utf-8") as f:
            content = f.read()
        casinoCode = getCasinoCode(transformed)
        if casinoCode == -1:
            logger.error("Skipping %s - no casino code found for '%s'", file, transformed)
            pre_failed.append(casino_label)
            continue
        logger.debug("Scanned %s", file)
        thread = threading.Thread(
            target=payoutRequest,
            args=(
                casinoCode,
                currentTable,
                timeStamp,
                dateEvent,
                dateNow,
                gameID,
                content,
                relatedTo,
                link,
                shift,
                created_keys,
                keys_lock,
                casino_label,
                outcome,
                outcome_lock,
            ),
        )
        threads.append((thread, casino_label))
        logger.debug("Spawning thread for payout on file %s", file)
        time.sleep(0.5)
        thread.start()

    def _payout_browser_finalize():
        for th, label in threads:
            th.join(timeout=600)
            if th.is_alive():
                logger.error("Payout thread still running after timeout for casino %s", label)
                with outcome_lock:
                    outcome.setdefault(label, -1)

        failed = list(pre_failed)
        for label in expected:
            if label in pre_failed:
                continue
            with outcome_lock:
                rc = outcome.get(label, -1)
            if rc != 0:
                failed.append(label)

        with keys_lock:
            keys_snapshot = list(created_keys)

        filter_url = build_payout_filter_url(relatedTo, link)
        if filter_url:
            logger.info("Opening payout filter: %s", filter_url)
            webbrowser.open(filter_url)
        else:
            logger.warning("No payout filter URL (check Related ticket field)")
        if open_individual_payout_tabs:
            for issue_key in keys_snapshot:
                webbrowser.open(f"{JIRA_BROWSE_URL}{issue_key}")

        result = {
            "folder_code": code,
            "table": table,
            "timeStamp": timeStamp,
            "gameID": gameID,
            "relatedTo": relatedTo,
            "link": link,
            "open_individual_payout_tabs": open_individual_payout_tabs,
            "attempted": len(expected),
            "created": len(keys_snapshot),
            "failed": failed,
            "created_keys": keys_snapshot,
            "error": None,
        }
        logger.info(
            "Payout batch done — attempted=%s created=%s failed=%s",
            result["attempted"],
            result["created"],
            failed,
        )
        _notify_payout_complete(result)

    threading.Thread(target=_payout_browser_finalize, daemon=True).start()


def getTable(x):
    logger.debug("Requested to get table %s", x)
    if(len(x) < 2):
        logger.warning("Table has less than 2 digits, ignoring")
        return -1, None, None # prevent malformed table numbers
    table_key = str(x).strip()
    entry = _lookup_table(table_key)
    if entry is None:
        logger.warning("Table %s not found in tables.csv index", table_key)
        return -1, None, None
    table_bodata_key, gf_key, _table_name, studio_code, *_rest = entry
    logger.debug("Found table '%s' => key=%s floor=%s studio=%s", table_key, table_bodata_key, gf_key, studio_code)
    return table_bodata_key, gf_key, studio_code

def getCasinoCode(name):
    logger.debug("looking for casino code: %s", name)
    path = _casinos_csv_path()
    name_raw = str(name).strip()
    lookup_names = [name_raw]
    if "-" in name_raw:
        base_name = name_raw.rsplit("-", 1)[0].strip()
        if base_name and base_name not in lookup_names:
            lookup_names.append(base_name)
    try:
        with open(path, newline="", encoding="utf-8") as f:
            sample = f.read(1024)
            f.seek(0)
            delimiter = ";" if sample.count(";") > sample.count(",") else ","
            reader = csv.reader(f, delimiter=delimiter)
            for row in reader:
                if len(row) < 2:
                    continue
                if row[1] in lookup_names:
                    logger.debug("%s is %s", row[1], row[0])
                    return row[0]
            logger.warning("BODATA not found for casino: %s", name_raw)
            return -1
    except FileNotFoundError as e:
        logger.critical("casinos.csv not found at %s: %s", path, e)
        return -1
    
def getStudioName(target_key):
    logger.debug("Looking for studio name, BODATA = %s", target_key)
    path = payout_preferences_path()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    for studio in data.get("studio_locations", []):
        if studio.get("bodata_key") == target_key:
            studioName = studio.get("name")
            logger.debug("Found, %s is %s", target_key, studioName)
            return studioName
    logger.warning("Studio name not found for %s", target_key)
    return None
