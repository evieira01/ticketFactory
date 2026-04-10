import requests
import csv
import logging

logger = logging.getLogger(__name__)
logger.debug("FETCH_TABLES module loaded")

# --- Configuration ---
BASE_URL = "https://jira.evolution.com"

# --- IDs from your Inspector ---
STUDIO_CODE_ID = "2752"
FLOOR_ID       = "3418" 
TABLE_NUM_ID   = "2753"

def get_attr_by_id(attributes, attr_id, use_key=False):
    """
    Finds attribute value.
    If use_key=True, returns the Jira Key (e.g., BODATA-123).
    If use_key=False, returns the Name (e.g., Madrid Studio).
    """
    for attr in attributes:
        if str(attr.get('objectTypeAttributeId')) == str(attr_id):
            vals = attr.get('objectAttributeValues', [])
            if vals:
                # If it's a referenced object, it has a 'referencedObject' dictionary
                ref_obj = vals[0].get('referencedObject')
                if use_key and ref_obj:
                    return ref_obj.get('objectKey', "")
                return vals[0].get('displayValue', "")
    return ""

def run_export(studio, PAT):
    AQL = f'"Studio Code" IN ("{studio}") AND "Status" IN ("BODATA-1450656") AND "Table Number" IS NOT EMPTY'
    URL = f"{BASE_URL}/rest/insight/1.0/iql/objects"
    headers = {
        "Authorization": f"Bearer {PAT}",
        "Accept": "application/json"
    }
    params = {
        'iql': AQL,
        'includeAttributes': 'true',
        'resultPerPage': 500
    }

    logger.info("Connecting to %s", BASE_URL)
    response = requests.get(URL, params=params, headers=headers, verify=True)
    
    if response.status_code == 200:
        objects = response.json().get('objectEntries', [])
        filename = "/factory/tables.csv"
        
        with open(filename, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            # Updated Header names to reflect we are pulling Keys
            writer.writerow(['Key', 'Name', 'Studio Code Key', 'Floor Key', 'Table Number'])
            
            for obj in objects:
                attrs = obj.get('attributes', [])
                
                writer.writerow([
                    obj.get('objectKey'), # Main Object Key
                    obj.get('label'),     # Main Object Name
                    get_attr_by_id(attrs, STUDIO_CODE_ID, use_key=True), # Pulls Key
                    get_attr_by_id(attrs, FLOOR_ID, use_key=True),       # Pulls Key
                    get_attr_by_id(attrs, TABLE_NUM_ID, use_key=False)   # Pulls Name/Value
                ])
        
        logger.info("Success! Created %s", filename)
        return 0
    else:
        logger.error("Failed! Status %s", response.status_code)
        return -1