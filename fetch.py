import requests
import csv
import logging
import os
import time
import re
import tempfile

logger = logging.getLogger(__name__)
logger.debug("FETCH_TABLES module loaded")

# --- Configuration ---
BASE_URL       = "https://jira.evolution.com"
FACTORY_FOLDER = f"{os.path.expanduser('~/Documents')}/factory"

# --- Attribute IDs ---
STUDIO_CODE_ID = "2752"
FLOOR_ID       = "3418"
TABLE_NUM_ID   = "2753"
ID             = "2747"
GAME_TYPE_ID   = "2750"
TABLES_FETCH_WALL_LIMIT_S = 600


class FetchTablesTimedOut(Exception):
    """Raised when fetchTables exceeds the wall-clock timeout."""


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _build_headers(pat: str) -> dict:
    return {"Authorization": f"Bearer {pat}", "Accept": "application/json"}


def _iql_objects_request_page(
    pat: str,
    aql: str,
    include_attributes: bool,
    result_per_page: int,
    page: int,
    deadline: float | None = None,
) -> dict | None:
    """
    Single GET /iql/objects page. Returns parsed JSON dict or None on failure.
    """
    if deadline is not None and time.monotonic() >= deadline:
        raise FetchTablesTimedOut

    url = f"{BASE_URL}/rest/insight/1.0/iql/objects"
    params = {
        "iql": aql,
        "includeAttributes": str(include_attributes).lower(),
        "resultPerPage": result_per_page,
        "page": page,
    }

    logger.info("Querying Insight API  |  url=%s  |  page=%s", url, page)
    logger.debug("AQL: %s", aql)
    logger.debug("Params: %s", params)

    if deadline is None:
        req_timeout = (30, 180)
    else:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FetchTablesTimedOut
        req_timeout = (30, max(10.0, min(180.0, remaining)))

    response = requests.get(
        url,
        params=params,
        headers=_build_headers(pat),
        verify=True,
        timeout=req_timeout,
    )
    logger.info("Response received  |  status=%s", response.status_code)

    if response.status_code != 200:
        logger.error("Request failed  |  status=%s  |  body=%s", response.status_code, response.text)
        return None

    text = (response.text or "").strip()
    if not text:
        logger.error(
            "Insight IQL returned HTTP 200 with an empty body — often a proxy/HTML error or wrong endpoint. "
            "URL=%s",
            response.url,
        )
        return None

    try:
        payload = response.json()
    except requests.exceptions.JSONDecodeError as e:
        logger.error(
            "Insight IQL returned non-JSON (HTTP 200): %s | content-type=%s | body_start=%r",
            e,
            response.headers.get("Content-Type", ""),
            text[:800],
        )
        return None

    if not isinstance(payload, dict):
        logger.error("Insight IQL JSON root is not an object: %r", type(payload).__name__)
        return None

    objects = payload.get("objectEntries", [])
    if not isinstance(objects, list):
        logger.error("objectEntries is not a list: %r", type(objects).__name__)
        return None

    logger.info("Objects returned (page %s): %d", page, len(objects))
    return payload


def _fetch_objects(pat: str, aql: str, include_attributes: bool = False, result_per_page: int = 500) -> list | None:
    """
    Executes an IQL query — first page only (backward compatible for small result sets).
    """
    payload = _iql_objects_request_page(pat, aql, include_attributes, result_per_page, page=1)
    if payload is None:
        return None
    return payload.get("objectEntries", [])


def _fetch_all_iql_objects(
    pat: str,
    aql: str,
    include_attributes: bool,
    result_per_page: int,
    on_progress=None,
    deadline: float | None = None,
) -> list | None:
    """
    Paginate through all IQL results (Insight uses ``page`` + ``resultPerPage``).
    ``on_progress(loaded_count, total_filter_count_or_none)`` called after each page.
    """
    all_entries: list = []
    page = 1
    total_filter: int | None = None
    max_pages = 5000

    while page <= max_pages:
        if deadline is not None and time.monotonic() >= deadline:
            raise FetchTablesTimedOut
        payload = _iql_objects_request_page(
            pat, aql, include_attributes, result_per_page, page, deadline=deadline
        )
        if payload is None:
            return None

        if total_filter is None:
            tf = payload.get("totalFilterCount")
            if isinstance(tf, int) and tf >= 0:
                total_filter = tf
                logger.info("IQL totalFilterCount=%s", total_filter)

        batch = payload.get("objectEntries", [])
        if not batch:
            break

        all_entries.extend(batch)
        if on_progress:
            on_progress(len(all_entries), total_filter)

        if total_filter is not None and len(all_entries) >= total_filter:
            break
        if len(batch) < result_per_page:
            break
        page += 1

    return all_entries


def _write_csv(filename: str, headers: list, rows: list[list]) -> None:
    """Writes rows to a CSV file, creating parent directories if needed."""
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    with open(filename, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)
    logger.info("CSV written  |  path=%s  |  rows=%d", filename, len(rows))


def _write_tables_csv_atomic(filename: str, headers: list, rows: list[list]) -> None:
    """Replace the table list only after the entire new CSV has been written."""
    directory = os.path.dirname(filename) or "."
    os.makedirs(directory, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8", dir=directory,
            prefix=".tables-", suffix=".tmp", delete=False,
        ) as f:
            temp_path = f.name
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows(rows)
        os.replace(temp_path, filename)
        temp_path = None
        logger.info("CSV written  |  path=%s  |  rows=%d", filename, len(rows))
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except FileNotFoundError:
                pass
            except OSError:
                logger.warning("Could not remove temporary tables CSV %s", temp_path, exc_info=True)


def get_attr_by_id(attributes: list, attr_id: str, use_key: bool = False) -> str:
    """
    Finds an attribute value by its objectTypeAttributeId.
    - use_key=True  → returns the Jira object key (e.g. BODATA-123)
    - use_key=False → returns the display name (e.g. Madrid Studio)
    """
    for attr in attributes:
        if str(attr.get("objectTypeAttributeId")) == str(attr_id):
            vals = attr.get("objectAttributeValues", [])
            if vals:
                ref_obj = vals[0].get("referencedObject")
                if use_key and ref_obj:
                    return ref_obj.get("objectKey", "")
                return vals[0].get("displayValue", "")
    return ""


# ---------------------------------------------------------------------------
# Public fetch functions
# ---------------------------------------------------------------------------

def tables_csv_path() -> str:
    """Absolute path to the exported tables CSV."""
    return os.path.join(FACTORY_FOLDER, "tables.csv")


def format_tables_csv_mtime() -> str | None:
    """Local date-time string from tables.csv modification time, or None if missing."""
    p = tables_csv_path()
    try:
        if not os.path.isfile(p):
            return None
        from datetime import datetime

        m = os.path.getmtime(p)
        return datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return None


def fetchTables(studioList: list, pat: str) -> int:
    """
    Fetches active tables for all given studio keys (Insight \"Studio Code\" IN (...))
    and writes tables.csv. Returns 0 on success (including no rows), -1 on API/IO failure,
    -2 if fetching exceeds TABLES_FETCH_WALL_LIMIT_S.
    Paginates automatically for large result sets.
    """
    if not studioList:
        logger.warning("fetchTables called with empty studioList; skipping.")
        return 0

    studios = ", ".join(f'"{x}"' for x in studioList)
    logger.info("Starting fetchTables workflow. Selected studios = %s", studios)

    aql = (
        f'"Studio Code" IN ({studios}) '
        f'AND "Status" IN ("BODATA-1450656") '
        f'AND "Table Number" IS NOT EMPTY'
    )

    per_page = 500
    deadline = time.monotonic() + TABLES_FETCH_WALL_LIMIT_S
    try:
        objects = _fetch_all_iql_objects(
            pat, aql, True, per_page, on_progress=None, deadline=deadline
        )
    except FetchTablesTimedOut:
        logger.error(
            "fetchTables took more than %s seconds and was aborted.",
            TABLES_FETCH_WALL_LIMIT_S,
        )
        return -2

    if objects is None:
        return -1
    if not objects:
        logger.warning("No active tables found for studio=%s", studios)
        return 0

    rows = [
        [
            obj.get("objectKey"),
            obj.get("label"),
            get_attr_by_id(obj.get("attributes", []), STUDIO_CODE_ID, use_key=True),
            get_attr_by_id(obj.get("attributes", []), FLOOR_ID, use_key=True),
            get_attr_by_id(obj.get("attributes", []), TABLE_NUM_ID, use_key=False),
            get_attr_by_id(obj.get("attributes", []), ID, use_key=False),
            get_attr_by_id(obj.get("attributes", []), GAME_TYPE_ID, use_key=False),
        ]
        for obj in objects
    ]

    _write_tables_csv_atomic(
        filename=f"{FACTORY_FOLDER}/tables.csv",
        headers=[
            "Key",
            "Name",
            "Studio Code Key",
            "Floor Key",
            "Table Number",
            "ID",
            "Game Type",
        ],
        rows=rows,
    )
    return 0


def find_tables_on_demand(studio_keys: list[str], table_numbers: list[str], pat: str) -> dict:
    """Look up requested table numbers in the selected studios, in bounded batches."""
    numbers = list(dict.fromkeys(str(number).strip() for number in table_numbers))
    keys = sorted(set(str(key).strip() for key in studio_keys))
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", number) for number in numbers):
        raise ValueError("Invalid table number")
    if not keys or any(not re.fullmatch(r"BODATA-[0-9]+", key) for key in keys):
        raise ValueError("Select at least one valid studio location")
    if not pat:
        raise ValueError("Configure a PAT before looking up tables")
    if not numbers:
        return {}
    result = {}
    for offset in range(0, len(numbers), 40):
        chunk = numbers[offset:offset + 40]
        requested = set(chunk)
        terms = [f'"Table Number" IN ("{number}")' for number in chunk]
        table_filter = terms[0] if len(terms) == 1 else "(" + " OR ".join(terms) + ")"
        deadline = time.monotonic() + 30
        objects = _fetch_all_iql_objects(pat, table_filter, True, 100, deadline=deadline)
        if objects is None:
            raise RuntimeError("Jira table lookup failed")
        for obj in objects:
            attrs = obj.get("attributes") or []
            number = get_attr_by_id(attrs, TABLE_NUM_ID).strip()
            studio = get_attr_by_id(attrs, STUDIO_CODE_ID, use_key=True)
            if number not in requested or studio not in keys:
                continue
            if number in result:
                raise ValueError(f"Table {number} matches multiple selected studios or records")
            floor = get_attr_by_id(attrs, FLOOR_ID, use_key=True)
            if not re.fullmatch(r"BODATA-[0-9]+", floor or ""):
                raise ValueError(f"Table {number} has no valid floor code")
            key = str(obj.get("objectKey") or "").strip()
            if not re.fullmatch(r"BODATA-[0-9]+", key):
                raise ValueError(f"Table {number} has no valid object key")
            result[number] = (key, floor, str(obj.get("label") or ""), studio,
                              get_attr_by_id(attrs, ID), get_attr_by_id(attrs, GAME_TYPE_ID))
    return result


def find_table_on_demand(studio_keys: list[str], table_number: str, pat: str) -> tuple | None:
    """Look up one table in the selected studios."""
    number = str(table_number).strip()
    return find_tables_on_demand(studio_keys, [number], pat).get(number)


def fetchStudios(pat: str) -> dict | None:
    """Fetches all non-Academy studios. Returns {name: bodata_key} or None on failure."""
    logger.info("Starting fetchStudios workflow.")

    aql = 'objectTypeId = 517 AND "Name" NOT LIKE "Academy"'
    objects = _fetch_objects(pat, aql, include_attributes=False, result_per_page=50)

    if objects is None:
        return None
    if not objects:
        logger.warning("No studios found matching the criteria.")
        return {}

    studios = {obj.get("label"): obj.get("objectKey") for obj in objects}
    logger.info("Fetched %d studios", len(studios))
    return studios


def fetchCasinos(pat: str) -> int:
    """
    Fetches all active casinos and exports them to casinos.csv.
    Returns 0 on success (including no rows), -1 on API/IO failure.
    """
    logger.info("Starting fetchCasinos workflow.")

    aql = 'objectTypeId = 514 AND "Status" IN ("BODATA-1450656")'
    objects = _fetch_objects(pat, aql, include_attributes=False, result_per_page=10_000)

    if objects is None:
        return -1
    if not objects:
        logger.warning("No active casinos found.")
        return 0

    rows = [[obj.get("objectKey"), obj.get("label")] for obj in objects]

    try:
        _write_csv(
            filename=f"{FACTORY_FOLDER}/casinos.csv",
            headers=["BODATA Key", "Name"],
            rows=rows,
        )
    except OSError as e:
        logger.error("Failed to write casinos.csv: %s", e)
        return -1
    return 0
