import logging
import os
from datetime import datetime
import sys

# ---------- Logging setup ----------
today = datetime.today().strftime('%Y-%m-%d')

os.makedirs("/factory", exist_ok=True)
logger = logging.getLogger(__name__)
logging.basicConfig(
    filename=f"/factory/{today}.log",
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