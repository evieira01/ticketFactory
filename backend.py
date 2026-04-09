import requests
import keyring
import json
import re
from datetime import datetime, timezone
import pytz
import sys
import os
import webbrowser
import threading
from pathlib import Path
from urllib.parse import quote
import csv
import logging
import time

# ---------- Logging setup ----------
os.makedirs("/factory", exist_ok=True)
logger = logging.getLogger(__name__)
logging.basicConfig(
    filename="/factory/backend.log",
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] [%(name)s] [%(threadName)s] %(message)s",
    encoding="utf-8"
)
console = logging.StreamHandler(sys.stdout)
console.setLevel(logging.DEBUG)
console.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] [%(name)s] [%(threadName)s] %(message)s"
))
logging.getLogger().addHandler(console)
logger.debug("BACKEND module loaded")

# ---------- GLOBALS ----------
MAX_WORKERS = 10
WORKER_SEMAPHORE = threading.Semaphore(MAX_WORKERS)

JIRA_URL = "https://jira.evolution.com/rest/api/2/issue"
JIRA_BROWSE_URL = "https://jira.evolution.com/browse/"
JIRA_ISSUES_JQL_BASE = "https://jira.evolution.com/issues/?jql="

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


# -----------TABLE DATA (loaded once at startup)------------
def resource_path(filename):
    logger.info("Loading %s", filename)  # FIX #1: added missing comma
    if hasattr(sys, "_MEIPASS"):  # Running from PyInstaller bundle
        loaded = os.path.join(sys._MEIPASS, filename)
        logger.debug("loaded %s", loaded)
        return loaded
    return os.path.join(os.path.abspath("."), filename)

_TABLE_CONFIGS = {
    "2": ("juegosdeespectaculo.json", "BODATA-1508588"),
    "3": ("catalunya.json",           "BODATA-1508514"),
    "5": ("andalucia.json",           "BODATA-1508547"),
    "6": ("galicia.json",             "BODATA-1508536"),
    "7": ("asturias.json",            "BODATA-1551583"),
}

def _load_table_maps():
    logger.debug("Request to load _TABLE_CONFIGS")
    maps = {}
    for key, (filename, gf_key) in _TABLE_CONFIGS.items():
        try:
            with open(resource_path(filename), "r", encoding="utf-8") as f:
                maps[key] = (json.load(f), gf_key)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            logger.critical("Failed to load table config '%s': %s", filename, e)
            raise  # re-raise so the app doesn't silently start with incomplete data
    return maps

def _load_names_map():
    logger.debug("Request to load tables.json")
    with open(resource_path("tables.json"), "r", encoding="utf-8") as f:
        return json.load(f)

# Loaded once, reused everywhere
TABLE_MAPS = _load_table_maps()
TABLE_NAMES = _load_names_map()
logger.info("PAT present at startup: %s", patDefined())  # FIX #9: log PAT status on startup
# -----------TABLE DATA------------


# -----------HELPERS------------
def _get_headers():
    logger.debug("Headers requested")
    return {
        "Authorization": f"Bearer {getPAT()}",
        "Content-Type": "application/json"
    }

def _handle_response(response, caller="request", open_browse_url=True):
    """
    open_browse_url: for payout batches, False avoids N tabs; sendPayouts can still open one filter
    after all threads finish. When True, each successful create opens its Jira browse URL.
    """
    logger.info("[%s] Response code: %s", caller, response.status_code)
    if not response.ok:
        logger.error("[%s] Request failed with %s: %s", caller, response.status_code, response.text)
    try:
        data = response.json()
    except ValueError:
        logger.error("[%s] Non-JSON response from Jira: possibly login page or HTML error.", caller)
        return -1
    key = data.get("key")
    if key:
        browse_url = f"{JIRA_BROWSE_URL}{key}"
        logger.info("[%s] Created issue %s", caller, key)
        if open_browse_url:
            logger.info("[%s] Opening %s", caller, browse_url)
            webbrowser.open(browse_url)
        return 0  # success
    else:
        logger.error("[%s] No key found in response", caller)
        return -1


def normalize_payout_related_reference_url(related_to: str, link: str):
    """
    Build the same URL string Jira stores on payout issues so JQL filters match.

    Jira: bare keys (e.g. TINC-193985) -> full browse URL.
    TTS: numeric id or helpdesk path -> https://helpdesk.evolution.com/ticket/view/{id}
    """
    link = (link or "").strip()
    if not link:
        return None
    rt = (related_to or "jira").lower().strip()
    if rt == "tts":
        if link.startswith("http"):
            return link
        m = re.search(r"/view/(\d+)", link)
        if m:
            return f"https://helpdesk.evolution.com/ticket/view/{m.group(1)}"
        m = re.fullmatch(r"\d+", link.strip())
        if m:
            return f"https://helpdesk.evolution.com/ticket/view/{m.group(0)}"
        m = re.search(r"(\d+)", link)
        if m:
            return f"https://helpdesk.evolution.com/ticket/view/{m.group(1)}"
        return None
    if link.startswith("http"):
        return link
    if re.match(r"^[A-Za-z][A-Za-z0-9_]*-\d+$", link):
        return f"{JIRA_BROWSE_URL}{link}"
    return link


def _parse_payout_timestamp_to_date(time_stamp: str):
    """
    Date part for Jira customfield_18156. Accepts '... UTC' explicitly so parsing does not rely on
    platform-specific %Z handling for the literal 'UTC'.
    """
    ts = (time_stamp or "").strip()
    if not ts:
        raise ValueError("empty game timestamp")
    if ts.upper().endswith(" UTC"):
        core = ts[:-4].rstrip()
        return datetime.strptime(core, "%Y-%m-%d %H:%M:%S").date()
    return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S %Z").date()


def build_payout_batch_filter_url(related_to: str, link: str):
    """
    One issues navigator URL listing all Payout issues tied to the same related reference
    (matches the JQL style used in Evolution Jira).
    """
    ref_url = normalize_payout_related_reference_url(related_to, link)
    if not ref_url:
        return None
    rt = (related_to or "jira").lower().strip()
    if rt == "tts":
        jql = (
            'project = SDSYNC AND issuetype = Payout AND '
            f'"Reference to ticket related (TTS)" = "{ref_url}"'
        )
    else:
        jql = (
            'project = SDSYNC AND issuetype = Payout AND '
            f'"Reference to ticket related (Jira)" ~ "{ref_url}"'
        )
    return JIRA_ISSUES_JQL_BASE + quote(jql, safe="")

def get_shift(dt_utc):
    spanish_tz = pytz.timezone("Europe/Madrid")
    hour = dt_utc.astimezone(spanish_tz).hour
    if 15 <= hour < 23:
        logger.debug("Requested shift type, returning AFTERNOON - 92077")
        return "92077"
    elif hour >= 23 or hour < 7:
        logger.debug("Requested shift type, returning NIGHT - 92078")
        return "92078"
    logger.debug("Requested shift type, returning MORNING - 92076")
    return "92076"
# -----------HELPERS------------


def mute_request(table, floor, formatted_datetime, shift):
    logger.info("New MUTE_REQUEST for table %s", table)
    with WORKER_SEMAPHORE:
        date_only = formatted_datetime[:10]
        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "36"},
                "summary": "Table incident",
                "priority": {"id": "3"},
                "customfield_64796": {"id": "92710"},  # incident -> sound off
                "customfield_64799": {"id": "92723"},  # sound off details -> request by TM
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": "BODATA-1413300"}],
                "customfield_64652": [{"key": floor}],
                "customfield_64653": [{"key": table}],
                "customfield_64242": {"id": "91582"},
                "customfield_64244": {"id": "91589"},
                "customfield_18156": date_only,
                "customfield_64643": formatted_datetime,
                "customfield_17258": {"id": "17707"},
                "customfield_22051": {"id": shift},
                "customfield_16861": date_only
            }
        }
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
            result = _handle_response(response, "mute_request")  # FIX #8: capture return value
            if result == -1:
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
    title=None,
    open_browse_after_create: bool = False,
):
    """
    title: optional Jira issue summary. Defaults to \"Payout\"; for multiple-games payouts use the
    adjusted summary from the Ticket Factory UI (e.g. time range).
    """
    logger.info("New PAYOUT_REQUEST for table %s", table)
    issue_summary = title if title else "Payout"
    with WORKER_SEMAPHORE:
        payload = {
            "fields": {
                "project": {"id": "45330"},
                "issuetype": {"id": "34403"},
                "summary": issue_summary,

                "customfield_54540": [{"key": "BODATA-1345079"}], #boEnv
                "customfield_64606": [{"key": licensee}], #Licensee
                "customfield_64241": [{"key": table}], #Affected table
                "customfield_64607": {"id": "92891"}, #Game ID type -> gameID

                "customfield_64640": timeStamp, #Game Time Stamp
                "customfield_18156": dateEvent.isoformat(), #Date of event
                "customfield_54048": [gameID], #Game Id
                "description": description, #description
                "customfield_64609": {"id": "92896"}, #Calculation type -> Refund tool
                "customfield_22051": {"id": shift}, #Shift type
                "customfield_16861": dateNow.isoformat(), #Shift date
                "customfield_64863": f'backoffice#/ext/bo-frontend/angular/#/gat/view/{gameID}',
            }
        }
        if relatedTo == "tts":
            payload["fields"]["customfield_69477"] = {"id": "99235"}
            payload["fields"]["customfield_64610"] = link
        else:
            payload["fields"]["customfield_69477"] = {"id": "99236"}
            payload["fields"]["customfield_69240"] = link
        MAX_RETRIES = 5
        BASE_DELAY = 1  # seconds
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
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
            result = _handle_response(
                response, "payout_request", open_browse_url=open_browse_after_create
            )
            if result == -1:
                logger.error("payout_request handler reported failure for table %s", table)
            break
        else:
            logger.error("payout_request exhausted all %d retries for table %s, giving up", MAX_RETRIES, table)
            return -1

def close_request(table, floor, formatted_datetime, shift, tableName):
    logger.info("New CLOSE_REQUEST for table %s", table)
    with WORKER_SEMAPHORE:
        date_only = formatted_datetime[:10]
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
                "customfield_64651": [{"key": "BODATA-1413300"}],
                "customfield_64652": [{"key": floor}],
                "customfield_64653": [{"key": table}],
                "customfield_51948": "Madrid Studio",
                "customfield_65442": tableName,
                "customfield_64242": {"id": "91582"},
                "customfield_64244": {"id": "91589"},
                "customfield_18156": date_only,
                "customfield_17258": {"id": "17706"},
                "customfield_12763": [{"id": "30602"}],
                "customfield_64644": formatted_datetime,
                "customfield_22051": {"id": shift},
                "customfield_16861": date_only
            }
        }
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
            result = _handle_response(response, "close_request")  # FIX #8: capture return value
            if result == -1:
                logger.error("close_request handler reported failure for table %s", table)
        except requests.RequestException as e:
            logger.error("Network error in close_request for table %s: %s", table, e)
            return -1

def dt_request(table, floor, startTime, endTime, gameID, shift, dt_type, tableName, description):
    logger.info("New DT_REQUEST for table %s", table)
    with WORKER_SEMAPHORE:
        date_only = startTime[:10]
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
                "customfield_51948": "Madrid Studio",
                "customfield_65442": tableName,
                "customfield_54048": [gameID],
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": "BODATA-1413300"}],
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
                "customfield_16861": date_only,
                "description": description
            }
        }
        if gameID.strip():
            payload["fields"]["customfield_64243"] = {"id": "91586"}

        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
            result = _handle_response(response, "dt_request")  # FIX #8: capture return value
            if result == -1:
                logger.error("dt_request handler reported failure for table %s", table)
        except requests.RequestException as e:
            logger.error("Network error in dt_request for table %s: %s", table, e)
            return -1

def cleaning_request(table, floor, startTime, endTime, gameID, shift, tableName):
    logger.info("New CLEANING_REQUEST for table %s", table)
    with WORKER_SEMAPHORE:
        date_only = startTime[:10]
        payload = {
            "fields": {
                "project": {"id": "45030"},
                "issuetype": {"id": "36"},
                "summary": "Table incident",
                "priority": {"id": "3"},
                "customfield_64796": {"id": "92707"},
                "customfield_64797": {"id": "92712"},  # table closed
                "customfield_64801": [{"id": "92737"}],
                "customfield_51948": "Madrid Studio",
                "customfield_65442": tableName,
                "customfield_54540": [{"key": "BODATA-1345079"}],
                "customfield_64651": [{"key": "BODATA-1413300"}],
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
                "customfield_16861": date_only
            }
        }
        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
            result = _handle_response(response, "cleaning_request")  # FIX #8: capture return value
            if result == -1:
                logger.error("cleaning_request handler reported failure for table %s", table)
        except requests.RequestException as e:
            logger.error("Network error in cleaning_request for table %s: %s", table, e)
            return -1


def mute(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        logger.info("Request to mute table %s at %s", x, formatted)
        currentTable, currentGF = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
        else:
            thread = threading.Thread(
                target=mute_request,
                args=(currentTable, currentGF, formatted, shift)
            )
            logger.debug("Spawning thread for mute on table %s", x)  # FIX #6: log thread spawn
            thread.start()

def close(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        logger.info("Request to close table %s at %s", x, formatted)
        currentTable, currentGF = getTable(x)
        if currentTable == -1:
            logger.warning("Table %s not found, ignoring", x)
        else:
            tableName = TABLE_NAMES.get(x, -1)
            thread = threading.Thread(
                target=close_request,
                args=(currentTable, currentGF, formatted, shift, tableName)
            )
            logger.debug("Spawning thread for close on table %s", x)  # FIX #6: log thread spawn
            thread.start()

def dt(table, startTime, endTime, gameID, dt_type, description):
    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    logger.info("Request to downtime table %s at %s", table, formattedA)
    currentTable, currentGF = getTable(table)
    if currentTable == -1:
        logger.warning("Table %s not found, ignoring", table)  # FIX #2: was referencing undefined `x`, now uses `table`
    else:
        tableName = TABLE_NAMES.get(table, -1)
        shift = get_shift(dtA_utc)
        if dt_type != 4:
            thread = threading.Thread(
                target=dt_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, dt_type, tableName, description),
            )
        else:
            thread = threading.Thread(
                target=cleaning_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, tableName)
            )
        logger.debug("Spawning thread for dt (type %s) on table %s", dt_type, table)  # FIX #6: log thread spawn
        thread.start()

def sendPayouts(
    code, table, timeStamp, gameID, relatedTo, link, title=None, open_each_issue_tab: bool = False
):
    """
    title: optional Jira summary (multiple-games flow). Passed through to payoutRequest as summary.

    After all payout threads finish, opens a single SDSYNC issues filter (by related Jira/TTS link)
    only if at least one payout thread was started.

    Returns:
        dict with keys threads_started (int), files_seen (int), files_skipped_unknown_casino (int),
        error (str | None). If error is set or threads_started == 0, no Jira creates were queued.
    """
    result = {
        "threads_started": 0,
        "files_seen": 0,
        "files_skipped_unknown_casino": 0,
        "error": None,
    }
    timeNow = datetime.now(timezone.utc)
    currentTable, currentGF = getTable(table)
    if currentTable == -1:
        result["error"] = f"Table '{table}' was not found. Check the studio table number."
        logger.error("sendPayouts aborted - table '%s' not found", table)
        return result
    try:
        dateEvent = _parse_payout_timestamp_to_date(timeStamp)
    except ValueError as e:
        result["error"] = (
            "Game timestamp must be: YYYY-MM-DD HH:MM:SS UTC (example: 2026-04-06 14:30:00 UTC)."
        )
        logger.error("sendPayouts aborted - bad timestamp %r: %s", timeStamp, e)
        return result
    shift = get_shift(timeNow)
    dateNow = timeNow.date()
    logger.info("Request to create payouts %s", code)
    factory_root = Path(os.environ.get("TICKET_FACTORY_REFUND_DIR", "/factory"))
    folder = factory_root / code
    if not folder.exists():
        result["error"] = (
            f"Refund output folder was not found: {folder}. "
            "If you use TICKET_FACTORY_REFUND_DIR, it must match where letters were written."
        )
        logger.error("sendPayouts aborted - folder not found: %s", folder)
        return result
    files = list(folder.glob("*.txt"))
    result["files_seen"] = len(files)
    if not files:
        result["error"] = f"No .txt refund files in folder: {folder}"
        logger.warning("sendPayouts - no .txt files found in folder: %s", folder)
        return result
    threads = []
    for file in files:
        transformed = payout_filename_stem_to_casino_lookup_key(file.stem)
        with open(file, encoding="utf-8") as f:
            content = f.read()
        casinoCode = getCasinoCode(transformed)
        if casinoCode == -1:
            result["files_skipped_unknown_casino"] += 1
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
                title,
                open_each_issue_tab,
            ),
        )
        threads.append(thread)
        result["threads_started"] += 1
        logger.debug("Spawning thread for payout on file %s", file)
        time.sleep(0.5)
        thread.start()

    if not threads:
        result["error"] = (
            "Refund .txt files were created, but no Jira payouts were started — "
            "no casino name matched casinos.csv (check spelling vs Excel / FT prefix)."
        )
        logger.error(
            "sendPayouts: %d file(s) in %s but all skipped (unknown casino)",
            len(files),
            folder,
        )
        return result

    def _open_batch_filter_when_done():
        for t in threads:
            t.join()
        batch_url = build_payout_batch_filter_url(relatedTo, link)
        if batch_url:
            logger.info("Opening payout batch filter (single tab)")
            webbrowser.open(batch_url)
        else:
            logger.warning("Could not build payout batch filter URL (related link empty or invalid)")

    threading.Thread(target=_open_batch_filter_when_done, daemon=True).start()
    return result


def getTable(x):
    logger.debug("Requested to get table %s", x)
    if(len(x) < 2):
        logger.warning("Table has less than 2 digits, ignoring")
        return -1, None #prevent that numbers <2 digts crashes the app
    table_key = str(x)
    config = TABLE_MAPS.get(x[1])
    if config is None:
        return -1, None
    data, gf_key = config
    logger.debug("Found %s on TABLE_MAPS for table_key = '%s'", data.get(table_key, -1), table_key)
    return data.get(table_key, -1), gf_key

def payout_filename_stem_to_casino_lookup_key(stem: str) -> str:
    """
    Refund files for funds-transfer casinos are named 'FT - {Casino}.txt'. casinos.csv keys use the
    plain casino name only — strip the FT prefix so getCasinoCode matches (same idea as EzBulk
    output names vs BODATA lookup).
    """
    transformed = stem.replace(" (", "-").replace(")", "")
    upper = transformed.upper()
    if upper.startswith("FT - "):
        return transformed[5:].strip()
    if upper.startswith("FT-"):
        return transformed[3:].lstrip("- ").strip()
    return transformed.strip()


def getCasinoCode(name):
    logger.debug("looking for casino code: %s", name)
    try:
        with open(resource_path("casinos.csv"), newline="", encoding="utf-8") as f:
            reader = csv.reader(f, delimiter=";")
            for row in reader:
                if row[1] == name:
                    logger.debug("%s is %s", row[1], row[0])
                    return row[0]
            logger.warning("BODATA not found for casino: %s", name)
            return -1
    except FileNotFoundError as e:
        logger.critical("casinos.csv not found: %s", e)
        return -1