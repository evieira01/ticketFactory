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
from typing import List, Optional

from windows_tz import WINDOWS_TZ_TO_IANA

# ---------- Logging setup ----------
logger = logging.getLogger(__name__)
logger.debug("BACKEND module loaded")

# ---------- GLOBALS ----------
MAX_WORKERS = 10
WORKER_SEMAPHORE = threading.Semaphore(MAX_WORKERS)
_ticket_timeout_callback = None


def set_ticket_timeout_callback(callback):
    """UI hook: called with a list of user table numbers when ticket creation times out."""
    global _ticket_timeout_callback
    _ticket_timeout_callback = callback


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
        return False
    keyring.set_password("ticketFactory", "PAT", newPAT)
    logger.info("New PAT saved")
    return True


JIRA_MYSELF_URL = "https://jira.evolution.com/rest/api/2/myself"


def verifyPatStatus():
    """
    Probe the stored PAT against Jira REST (GET /myself).

    Returns:
        'empty' — nothing stored in keyring
        'ok' — HTTP 200 and JSON body (token accepted)
        'invalid' — missing/invalid token, non-200, or network error
    """
    logger.info("Verifying Personal Access Token")
    pat = getPAT()
    if pat is None or not str(pat).strip():
        logger.info("PAT: Missing (not stored or empty)")
        return "empty"
    try:
        r = requests.get(
            JIRA_MYSELF_URL,
            headers={
                "Authorization": f"Bearer {str(pat).strip()}",
                "Accept": "application/json",
            },
            timeout=12,
        )
        if r.status_code != 200:
            logger.info("PAT: Invalid (Jira HTTP %s)", r.status_code)
            return "invalid"
        try:
            r.json()
        except ValueError:
            logger.info("PAT: Invalid (response was not valid JSON)")
            return "invalid"
        logger.info("PAT: Valid")
        return "ok"
    except requests.RequestException as e:
        logger.info("PAT: Invalid (network: %s)", e)
        return "invalid"


# -----------PAT------------


_TABLE_CACHE = {"mtime": None, "index": {}}


def _factory_root() -> Path:
    root = os.environ.get("TICKET_FACTORY_DIR", f"{os.path.expanduser('~/Documents')}/factory")
    return Path(root)


def _tables_csv_path() -> Path:
    return _factory_root() / "tables.csv"


def _casinos_csv_path() -> Path:
    return _factory_root() / "casinos.csv"


def _load_table_index_from_csv(path: Path) -> dict:
    """
    Build lookup: table_number(str) -> (table_key, floor_key, table_name, studio_code, insight_id).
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
            if not table_number or not table_key or not floor_key:
                continue
            out[table_number] = (table_key, floor_key, table_name, studio_code, insight_id)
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


def getTableName(table_number: str):
    entry = _get_table_index().get(str(table_number))
    if not entry:
        return -1
    _table_key, _floor_key, table_name, studio_code, *_rest = entry
    return table_name if table_name else -1


def getTableInsightId(table_number: str) -> str | None:
    """Kibana table_id from tables.csv column ID, keyed by table number."""
    entry = _get_table_index().get(str(table_number).strip())
    if not entry or len(entry) < 5:
        return None
    insight_id = entry[4]
    return insight_id if insight_id else None


logger.info("PAT present at startup: %s", patDefined())  # FIX #9: log PAT status on startup
# -----------TABLE DATA------------


# -----------HELPERS------------
def _get_headers():
    logger.debug("Headers requested")
    return {
        "Authorization": f"Bearer {getPAT()}",
        "Content-Type": "application/json"
    }

def _handle_response(response, caller="request", open_browser=True):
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
        if open_browser:
            logger.info("[%s] Opening %s", caller, browse_url)
            webbrowser.open(browse_url)
        return key
    logger.error("[%s] No key found in response", caller)
    return None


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

# OS zones that don't identify a studio location (clock may still show UTC on purpose).
_NEUTRAL_IANA = frozenset({"UTC", "Etc/UTC", "GMT", "Etc/GMT", "Etc/Universal", "Factory"})

# Studio name (substring) → IANA when Windows time zone is UTC or unset.
_STUDIO_TZ_PATTERNS: list[tuple[str, str]] = [
    (r"burnaby|vancouver", "America/Vancouver"),
    (r"madrid", "Europe/Madrid"),
    (r"malta", "Europe/Malta"),
    (r"riga", "Europe/Riga"),
    (r"tbilisi|georgia", "Asia/Tbilisi"),
    (r"bucharest|romania", "Europe/Bucharest"),
    (r"yerevan|armenia", "Asia/Yerevan"),
    (r"manila|philippines", "Asia/Manila"),
    (r"bogota|colombia", "America/Bogota"),
    (r"new jersey", "America/New_York"),
    (r"london", "Europe/London"),
    (r"belgium|brussels", "Europe/Brussels"),
    (r"netherlands|amsterdam", "Europe/Amsterdam"),
    (r"czech|prague", "Europe/Prague"),
    (r"poland|warsaw", "Europe/Warsaw"),
    (r"lithuania|vilnius", "Europe/Vilnius"),
    (r"uganda|kampala", "Africa/Kampala"),
    (r"kenya|nairobi", "Africa/Nairobi"),
    (r"armenia", "Asia/Yerevan"),
]

# Windows geographic region (ISO 3166) → IANA when OS time zone is UTC.
_COUNTRY_IANA = {
    "ES": "Europe/Madrid",
    "UG": "Africa/Kampala",
    "CA": "America/Vancouver",
    "GB": "Europe/London",
    "MT": "Europe/Malta",
    "LV": "Europe/Riga",
    "GE": "Asia/Tbilisi",
    "RO": "Europe/Bucharest",
    "US": "America/New_York",
    "PH": "Asia/Manila",
    "CO": "America/Bogota",
    "BE": "Europe/Brussels",
    "NL": "Europe/Amsterdam",
    "CZ": "Europe/Prague",
    "PL": "Europe/Warsaw",
    "LT": "Europe/Vilnius",
    "KE": "Africa/Nairobi",
}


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


COMMON_SHIFT_TIMEZONES = [
    "Europe/Madrid",
    "Europe/Malta",
    "Europe/Riga",
    "Europe/London",
    "Europe/Berlin",
    "Europe/Brussels",
    "Europe/Bucharest",
    "Europe/Warsaw",
    "Europe/Vilnius",
    "Asia/Tbilisi",
    "Asia/Yerevan",
    "Asia/Manila",
    "America/Vancouver",
    "America/New_York",
    "America/Bogota",
    "Africa/Kampala",
    "Africa/Nairobi",
]


def load_shift_timezone() -> Optional[str]:
    """User override from preferences.txt (IANA name), or None for auto-detect."""
    data = _read_payout_preferences_raw()
    tz = data.get("shift_timezone")
    if tz and str(tz).strip():
        return str(tz).strip()
    return None


def validate_shift_timezone(iana: str) -> bool:
    try:
        ZoneInfo(str(iana).strip())
        return True
    except Exception:
        return False


def save_shift_timezone(iana: Optional[str]) -> bool:
    """Persist shift timezone; empty clears override and uses auto-detect."""
    value = (iana or "").strip()
    if value:
        if not validate_shift_timezone(value):
            return False
        _write_payout_preferences_merged({"shift_timezone": value})
    else:
        _write_payout_preferences_merged({"shift_timezone": None})
    reset_local_timezone_cache()
    return True


def _iana_from_studio_locations() -> tuple[Optional[str], str]:
    try:
        path = factory_root_dir() / "preferences.txt"
        if not path.exists():
            return None, ""
        data = json.loads(path.read_text(encoding="utf-8"))
        locs = data.get("studio_locations", [])
        if not isinstance(locs, list):
            return None, ""
        for item in locs:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            lower = name.lower()
            for pattern, iana in _STUDIO_TZ_PATTERNS:
                if re.search(pattern, lower):
                    return iana, f"studio ({name})"
    except Exception as e:
        logger.debug("Could not read studio locations for timezone: %s", e)
    return None, ""


def _windows_geo_country() -> Optional[str]:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International\Geo") as key:
            code = str(winreg.QueryValueEx(key, "Name")[0]).strip().upper()
            if len(code) == 2:
                return code
    except Exception:
        pass
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(16)
        if ctypes.windll.kernel32.GetUserDefaultGeoName(buf, len(buf)):
            code = buf.value.strip().upper()
            if len(code) == 2:
                return code
    except Exception:
        pass
    return None


def _iana_from_windows_geo() -> tuple[Optional[str], str]:
    code = _windows_geo_country()
    if not code:
        return None, ""
    iana = _COUNTRY_IANA.get(code)
    if iana:
        return iana, f"Windows region ({code})"
    return None, ""


def _windows_current_offset_tz() -> Optional[timezone]:
    """Last-resort: fixed offset from Windows Bias (correct for *now*, includes DST)."""
    info = _windows_dynamic_tz_info()
    if info is None:
        return None
    # Bias: minutes to add to local time to get UTC → local = UTC - Bias
    return timezone(timedelta(minutes=-int(info.Bias)))


def get_local_timezone():
    """Resolve studio local time: preferences → OS (if not UTC) → studio → region → fallback."""
    global _local_tz, _local_tz_label
    if _local_tz is not None:
        return _local_tz

    tz_env = os.environ.get("TZ")
    if tz_env and _apply_local_tz(tz_env, f"TZ env ({tz_env})"):
        return _local_tz

    pref_tz = _shift_timezone_from_preferences()
    if pref_tz and _apply_local_tz(pref_tz, f"preferences ({pref_tz})"):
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

    studio_iana, studio_source = _iana_from_studio_locations()
    if studio_iana and _apply_local_tz(studio_iana, studio_source):
        return _local_tz

    geo_iana, geo_source = _iana_from_windows_geo()
    if geo_iana and _apply_local_tz(geo_iana, geo_source):
        return _local_tz

    if win_iana and _is_neutral_iana(win_iana):
        logger.info(
            "Windows time zone is %s (clock shows UTC); no studio/region match — using UTC",
            win_iana,
        )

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
    _local_tz_label = "UTC (no studio/region match)"
    logger.warning(
        "Using UTC for shifts. Select a studio location, set shift_timezone in preferences.txt, "
        "or set Windows time zone to your studio city."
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
    return _SHIFT_NAMES[get_shift(dt_utc)]


def get_shift_display(dt_utc: Optional[datetime] = None) -> dict:
    if dt_utc is None:
        dt_utc = datetime.now(timezone.utc)
    dt_utc = _as_utc(dt_utc)
    tz = get_local_timezone()
    tz_key = getattr(tz, "key", None) or str(tz)
    local_now = _to_local(dt_utc)
    label = get_local_timezone_label()
    return {
        "name": get_shift_name(dt_utc),
        "date": get_shift_date(dt_utc).isoformat(),
        "timezone": tz_key,
        "source": label,
        "local_time": local_now.strftime("%H:%M"),
        "local_tz_abbr": local_now.strftime("%Z"),
        "using_utc_fallback": label == "UTC (no studio/region match)",
    }


def get_shift(dt_utc):
    hour = _to_local(dt_utc).hour
    if 15 <= hour < 23:
        logger.debug("Requested shift type, returning AFTERNOON - 92077")
        return "92077"
    elif hour >= 23 or hour < 7:
        logger.debug("Requested shift type, returning NIGHT - 92078")
        return "92078"
    logger.debug("Requested shift type, returning MORNING - 92076")
    return "92076"


# -----------HELPERS------------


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
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            result = _handle_response(response, "mute_request")
            if result is None:
                logger.error("mute_request handler reported failure for table %s", table)
        except requests.RequestException as e:
            logger.error("Network error in mute_request for table %s: %s", table, e)
            return -1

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
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            result = _handle_response(response, "mute_request")
            if result is None:
                logger.error("mute_request handler reported failure for table %s", table)
        except requests.RequestException as e:
            logger.error("Network error in mute_request for table %s: %s", table, e)
            return -1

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
):
    logger.info("New PAYOUT_REQUEST for table %s", table)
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
        MAX_RETRIES = 5
        BASE_DELAY = 1  # seconds
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            except requests.RequestException as e:
                logger.error("Network error in payout_request for table %s: %s", table, e)
                return -1
            except Exception as e:
                logger.error("Unexpected error in payoutRequest for table %s: %s", table, e)
                return -1
            if response.status_code == 429:
                wait = BASE_DELAY * (2 ** (attempt - 1))  # 2, 4, 8, 16 seconds
                logger.warning("[payout_request] Rate limited (attempt %d/%d), retrying in %ds", attempt, MAX_RETRIES, wait)
                time.sleep(wait)
                continue
            key = _handle_response(response, "payout_request", open_browser=False)
            if key:
                with keys_lock:
                    created_keys.append(key)
            else:
                logger.error("payout_request handler reported failure for table %s", table)
            break
        else:
            logger.error("payout_request exhausted all %d retries for table %s, giving up", MAX_RETRIES, table)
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
        except requests.RequestException as e:
            logger.error("Network error in close_request for table %s: %s", table, e)
            return -1

def dt_request(table, floor, startTime, endTime, gameID, shift, dt_type, tableName, description, studioCode, studioName):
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
        if gameID.strip():
            payload["fields"]["customfield_64243"] = {"id": "91586"}

        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            result = _handle_response(response, "dt_request")
            if result is None:
                logger.error("dt_request handler reported failure for table %s", table)
        except requests.RequestException as e:
            logger.error("Network error in dt_request for table %s: %s", table, e)
            return -1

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
    notify_timeout=True,
):
    logger.info("New CLEANING_REQUEST for table %s", table)
    tableNameFormated = tableName.split("-", 1)[0]
    display_table = table_number if table_number is not None else table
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
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=30)
            result = _handle_response(response, "cleaning_request")
            if result is None:
                logger.error("cleaning_request handler reported failure for table %s", table)
                return -1
            return 0
        except requests.Timeout as e:
            logger.error(
                "cleaning_request timed out for table %s (BODATA %s); ticket was not created: %s",
                display_table,
                table,
                e,
            )
            if notify_timeout:
                _notify_ticket_timeout([str(display_table)])
            return -1
        except requests.RequestException as e:
            logger.error("Network error in cleaning_request for table %s: %s", table, e)
            return -1


def cleaning(tables, startTime, endTime):
    """Create daily cleaning tickets; returns user table numbers that failed or timed out."""
    if not tables:
        return []

    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dtA_utc)
    failed: list[str] = []
    threads: list[tuple[threading.Thread, str]] = []
    results: dict[str, int] = {}
    results_lock = threading.Lock()

    for x in tables:
        logger.info("Request to daily cleaning for table %s", x)
        currentTable, currentGF, studioCode = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
            continue
        studioName = getStudioName(studioCode)
        tableName = getTableName(x)

        def run(ct, gf, fa, fb, sc, sn, tn, tnum):
            rc = cleaning_request(
                ct,
                gf,
                fa,
                fb,
                "",
                shift,
                tn,
                sc,
                sn,
                table_number=tnum,
                notify_timeout=False,
            )
            with results_lock:
                results[tnum] = rc

        thread = threading.Thread(
            target=run,
            args=(currentTable, currentGF, formattedA, formattedB, studioCode, studioName, tableName, x),
            daemon=True,
        )
        threads.append((thread, x))
        thread.start()

    join_timeout_s = 35
    for thread, table_num in threads:
        thread.join(timeout=join_timeout_s)
        if thread.is_alive():
            logger.error(
                "cleaning_request did not finish within %ss for table %s (process aborted)",
                join_timeout_s,
                table_num,
            )
            failed.append(table_num)
        elif results.get(table_num, -1) == -1:
            failed.append(table_num)

    if failed:
        _notify_ticket_timeout(failed)
    return failed


def mute(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        logger.info("Request to mute table %s at %s", x, formatted)
        currentTable, currentGF, studioCode = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
        else:
            thread = threading.Thread(
                target=mute_request,
                args=(currentTable, currentGF, formatted, shift, studioCode)
            )
            logger.debug("Spawning thread for mute on table %s", x)  # FIX #6: log thread spawn
            thread.start()

def autoRoulette(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        logger.info("Request to autoRoulette table %s at %s", x, formatted)
        currentTable, currentGF, studioCode = getTable(x)
        studioName = getStudioName(studioCode)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
        else:
            thread = threading.Thread(
                target=auto_request,
                args=(currentTable, currentGF, formatted, shift, studioCode, studioName)
            )
            logger.debug("Spawning thread for auto roulette on table %s", x)
            thread.start()

def close(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        logger.info("Request to close table %s at %s", x, formatted)
        currentTable, currentGF, studioCode = getTable(x)
        studioName = getStudioName(studioCode)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
        else:
            tableName = getTableName(x)
            thread = threading.Thread(
                target=close_request,
                args=(currentTable, currentGF, formatted, shift, tableName, studioCode, studioName)
            )
            logger.debug("Spawning thread for close on table %s", x)  # FIX #6: log thread spawn
            thread.start()

def dt(table, startTime, endTime, gameID, dt_type, description=""):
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
        logger.warning("Table %s not found, ignoring", table)  # FIX #2: was referencing undefined `x`, now uses `table`
    else:
        tableName = getTableName(table)
        shift = get_shift(dtA_utc)
        if dt_type != 4:
            thread = threading.Thread(
                target=dt_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, dt_type, tableName, description, studioCode, studioName),
            )
        else:
            thread = threading.Thread(
                target=cleaning_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, tableName, studioCode, studioName),
                kwargs={"table_number": table, "notify_timeout": True},
            )
        logger.debug("Spawning thread for dt (type %s) on table %s", dt_type, table)  # FIX #6: log thread spawn
        thread.start()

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
    reset_local_timezone_cache()


def sendPayouts(code, table, timeStamp, gameID, relatedTo, link, open_individual_payout_tabs=False):
    timeNow = datetime.now(timezone.utc)
    currentTable, currentGF, studioCode = getTable(table)
    if currentTable == -1:
        logger.error("sendPayouts aborted - table '%s' not found", table)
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
    factoryFolder = f"{os.path.expanduser("~/Documents")}/factory"
    folder = Path(f'{factoryFolder}/{code}/')
    if not folder.exists():
        logger.error("sendPayouts aborted - folder not found: %s", folder)
        return
    files = list(folder.glob("*.txt"))
    if not files:
        logger.warning("sendPayouts - no .txt files found in folder: %s", folder)
        return
    created_keys: List[str] = []
    keys_lock = threading.Lock()
    threads: List[threading.Thread] = []

    for file in files:
        filename = file.stem
        transformed = filename.replace(" (", "-").replace(")", "")
        with open(file, encoding="utf-8") as f:
            content = f.read()
        casinoCode = getCasinoCode(transformed)
        if casinoCode == -1:
            logger.error("Skipping %s - no casino code found for '%s'", file, transformed)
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
            ),
        )
        threads.append(thread)
        logger.debug("Spawning thread for payout on file %s", file)
        time.sleep(0.5)
        thread.start()

    def _payout_browser_finalize():
        for th in threads:
            th.join(timeout=600)
        filter_url = build_payout_filter_url(relatedTo, link)
        if filter_url:
            logger.info("Opening payout filter: %s", filter_url)
            webbrowser.open(filter_url)
        else:
            logger.warning("No payout filter URL (check Related ticket field)")
        if open_individual_payout_tabs:
            with keys_lock:
                keys_snapshot = list(created_keys)
            for issue_key in keys_snapshot:
                webbrowser.open(f"{JIRA_BROWSE_URL}{issue_key}")

    threading.Thread(target=_payout_browser_finalize, daemon=True).start()


def getTable(x):
    logger.debug("Requested to get table %s", x)
    if(len(x) < 2):
        logger.warning("Table has less than 2 digits, ignoring")
        return -1, None #prevent that numbers <2 digts crashes the app
    table_key = str(x).strip()
    entry = _get_table_index().get(table_key)
    if entry is None:
        logger.warning("Table %s not found in tables.csv index", table_key)
        return -1, None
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