r"""Windows дээр нэг товшилтоор асаах:  start.bat  →  python -m app.local [--no-browser | manage ...]

Юу ч тохируулах шаардлагагүй, бүгдийг өөрөө бэлдэнэ:
  1. Python сангууд: requirements.txt өөрчлөгдсөн үед л суулгана (+ pgserver: PostgreSQL 16-ийн бэлэн программ).
  2. PostgreSQL: суулгахгүй. Анх удаа сан, нууц үгийг өөрөө үүсгэнэ, дараа нь зүгээр асаана (127.0.0.1:55432).
  3. Сан хоосон бол туршилтын хэрэглэгчид (manage.demo), нууц үг нь demo_login.txt-д.
  4. Вэб сервер http://127.0.0.1:8000 (зөвхөн энэ компьютерээс), хөтөч нээгдэж, Claude API-г шалгана.
Цонхыг хаах эсвэл Ctrl+C: вэб сервер, PostgreSQL хоёулаа зогсоно.

Бүх зүйл нэг хавтсанд, OneDrive ба git-ийн гадна (зөвхөн тухайн Windows хэрэглэгч нээнэ):
  %USERPROFILE%\.procurement_platform\
    claude.env       Claude API түлхүүр (app/claude.py)
    pgdata\          өгөгдлийн сан                 local.json       сангийн нууц үг
    venv\            Python орчин (start.bat)      demo_login.txt   туршилтын нэвтрэх нэр, нууц үг
    server.log, postgres.log                       бүртгэл
  start.bat manage add-user ...   =   python -m app.manage ... энэ сан дээр.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("PLATFORM_HOME") or Path.home() / ".procurement_platform")
PGDATA = HOME / "pgdata"
SECRETS = HOME / "local.json"
LOGIN = HOME / "demo_login.txt"
PG_PORT = int(os.environ.get("PLATFORM_PG_PORT") or 55432)
WEB_PORT = int(os.environ.get("PLATFORM_PORT") or 8000)
URL = f"http://127.0.0.1:{WEB_PORT}"
PGSERVER = "pgserver==0.1.4"                 # PostgreSQL 16.2-ийн Windows программ (pip багц)
TITLE = "Худалдан авалтын платформ"
USERS = "ajiltan, udirdlaga, ha, sanhuu, zahiral, admin"


class Stop(Exception):
    """Хэрэглэгчид ойлгомжтой мессежээр зогсоно (traceback-гүй)."""


def say(text: str = "") -> None:
    print(text, flush=True)


def listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def is_platform() -> bool:
    """Тэр порт дээр энэ платформ өөрөө ажиллаж байна уу."""
    try:
        with urllib.request.urlopen(URL + "/", timeout=3) as r:
            return TITLE in r.read(50_000).decode("utf-8", "replace")
    except Exception:
        return False


def write_private(path: Path, text: str) -> None:
    """Хэрэглэгчийн хавтсанд: Windows-д зөвхөн тухайн хэрэглэгч (ба админ) уншина."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def console() -> None:
    for s in (sys.stdout, sys.stderr):
        if s and not s.isatty():                       # файл руу чиглүүлсэн (бүртгэл): кирилл үсэг эвдрэхгүй
            s.reconfigure(encoding="utf-8", errors="replace")
    if os.name == "nt" and sys.stdin and sys.stdin.isatty():
        import ctypes
        k = ctypes.windll.kernel32
        k.SetConsoleTitleW(TITLE)
        h, mode = k.GetStdHandle(-10), ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):    # Quick Edit-ийг унтраана: цонхонд товшиход сервер гацахгүй
            k.SetConsoleMode(h, (mode.value & ~0x0040) | 0x0080)


# ---------------------------------------------------------------- 1. Python сангууд

def ensure_packages() -> None:
    req = ROOT / "requirements.txt"
    want = hashlib.sha256(req.read_bytes() + PGSERVER.encode()).hexdigest()
    mark = Path(sys.prefix) / "platform-packages.sha256"
    if mark.exists() and mark.read_text().strip() == want:
        return
    say("Python сангуудыг суулгаж байна (анх удаа хэдэн минут болно)...")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(req), PGSERVER],
                       env=dict(os.environ, PYTHONUTF8="1"))         # requirements.txt-ийн кирилл тайлбар
    if r.returncode:
        raise Stop("Сан суулгаж чадсангүй. Интернэт холболтоо шалгаад дахин асаана уу.")
    mark.write_text(want)


# ---------------------------------------------------------------- 2. PostgreSQL

def pg_tool(name: str) -> str:
    spec = importlib.util.find_spec("pgserver")
    if not spec or not spec.submodule_search_locations:
        raise Stop("PostgreSQL-ийн программ (pgserver) олдсонгүй.")
    return str(Path(next(iter(spec.submodule_search_locations))) / "pginstall" / "bin" / f"{name}.exe")


def pg_ctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([pg_tool("pg_ctl"), "-D", str(PGDATA), *args], capture_output=True,
                          encoding="utf-8", errors="replace")


def pg_running() -> bool:
    return pg_ctl("status").returncode == 0


def pg_secrets() -> dict:
    """Сангийн нууц үг. Анх удаа: шинэ нууц үгтэй сан үүсгэнэ."""
    if (PGDATA / "PG_VERSION").exists():
        try:
            return json.loads(SECRETS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Stop(f"Сангийн нууц үгийн файл алга эсвэл эвдэрсэн: {SECRETS}") from None
    say("Өгөгдлийн санг анх удаа үүсгэж байна...")
    s = {"superuser_password": secrets.token_urlsafe(18), "app_password": secrets.token_urlsafe(18)}
    write_private(SECRETS, json.dumps(s, indent=2))     # эхлээд нууц үгийг хадгална, дараа нь сан
    pw = HOME / "initdb.pw"
    write_private(pw, s["superuser_password"])
    try:
        r = subprocess.run([pg_tool("initdb"), "-D", str(PGDATA), "-U", "postgres", "--pwfile", str(pw),
                            "-A", "scram-sha-256", "-E", "UTF8", "--no-locale"],
                           capture_output=True, encoding="utf-8", errors="replace")
    finally:
        pw.unlink(missing_ok=True)
    if r.returncode:
        raise Stop("Өгөгдлийн сан үүсгэж чадсангүй:\n" + (r.stderr or r.stdout)[-1500:])
    return s


def pg_start() -> bool:
    """PostgreSQL-ийг асаана. Өмнөх асаалтаас ажиллаж байвал түүнийгээ ашиглана (False)."""
    if pg_running():
        return False
    if listening(PG_PORT):
        raise Stop(f"{PG_PORT} портыг өөр программ эзэлсэн байна. Түүнийг хаагаад дахин асаана уу.")
    log = HOME / "postgres.log"
    if log.exists() and log.stat().st_size > 5_000_000:
        log.replace(HOME / "postgres.old.log")
    # postgres энэ гаралтыг өвлөнө: pipe биш файл (pipe бол postgres зогсох хүртэл хүлээж гацна)
    with open(HOME / "pg_ctl.log", "ab") as out:
        r = subprocess.run([pg_tool("pg_ctl"), "-D", str(PGDATA), "-l", str(log), "-w", "-t", "60",
                            "-o", f"-p {PG_PORT} -c listen_addresses=127.0.0.1", "start"],
                           stdin=subprocess.DEVNULL, stdout=out, stderr=out)
    if r.returncode:
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:] if log.exists() else []
        raise Stop("PostgreSQL асахгүй байна:\n" + "\n".join(tail))
    return True


def pg_stop() -> None:
    if pg_running():
        pg_ctl("stop", "-m", "fast", "-w", "-t", "60")


def ensure_database(s: dict) -> None:
    import psycopg
    from psycopg import sql
    try:
        con = psycopg.connect(host="127.0.0.1", port=PG_PORT, user="postgres", password=s["superuser_password"],
                              dbname="postgres", autocommit=True, connect_timeout=10)
    except psycopg.OperationalError as e:
        raise Stop(f"Өгөгдлийн сантай холбогдож чадсангүй: {e}") from None
    with con:
        if not con.execute("SELECT 1 FROM pg_roles WHERE rolname='platform'").fetchone():
            con.execute(sql.SQL("CREATE ROLE platform LOGIN PASSWORD {}").format(sql.Literal(s["app_password"])))
        if not con.execute("SELECT 1 FROM pg_database WHERE datname='procurement'").fetchone():
            con.execute("CREATE DATABASE procurement OWNER platform")


def use_database(s: dict) -> None:
    os.environ["DATABASE_URL"] = (f"postgresql://platform:{quote(s['app_password'], safe='')}"
                                  f"@127.0.0.1:{PG_PORT}/procurement")
    os.environ.setdefault("AUTH_MODE", "local")
    os.environ.setdefault("COOKIE_SECURE", "false")
    os.environ.setdefault("CLAUDE_KEY_FILE", str(HOME / "claude.env"))


# ---------------------------------------------------------------- 3. хэрэглэгчид, 4. вэб сервер

def ensure_users() -> str | None:
    """Сан хоосон бол туршилтын хэрэглэгчид үүсгээд шинэ нууц үгийг буцаана."""
    from app import config, db, manage
    db.init()                                          # хүснэгтүүдийг (байхгүй бол) үүсгэнэ
    try:
        with db.conn() as con:
            if config.AUTH_MODE != "local" or con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                return None
            pw = secrets.token_urlsafe(9)
            manage.demo(con, pw)
    finally:
        db.close()
    write_private(LOGIN, f"{TITLE}: туршилтын хэрэглэгчид\nХаяг: {URL}\nНэвтрэх нэр: {USERS}\nНууц үг (бүгд): {pw}\n")
    return pw


def preload_cosmos() -> None:
    from app import sc
    try:
        sc.cosmos()
    except Exception as e:
        say(f"Анхааруулга: Тусгай нөхцөлийн (COSMOS) агентыг ачаалж чадсангүй: {getattr(e, 'detail', e)}")


def log_config() -> dict:
    """Цонхонд зөвхөн анхааруулга, алдаа; бүх хүсэлт server.log-д."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": "plain", "level": "WARNING",
                        "stream": "ext://sys.stderr"},
            "file": {"class": "logging.handlers.RotatingFileHandler", "formatter": "plain", "level": "INFO",
                     "filename": str(HOME / "server.log"), "maxBytes": 2_000_000, "backupCount": 2,
                     "encoding": "utf-8"},
        },
        "loggers": {
            "uvicorn": {"handlers": ["console", "file"], "level": "INFO", "propagate": False},
            "uvicorn.access": {"handlers": ["file"], "level": "INFO", "propagate": False},
        },
        "root": {"handlers": ["console", "file"], "level": "WARNING"},
    }


def announce(open_browser: bool, new_password: str | None) -> None:
    deadline = time.monotonic() + 60
    while not listening(WEB_PORT):
        if time.monotonic() > deadline:
            return
        time.sleep(0.3)
    from app import claude, config
    line = "=" * 72
    say(line)
    say(f" {TITLE} ажиллаж байна:  {URL}")
    if new_password:
        say(f" Туршилтын хэрэглэгчид: {USERS}")
        say(f" Нууц үг (бүгд): {new_password}    (мөн {LOGIN})")
    elif LOGIN.exists():
        say(f" Туршилтын нэвтрэх нэр, нууц үг: {LOGIN}")
    say(" Зогсоох: энэ цонхыг хаана (эсвэл Ctrl+C).")
    say(line)
    if open_browser:
        webbrowser.open(URL + "/?v=4")   # шинэ хаяг: хөтөч хуучин хуудсаа гаргахгүй
    try:
        say(f" Claude API (харьцуулалтын шинжилгээ, COSMOS-ийн AI шалгалт): {claude.verify(None)['detail']}")
    except Exception as e:
        say(f" Claude API-г шалгаж чадсангүй ({type(e).__name__}).")
    if not claude.configured():
        say(f"   Түлхүүрээ энэ файлд бичнэ: {config.CLAUDE_KEY_FILE}")


def serve(open_browser: bool, new_password: str | None) -> None:
    import uvicorn
    threading.Thread(target=announce, args=(open_browser, new_password), daemon=True).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=WEB_PORT, log_config=log_config())


# ---------------------------------------------------------------- main

def main(argv: list[str]) -> int:
    console()
    if sys.prefix == sys.base_prefix:
        raise Stop("start.bat-аар асаана уу: тэр нь Python орчныг бэлдэнэ.")
    HOME.mkdir(parents=True, exist_ok=True)
    manage_args = argv[1:] if argv[:1] == ["manage"] else None
    open_browser = "--no-browser" not in argv
    if manage_args is None and listening(WEB_PORT):
        if not is_platform():
            raise Stop(f"{WEB_PORT} портыг өөр программ эзэлсэн байна. Түүнийг хаагаад дахин асаана уу.")
        say(f"{TITLE} аль хэдийн ажиллаж байна: {URL}")
        if open_browser:
            webbrowser.open(URL + "/?v=4")   # шинэ хаяг: хөтөч хуучин хуудсаа гаргахгүй
        return 0
    ensure_packages()
    s = pg_secrets()
    started = pg_start()
    try:
        ensure_database(s)
        use_database(s)
        if manage_args is not None:
            from app import manage
            sys.argv = ["start.bat manage", *manage_args]
            manage.main()
            return 0
        password = ensure_users()
        preload_cosmos()
        serve(open_browser, password)
        return 0
    finally:
        if manage_args is None or started:             # вэб сервер зогсвол сан ч зогсоно
            pg_stop()


def run() -> int:
    try:
        return main(sys.argv[1:])
    except Stop as e:
        say(f"\n{e}")
    except KeyboardInterrupt:
        return 0
    except Exception:
        traceback.print_exc()
        say(f"\nАлдаа гарлаа. Дэлгэрэнгүй: {HOME / 'server.log'}, {HOME / 'postgres.log'}")
    return 1


if __name__ == "__main__":
    sys.exit(run())
