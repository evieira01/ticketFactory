import requests
import csv
import logging
import os
import re
import time
from html.parser import HTMLParser
from html import unescape

logger = logging.getLogger(__name__)
logger.debug("FETCH_TABLES module loaded")

# --- Configuration ---
BASE_URL       = "https://jira.evolution.com"
HELPDESK_BASE  = "https://helpdesk.evolution.com"
HELPDESK_GP_URL = f"{HELPDESK_BASE}/ticket/add?type=SHUFFLE_BY_SH"
FACTORY_FOLDER = f"{os.path.expanduser('~/Documents')}/factory"

# --- Attribute IDs ---
STUDIO_CODE_ID = "2752"
FLOOR_ID       = "3418"
TABLE_NUM_ID   = "2753"
ID             = "2747"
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
        ]
        for obj in objects
    ]

    _write_csv(
        filename=f"{FACTORY_FOLDER}/tables.csv",
        headers=["Key", "Name", "Studio Code Key", "Floor Key", "Table Number", "ID"],
        rows=rows,
    )
    return 0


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


def fetchCasinos(pat: str) -> None:
    """Fetches all active casinos and exports them to casinos.csv."""
    logger.info("Starting fetchCasinos workflow.")

    aql = 'objectTypeId = 514 AND "Status" IN ("BODATA-1450656")'
    objects = _fetch_objects(pat, aql, include_attributes=False, result_per_page=10_000)

    if objects is None:
        return
    if not objects:
        logger.warning("No active casinos found.")
        return

    rows = [[obj.get("objectKey"), obj.get("label")] for obj in objects]

    _write_csv(
        filename=f"{FACTORY_FOLDER}/casinos.csv",
        headers=["BODATA Key", "Name"],
        rows=rows,
    )


def gps_csv_path() -> str:
    """Absolute path to the exported helpdesk GPs CSV."""
    return os.path.join(FACTORY_FOLDER, "gps.csv")


def format_gps_csv_mtime() -> str | None:
    """Local date-time string from gps.csv modification time, or None if missing."""
    p = gps_csv_path()
    try:
        if not os.path.isfile(p):
            return None
        from datetime import datetime

        return datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return None


def count_gps_csv() -> int:
    path = gps_csv_path()
    if not os.path.isfile(path):
        return 0
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            return sum(1 for row in reader if str(row.get("Id", "")).strip())
    except OSError:
        return 0


class _DealerSelectParser(HTMLParser):
    """Extract option value/text pairs from select#dealer."""

    def __init__(self):
        super().__init__()
        self.in_dealer = False
        self.capture_option = False
        self.current_value = ""
        self.text_parts: list[str] = []
        self.dealers: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == "select" and ad.get("id") == "dealer":
            self.in_dealer = True
            return
        if self.in_dealer and tag == "option":
            self.capture_option = True
            self.current_value = (ad.get("value") or "").strip()
            self.text_parts = []

    def handle_endtag(self, tag):
        if tag == "select" and self.in_dealer:
            self.in_dealer = False
            return
        if tag == "option" and self.capture_option:
            name = unescape("".join(self.text_parts)).strip()
            name = re.sub(r"\s+", " ", name)
            if self.current_value and name:
                self.dealers.append((self.current_value, name))
            self.capture_option = False
            self.current_value = ""
            self.text_parts = []

    def handle_data(self, data):
        if self.capture_option:
            self.text_parts.append(data)


def parse_helpdesk_dealer_options(html: str) -> list[tuple[str, str]]:
    parser = _DealerSelectParser()
    parser.feed(html or "")
    seen = set()
    out = []
    for dealer_id, name in parser.dealers:
        if dealer_id in seen:
            continue
        seen.add(dealer_id)
        out.append((dealer_id, name))
    return out


_HELPDESK_GP_LOGIN_TIMEOUT_S = 600


def gps_desktop_xlsx_path() -> str:
    """Desktop path for the exported helpdesk GPs workbook."""
    return os.path.join(os.path.expanduser("~"), "Desktop", "helpdesk_gps.xlsx")


def _write_gps_xlsx(path: str, dealers: list[tuple[str, str]]) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "GPs"
    ws.append(["Value", "Text"])
    for dealer_id, name in dealers:
        ws.append([dealer_id, name])
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    wb.save(path)
    wb.close()
    logger.info("GP xlsx written  |  path=%s  |  rows=%d", path, len(dealers))


def _dealers_from_selenium_driver(driver) -> list[tuple[str, str]]:
    from selenium.webdriver.common.by import By

    options = driver.find_elements(By.CSS_SELECTOR, "select#dealer option")
    dealers = []
    seen = set()
    for opt in options:
        dealer_id = (opt.get_attribute("value") or "").strip()
        name = re.sub(r"\s+", " ", (opt.text or "").strip())
        if not dealer_id or not name or dealer_id in seen:
            continue
        seen.add(dealer_id)
        dealers.append((dealer_id, name))
    if dealers:
        return dealers
    return parse_helpdesk_dealer_options(driver.page_source or "")


def fetchHelpdeskGPs() -> tuple[int, str, str]:
    """
    Open a browser window to the helpdesk form, wait for the user to log in,
    then read GP/dealer options and write:
      - Desktop/helpdesk_gps.xlsx (Value, Text)
      - Documents/factory/gps.csv (for the app)

    Returns (count, error_message, xlsx_path). count is -1 on failure.
    """
    logger.info("Starting interactive fetchHelpdeskGPs from %s", HELPDESK_GP_URL)
    try:
        from selenium import webdriver
        from selenium.common.exceptions import TimeoutException, WebDriverException
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
    except ImportError:
        return -1, "Missing package selenium. Run: pip install selenium", ""

    options = Options()
    options.add_argument("--start-maximized")
    driver = None
    try:
        try:
            driver = webdriver.Chrome(options=options)
        except WebDriverException as e:
            logger.warning("Chrome WebDriver failed (%s); trying Edge", e)
            try:
                from selenium.webdriver.edge.options import Options as EdgeOptions

                edge_opts = EdgeOptions()
                edge_opts.add_argument("--start-maximized")
                driver = webdriver.Edge(options=edge_opts)
            except WebDriverException as e2:
                logger.exception("Could not start Chrome or Edge WebDriver")
                return -1, f"Could not open browser (install Chrome or Edge). {e2}", ""

        driver.get(HELPDESK_GP_URL)
        logger.info(
            "Waiting up to %ss for helpdesk dealer list after login",
            _HELPDESK_GP_LOGIN_TIMEOUT_S,
        )

        def _dealer_list_ready(drv) -> bool:
            try:
                opts = drv.find_elements(By.CSS_SELECTOR, "select#dealer option")
                return any((o.get_attribute("value") or "").strip() for o in opts)
            except Exception:
                return False

        try:
            WebDriverWait(driver, _HELPDESK_GP_LOGIN_TIMEOUT_S).until(_dealer_list_ready)
        except TimeoutException:
            return (
                -1,
                (
                    "Timed out waiting for the GP list. "
                    "Log into helpdesk in the opened browser window, then try again."
                ),
                "",
            )

        dealers = _dealers_from_selenium_driver(driver)
        if not dealers:
            return -1, "Dealer list loaded but no GP options were found.", ""

        xlsx_path = gps_desktop_xlsx_path()
        try:
            _write_gps_xlsx(xlsx_path, dealers)
        except Exception as e:
            logger.exception("Failed writing GP xlsx: %s", e)
            return -1, f"Could not write Desktop xlsx: {e}", ""

        _write_csv(
            filename=gps_csv_path(),
            headers=["Id", "Name"],
            rows=[[dealer_id, name] for dealer_id, name in dealers],
        )
        logger.info("fetchHelpdeskGPs complete — %d GP(s) → %s", len(dealers), xlsx_path)
        return len(dealers), "", xlsx_path
    except WebDriverException as e:
        logger.exception("fetchHelpdeskGPs browser error: %s", e)
        return -1, f"Browser error: {e}", ""
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
