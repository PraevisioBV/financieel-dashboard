"""Settings, read from environment variables or a .env file in the project root."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")

# Name shown in the app, the authenticator app and the PDF report (working name until the product is named).
APP_NAME = os.environ.get("FIN_APP_NAME", "Financieel dashboard")

DATA_DIR = Path(os.environ.get("FIN_DATA_DIR", BASE_DIR / "data"))
DB_PATH = Path(os.environ.get("FIN_DB", DATA_DIR / "fin.db"))       # users, clients, log
CLIENT_DIR = Path(os.environ.get("FIN_CLIENT_DIR", DATA_DIR / "klanten"))  # one SQLite file per client
BACKUP_DIR = Path(os.environ.get("FIN_BACKUP_DIR", DATA_DIR / "backups"))
BACKUP_DAYS = int(os.environ.get("FIN_BACKUP_DAYS", "14"))

# JSON file with the Invantive login per client, never in the repository:
# {"praevisio": {"odata_url": "https://bridge-online.invantive.com/<segment>/odata4", "user": "...", "password": "..."}}
SECRETS_FILE = Path(os.environ.get("FIN_SECRETS", BASE_DIR / "secrets" / "invantive.json"))

# Signs the session cookie. Must be set to a long random value in production.
SESSION_SECRET = os.environ.get("FIN_SESSION_SECRET", "")
# Only send the session cookie over HTTPS (set to 0 for local development).
COOKIE_SECURE = os.environ.get("FIN_COOKIE_SECURE", "1") == "1"


def client_db(slug: str) -> Path:
    return CLIENT_DIR / f"{slug}.sqlite"
