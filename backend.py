import requests
import keyring
import json
from datetime import datetime, timezone
import pytz
import sys
import os
import webbrowser
import threading
from pathlib import Path
import csv

MAX_WORKERS = 10
WORKER_SEMAPHORE = threading.Semaphore(MAX_WORKERS)

JIRA_URL = "https://jira.evolution.com/rest/api/2/issue"
JIRA_BROWSE_URL = "https://jira.evolution.com/browse/"

# -----------PAT------------
def patDefined():
    api_key = getPAT()
    if api_key == None:
        print("[BACKEND] PAT not Found")
        return False
    else:
        print("[BACKEND] PAT Found")
        return True

def getPAT():
    return keyring.get_password("ticketFactory", "PAT")

def setPAT(newPAT):
    if not newPAT:
        print("[BACKEND] Empty PAT not saved!")
        keyring.delete_password("ticketFactory", "PAT")
        return False
    keyring.set_password("ticketFactory", "PAT", newPAT)
    print("[BACKEND] PAT saved")
    return True
# -----------PAT------------


# -----------TABLE DATA (loaded once at startup)------------
def resource_path(filename):
    if hasattr(sys, "_MEIPASS"):  # Running from PyInstaller bundle
        return os.path.join(sys._MEIPASS, filename)
    return os.path.join(os.path.abspath("."), filename)

_TABLE_CONFIGS = {
    "2": ("juegosdeespectaculo.json", "BODATA-1508588"),
    "3": ("catalunya.json",           "BODATA-1508514"),
    "5": ("andalucia.json",           "BODATA-1508547"),
    "6": ("galicia.json",             "BODATA-1508536"),
    "7": ("asturias.json",            "BODATA-1551583"),
}

def _load_table_maps():
    maps = {}
    for key, (filename, gf_key) in _TABLE_CONFIGS.items():
        with open(resource_path(filename), "r", encoding="utf-8") as f:
            maps[key] = (json.load(f), gf_key)
    return maps

def _load_names_map():
    with open(resource_path("tables.json"), "r", encoding="utf-8") as f:
        return json.load(f)

# Loaded once, reused everywhere
TABLE_MAPS = _load_table_maps()
TABLE_NAMES = _load_names_map()
# -----------TABLE DATA------------


# -----------HELPERS------------
def _get_headers():
    return {
        "Authorization": f"Bearer {getPAT()}",
        "Content-Type": "application/json"
    }

def _handle_response(response, caller="request"):
    print("Status Code:", response.status_code) 
    if not response.ok:
        print("Response:", response.text) #Only log body if response != 2xx
    try:
        data = response.json()
    except ValueError:
        print(f"[BACKEND] Non-JSON response from Jira ({caller}) – possibly login page or HTML error.")
        return -1
    key = data.get("key")
    if key:
        browse_url = f"{JIRA_BROWSE_URL}{key}"
        print("Opening:", browse_url)
        webbrowser.open(browse_url)
    else:
        print("No key found in response.")
        return -1

def get_shift(dt_utc):
    spanish_tz = pytz.timezone("Europe/Madrid")
    hour = dt_utc.astimezone(spanish_tz).hour
    if 15 <= hour < 23:
        return "92077"
    elif hour >= 23 or hour < 7:
        return "92078"
    return "92076"
# -----------HELPERS------------


def mute_request(table, floor, formatted_datetime, shift):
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
            _handle_response(response, "mute_request")
        except requests.RequestException as e:
            print(f"[BACKEND] Network error: {e}")
            return -1

def payoutRequest(licensee, table, timeStamp, dateEvent, dateNow, gameID, description, relatedTo, link, shift):
    with WORKER_SEMAPHORE:
        payload = {
            "fields": {
                "project": {"id": "45330"},
                "issuetype": {"id": "34403"},
                "summary": "Payout",

                "customfield_54540": [{"key": "BODATA-1345079"}], #boEnv
                "customfield_64606": [{"key": licensee}], #Licensee
                "customfield_64241": [{"key": table}], #Affected table
                "customfield_64607": {"id": "92891"}, #Game ID type -> gameID

                "customfield_64640": timeStamp, #Game Time Stamp
                "customfield_18156": dateEvent, #Date of event (maybe use .isoformat()?)
                "customfield_54048": [gameID], #Game Id
                "description": description, #description
                "customfield_64609": {"id": "92896"}, #Calculation type -> Refund tool
                "customfield_22051": {"id": shift}, #Shift type
                "customfield_16861": dateNow, #Shift date (maybe use .isoformat()?)
            }
        }
        if relatedTo == "tts":
            payload["fields"]["customfield_69477"] = {"id": "99235"} #Related ticket (TTS/JIRA)
            payload["fields"]["customfield_64610"] = link
        else:
            payload["fields"]["customfield_69477"] = {"id": "99236"}
            payload["fields"]["customfield_69240"] = link

        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
            _handle_response(response, "payout_request")
        except requests.RequestException as e:
            print(f"[BACKEND] Network error: {e}")
            return -1
        except Exception as e:
            print(f"[BACKEND] Unexpected error in payoutRequest: {e}")
            return -1

def close_request(table, floor, formatted_datetime, shift, tableName):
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
            _handle_response(response, "close_request")
        except requests.RequestException as e:
            print(f"[BACKEND] Network error: {e}")
            return -1

def dt_request(table, floor, startTime, endTime, gameID, shift, dt_type, tableName):
    with WORKER_SEMAPHORE:
        date_only = startTime[:10]
        match dt_type:
            case 0: type_code = "92759"  # SOS
            case 1: type_code = "93285"  # T3
            case 2: type_code = "93286"  # Wheel
            case 3: type_code = "93273"  # Layout
            case _:
                print("[REQUEST] Invalid type:", dt_type)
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
                "customfield_16861": date_only
            }
        }
        if gameID.strip():
            payload["fields"]["customfield_64243"] = {"id": "91586"}

        try:
            response = requests.post(JIRA_URL, headers=_get_headers(), json=payload, timeout=10)
            _handle_response(response, "dt_request")
        except requests.RequestException as e:
            print(f"[BACKEND] Network error: {e}")
            return -1

def cleaning_request(table, floor, startTime, endTime, gameID, shift, tableName):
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
            _handle_response(response, "cleaning_request")
        except requests.RequestException as e:
            print(f"[BACKEND] Network error: {e}")
            return -1


def mute(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        print(f'[BACKEND] Request to mute table {x} at {formatted}')
        currentTable, currentGF = getTable(x)
        if currentTable == -1:
            print(f'[BACKEND] Table {x} not found, ignoring')
        else:
            thread = threading.Thread(
                target=mute_request,
                args=(currentTable, currentGF, formatted, shift),
                daemon=True
            )
            thread.start()

def close(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    shift = get_shift(dt_utc)
    for x in tables:
        print(f'[BACKEND] Request to close table {x} at {formatted}')
        currentTable, currentGF = getTable(x)
        if currentTable == -1:
            print(f'[BACKEND] Table {x} not found, ignoring')
        else:
            tableName = TABLE_NAMES.get(x, -1)
            thread = threading.Thread(
                target=close_request,
                args=(currentTable, currentGF, formatted, shift, tableName),
                daemon=True
            )
            thread.start()

def dt(table, startTime, endTime, gameID, dt_type):
    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    print(f'[BACKEND] Request to downtime table {table} DT: {formattedA} - {formattedB}')
    currentTable, currentGF = getTable(table)
    if currentTable == -1:
        print(f'[BACKEND] Table {table} not found, ignoring')
    else:
        tableName = TABLE_NAMES.get(table, -1)
        shift = get_shift(dtA_utc)
        if dt_type != 4:
            thread = threading.Thread(
                target=dt_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, dt_type, tableName),
                daemon=True
            )
        else:
            thread = threading.Thread(
                target=cleaning_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, tableName),
                daemon=True
            )
        thread.start()

def sendPayouts(code, table, timeStamp, gameID, relatedTo, link):
    timeNow = datetime.now(timezone.utc)
    currentTable, currentGF = getTable(table) #GET TABLE BODATA
    dateEvent = datetime.strptime(timeStamp, "%Y-%m-%d %H:%M:%S %Z").date() #GET DATE OF EVENT BASED ON TIMESTAMP
    shift = get_shift(timeNow) #GET SHIFT BASED ON CURRENT DATE
    dateNow = timeNow.date() #GET CURRENT DATE
    print(f'[BACKEND] Request to create payouts {code}')
    folder = Path(f'/factory/{code}/')
    for file in folder.glob("*.txt"):
        filename = file.stem
        transformed = filename.replace(" (", "-").replace(")", "") #Transform absolute path to raw casino name
        with open(file, encoding="utf-8") as f:
           content = f.read() #GET DESCRIPTION
        casinoCode = getCasinoCode(transformed) #GET CASINO CODE
        print(f'[BACKEND] Scanned {file}')
        thread = threading.Thread(
            target=payoutRequest,
            args=(casinoCode, currentTable, timeStamp, dateEvent, dateNow, gameID, content, relatedTo, link, shift),
            daemon=True
        )
        thread.start()


def getTable(x):
    if(len(x) < 2):
        return -1, None #prevent that numbers <2 digts crashes the app
    table_key = str(x)
    config = TABLE_MAPS.get(x[1])
    if config is None:
        return -1, None
    data, gf_key = config
    return data.get(table_key, -1), gf_key

def getCasinoCode(name):
    with open("casinos.csv", newline="", encoding="utf-8") as f:
        reader = csv.reader(f, delimiter=";")
        for row in reader:
            if row[1] == name:
                print("[BACKEND] " + row[1] + row[0])
                return row[0]
        else:
            print("[BACKEND] BODATA not found")
            return -1