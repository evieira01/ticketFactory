import requests
import keyring
import json
from datetime import datetime, timezone
import pytz
import sys
import os
import webbrowser
import threading
url = "https://jira.evolution.com/rest/api/2/issue"
GF = ""


#-----------PAT------------
def patDefined():
    api_key = getPAT()
    if api_key == None: 
        print("[BACKEND] PAT not Found")
        return False
    else: 
        print("[BACKEND] PAT Found")
        return True

def getPAT():
    if keyring.get_password("ticketFactory", "PAT"):
        return keyring.get_password("ticketFactory", "PAT")
    else:
        return None

def setPAT(newPAT):
    if not newPAT:
        print("[BACKEND] Empty PAT not saved!")
        keyring.delete_password("ticketFactory", "PAT")
        return False
    keyring.set_password("ticketFactory", "PAT", newPAT)
    print("[BACKEND] PAT saved")
    return True
#-----------PAT------------

def mute_request(table, floor, formatted_datetime, shift):
    date_only = formatted_datetime[:10]
    headers = {
    "Authorization": f"Bearer {getPAT()}",
    "Content-Type": "application/json"
    }
    payload = {
        "fields": {
            "project": {"id": "45030"},
            "issuetype": {"id": "36"},
            "summary": "Table incident",
            "priority": {"id": "3"},
            "customfield_64796": {"id": "92710"}, #incident -> sound off
            "customfield_64799": {"id": "92723"}, #sound off details -> request by TM

            "customfield_54540": [{"key": "BODATA-1345079"}],
            "customfield_64651": [{"key": "BODATA-1413300"}],
            "customfield_64652": [{"key": floor}],
            "customfield_64653": [{"key": table}],
            "customfield_64547": {"id": "91996"},
            "customfield_18185": {"id": "20218"},
            "customfield_64242": {"id": "91582"},
            "customfield_64244": {"id": "91589"},
            "customfield_18156": date_only,
            "customfield_64643": formatted_datetime,
            "customfield_17258": {"id": "17707"},
            #"customfield_22051": {"id": shift},
            "customfield_22051": "not valid",
            "customfield_16861": date_only
        }
    }


    response = requests.post(url, headers=headers, json=payload)
    print("Status Code:", response.status_code)
    print("Response:", response.text)
    try:
        data = response.json()
    except ValueError:
        print("[BACKEND] Non‑JSON response from Jira (mute_request) – possibly login page or HTML error.")
        return -1
    key = data.get("key")
    if key:
        browse_url = f"https://jira.evolution.com/browse/{key}"
        print("Opening:", browse_url)
        webbrowser.open(browse_url)
    else:
        print("No key found in response.")
        return -1

def close_request(table, floor, formatted_datetime, shift, tableName):
    date_only = formatted_datetime[:10]
    headers = {
    "Authorization": f"Bearer {getPAT()}",
    "Content-Type": "application/json"
    }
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


    response = requests.post(url, headers=headers, json=payload)
    print("Status Code:", response.status_code)
    print("Response:", response.text)
    try:
        data = response.json()
    except ValueError:
        print("[BACKEND] Non‑JSON response from Jira (close_request) – possibly login page or HTML error.")
        return -1
    key = data.get("key")
    if key:
        browse_url = f"https://jira.evolution.com/browse/{key}"
        print("Opening:", browse_url)
        webbrowser.open(browse_url)
    else:
        print("No key found in response.")
        return -1

def dt_request(table, floor, startTime, endTime, gameID, shift, dt_type, tableName):
    date_only = startTime[:10]

    type_code = ""
    match dt_type:
        case 0:
            type_code = "92759" #SOS
        case 1:
            type_code = "93285" #T3
        case 2:
            type_code = "93286" #Wheel
        case 3:
            type_code = "93273" #Layout
        case _:
            print("[REQUEST] Invalid type:", dt_type)
            return -1
        

    headers = {
    "Authorization": f"Bearer {getPAT()}",
    "Content-Type": "application/json"
    }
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


    response = requests.post(url, headers=headers, json=payload)
    print("Status Code:", response.status_code)
    print("Response:", response.text)
    try:
        data = response.json()
    except ValueError:
        print("[BACKEND] Non‑JSON response from Jira (dt_request) – possibly login page or HTML error.")
        return -1
    key = data.get("key")
    if key:
        browse_url = f"https://jira.evolution.com/browse/{key}"
        print("Opening:", browse_url)
        webbrowser.open(browse_url)
    else:
        print("No key found in response.")
        return -1


def cleaning_request(table, floor, startTime, endTime, gameID, shift, tableName):
    date_only = startTime[:10]

    headers = {
    "Authorization": f"Bearer {getPAT()}",
    "Content-Type": "application/json"
    }
    payload = {
        "fields": {
            "project": {"id": "45030"},
            "issuetype": {"id": "36"},
            "summary": "Table incident",
            "priority": {"id": "3"},
            "customfield_64796": {"id": "92707"},
            "customfield_64797": {"id": "92712"}, #table closed
            "customfield_64801": [{"id": "92737"}],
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


    response = requests.post(url, headers=headers, json=payload)
    print("Status Code:", response.status_code)
    print("Response:", response.text)
    try:
        data = response.json()
    except ValueError:
        print("[BACKEND] Non‑JSON response from Jira (cleaning_request) – possibly login page or HTML error.")
        return -1
    key = data.get("key")
    if key:
        browse_url = f"https://jira.evolution.com/browse/{key}"
        print("Opening:", browse_url)
        webbrowser.open(browse_url)
    else:
        print("No key found in response.")
        return -1


def mute(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000") #Date in UTC
    for x in tables:
        print(f'[BACKEND] Request to mute table {x} at {formatted}')
        currentTable, currentGF = getTable(x) #table and gaming floor
        if currentTable == -1:
            print(f'[BACKEND] Table {x} not found, ignoring')
        else:
            spanish_tz = pytz.timezone("Europe/Madrid")
            dt_spanish = dt_utc.astimezone(spanish_tz)
            hour = dt_spanish.hour
            if 15 <= hour < 23:
                shift = "92077"
            elif hour >= 23 or hour < 7:
                shift = "92078"
            else:
                shift = "92076"
            thread = threading.Thread(
                target=mute_request,
                args=(currentTable, currentGF, formatted, shift)
            )
            thread.start()

def close(tables, startTime):
    dt = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dt_utc = dt.replace(tzinfo=timezone.utc)
    formatted = dt_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000") #Date in UTC
    for x in tables:
        print(f'[BACKEND] Request to close table {x} at {formatted}')
        currentTable, currentGF = getTable(x) #table and gaming floor
        if currentTable == -1:
            print(f'[BACKEND] Table {x} not found, ignoring')
        else:
            with open(resource_path("tables.json"), "r", encoding="utf-8") as f: #get table name from json
                data = json.load(f)
                tableName = data.get(x, -1)
            spanish_tz = pytz.timezone("Europe/Madrid")
            dt_spanish = dt_utc.astimezone(spanish_tz)
            hour = dt_spanish.hour
            if 15 <= hour < 23:
                shift = "92077"
            elif hour >= 23 or hour < 7:
                shift = "92078"
            else:
                shift = "92076"
            thread = threading.Thread(
                target=close_request,
                args=(currentTable, currentGF, formatted, shift, tableName)
            )
            thread.start()


def dt(table, startTime, endTime, gameID, dt_type):
    dtA = datetime.strptime(startTime, "%Y-%m-%d %H:%M")
    dtB = datetime.strptime(endTime, "%Y-%m-%d %H:%M")
    dtA_utc = dtA.replace(tzinfo=timezone.utc)
    dtB_utc = dtB.replace(tzinfo=timezone.utc)
    formattedA = dtA_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000") #Date in UTC
    formattedB = dtB_utc.strftime("%Y-%m-%dT%H:%M:%S.000+0000") #Date in UTC
    print(f'[BACKEND] Request to downtime table {table} DT: {formattedA} - {formattedB}')
    currentTable, currentGF = getTable(table) #table and gaming floor
    if currentTable == -1:
        print(f'[BACKEND] Table {table} not found, ignoring')
    else:
        with open(resource_path("tables.json"), "r", encoding="utf-8") as f: #get table name from json
            data = json.load(f)
            tableName = data.get(table, -1)
        spanish_tz = pytz.timezone("Europe/Madrid")
        dt_spanish = dtA_utc.astimezone(spanish_tz)
        hour = dt_spanish.hour
        if 15 <= hour < 23:
            shift = "92077"
        elif hour >= 23 or hour < 7:
            shift = "92078"
        else:
            shift = "92076"
        
        if dt_type != 4:
            thread = threading.Thread(
                target=dt_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, dt_type, tableName)
            )
            thread.start()
        else:
            thread = threading.Thread(
                target=cleaning_request,
                args=(currentTable, currentGF, formattedA, formattedB, gameID, shift, tableName)
            )
            thread.start()
            
def resource_path(filename):
    if hasattr(sys, "_MEIPASS"):  # Running from PyInstaller bundle
        return os.path.join(sys._MEIPASS, filename)
    return os.path.join(os.path.abspath("."), filename)

def getTable(x):
    table_key = str(x)
    match x[1]:
        case "2":
            with open(resource_path("juegosdeespectaculo.json"), "r") as f:
                data = json.load(f)
            return data.get(table_key, -1), "BODATA-1508588"         

        case "3":
            with open(resource_path("catalunya.json"), "r") as f:
                data = json.load(f)
            return data.get(table_key, -1), "BODATA-1508514"

        case "5":
            with open(resource_path("andalucia.json"), "r") as f:
                data = json.load(f)
            return data.get(table_key, -1), "BODATA-1508547"

        case "6":
            with open(resource_path("galicia.json"), "r") as f:
                data = json.load(f)
            return data.get(table_key, -1), "BODATA-1508536"

        case "7":
            with open(resource_path("asturias.json"), "r") as f:
                data = json.load(f)
            return data.get(table_key, -1), "BODATA-1551583"

        case _:
            return -1

