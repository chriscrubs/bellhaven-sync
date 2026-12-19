import os
from pathlib import Path

BASE_URL = os.environ.get("BH_BASE_URL", "https://analyst-assessment-production.up.railway.app").rstrip("/")
API_BASE = os.environ.get("BH_API_BASE", BASE_URL + "/api/v1")
TOKEN = os.environ.get("BH_TOKEN", "")

DATA_DIR = Path(os.environ.get("BH_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DB_PATH = Path(os.environ.get("BH_DB_PATH", DATA_DIR / "proposals.db"))

PARENT_NAME = "Bellhaven Senior Living"
PARENT_ADDRESS_HINT = "400 Bellhaven Way"

# Score thresholds (0-100). See matcher.score() for the components.
CONFIDENT = 60
POSSIBLE = 40

NOTE_TAG = "[bellhaven-sync]"

SYNC_PHONE = os.environ.get("BH_SYNC_PHONE") == "1"
