"""Paths and starting values (rules document, section 12)."""
import os
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = CODE_DIR.parent
# A cloud server sets these; on your PC the defaults are used.
DATA_DIR = Path(os.environ.get("ALGOTRADE_DATA") or PROJECT_DIR / "data")
KEY_FILE = os.environ.get("ALGOTRADE_KEY_FILE") or None      # None: inside the data folder
BACKUP_DIR = os.environ.get("ALGOTRADE_BACKUPS") or None     # None: no automatic backup
DOMAIN = os.environ.get("ALGOTRADE_DOMAIN", "").strip().lower()   # empty: this PC only
FRONTEND_DIR = CODE_DIR / "frontend"
DATABASE = DATA_DIR / "practice.db"

HOST = "127.0.0.1"          # this PC only
PORT = 8765

DEFAULT_BUFFER_SECONDS = 1
DEFAULT_EXIT_LIMIT = 20            # new exit orders a day (the first order of each leg); changed under Settings
OPENING_WAIT_SECONDS = 15
WIDE_GAP_PERCENT = 0.05
WIDE_GAP_RUPEES = 1.0
ENGINE_INTERVAL_SECONDS = 0.25
# Only these indices are followed. Add or remove lines as "EXCHANGE:NAME".
INDICES = (
    "NSE:NIFTY 50",
    "BSE:SENSEX",
    "NSE:INDIA VIX",
)
