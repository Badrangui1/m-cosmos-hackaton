import os
from pathlib import Path

def _bool(name, default):
    return os.getenv(name, default).lower() in ("1", "true", "yes")

DATABASE_URL = os.getenv("DATABASE_URL", "")          # хоосон бол тохиргооны хуудаснаас хадгалсан db.json-г уншина
SETTINGS_FILE = Path(__file__).resolve().parent.parent / "db.json"
AUTH_MODE = os.getenv("AUTH_MODE", "ldap")            # ldap | local
LDAP_URL = os.getenv("LDAP_URL", "")                  # ldaps://dc.example.local
LDAP_DOMAIN = os.getenv("LDAP_DOMAIN", "")            # example.local
LDAP_CA_FILE = os.getenv("LDAP_CA_FILE") or None
COOKIE_SECURE = _bool("COOKIE_SECURE", "true")
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "8"))
AMOUNT_LIMIT = int(os.getenv("AMOUNT_LIMIT", "5000000"))                  # шууд аргын босго (журам 3.1)
COMPARISON_LIMIT = int(os.getenv("COMPARISON_LIMIT", "300000000"))        # харьцуулалтын босго; түүнээс дээш нээлттэй
SPLIT_DAYS = int(os.getenv("SPLIT_DAYS", "30"))
PRICE_TOLERANCE = float(os.getenv("PRICE_TOLERANCE", "0.15"))
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_MB", "10")) * 1024 * 1024
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "25"))
MAIL_FROM = os.getenv("MAIL_FROM", "procurement@example.local")
APP_URL = os.getenv("APP_URL", "http://localhost:8000")

# ---- Нэгдсэн платформ
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))                 # Харьцуулалтын дууссан шинжилгээ хадгалагдана
COSMOS_DIR = Path(os.getenv("COSMOS_DIR", ROOT / "cosmos" / "agent"))  # Тусгай нөхцөлийн агент (out/ архив, сан)
TENDER_MODEL = os.getenv("TENDER_MODEL", "claude-opus-4-6")
# Claude API-ийн ганц түлхүүрийн файл (app/claude.py). OneDrive, git-ийн гадна байлгана.
CLAUDE_KEY_FILE = Path(os.getenv("CLAUDE_KEY_FILE") or Path.home() / ".procurement_platform" / "claude.env")
