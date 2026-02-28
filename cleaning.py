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
    data = response.json()
    key = data.get("key")
    if key:
        browse_url = f"https://jira.evolution.com/browse/{key}"
        print("Opening:", browse_url)
        webbrowser.open(browse_url)
    else:
        print("No key found in response.")
        return -1