import logging
import os
from datetime import datetime, timedelta
import sys

# ---------- Logging setup ----------
today = datetime.today().strftime('%Y-%m-%d')
one_week_ago = datetime.now() - timedelta(days=7)

factoryFolder = f"{os.path.expanduser("~/Documents")}/factory"

os.makedirs(factoryFolder, exist_ok=True)
logger = logging.getLogger(__name__)
logging.basicConfig(
    filename=f"{factoryFolder}/{today}.log",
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
logger.debug("LOGGER module loaded")

for filename in os.listdir(f"{factoryFolder}"):
    if filename.endswith(".log"):
        try:
            # Remove .log and parse date
            date_str = filename[:-4]  # "YYYY-MM-DD"
            file_date = datetime.strptime(date_str, "%Y-%m-%d")

            if file_date < one_week_ago:
                logger.warning("%s is more than 7 days old and will be deleted!", filename)
                file_path = os.path.join(factoryFolder, filename)
                os.remove(file_path)
                logger.warning("Deleted: %s", file_path)

        except ValueError:
            continue