"""Claude API — платформын ганц түлхүүр, нэг файлд.

Харьцуулалтын шинжилгээ ба Тусгай нөхцөлийн (COSMOS) AI шалгалт хоёулаа түлхүүрээ нэг файлаас уншина:
  config.CLAUDE_KEY_FILE — анхдагч ~/.procurement_platform/claude.env (OneDrive, git-ийн гадна),
                           Docker-т /srv/data/claude.env (docker-compose.yml).
Файлыг шууд (Notepad) засаж болно, эсвэл админ «Харьцуулалт → Тохиргоо» хэсгээс оруулна: хоёулаа энэ нэг файл.
Дуудлага бүр файлыг дахин уншдаг тул засварласны дараа сервер дахин асаах шаардлагагүй.
API түлхүүрийг хэзээ ч бүтнээр нь буцаахгүй (эхний 7, сүүлийн 4 тэмдэгт л). Вэбээр хийсэн өөрчлөлтийг settings_audit-д бичнэ.
Орчны хувьсагч (ANTHROPIC_API_KEY), `ant auth login`, Claude Code CLI-г платформ ашиглахгүй.

Түлхүүр: Claude Console-ийн Developer API key (хувийн, service account, хуучин workspace key). Байгууллагын түвшний
(organization-scoped) түлхүүрт ANTHROPIC_WORKSPACE_ID хэрэгтэй: дуудлага бүр anthropic-workspace-id header-тэй явна.

  GET    /api/admin/claude          төлөв, файлын зам, загварууд, өөрчлөлтийн түүх          (admin)
  PUT    /api/admin/claude          {"api_key": "...", "workspace_id": "..."} файлд бичнэ    (admin)
  DELETE /api/admin/claude          файлаас түлхүүрийг арилгана                              (admin)
  POST   /api/admin/claude/verify   файл дахь түлхүүрээр Anthropic API-д холбогдож шалгана   (admin)
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import config, db, roles

NAME = "anthropic_api_key"
MISSING = "Claude API түлхүүр тохируулаагүй байна. Харьцуулалт → Тохиргоо хэсэгт (эсвэл түлхүүрийн файлд) оруулна уу."
INVALID = "Claude API түлхүүр буруу эсвэл хүчингүй болсон. Харьцуулалт → Тохиргоо хэсэгт шинэчилнэ үү."
NO_WORKSPACE = ("Энэ түлхүүр байгууллагын түвшнийх (organization-scoped) тул Workspace ID хэрэгтэй: Claude Console → "
                "Workspaces → ID (wrkspc_…)-г Харьцуулалт → Тохиргоо хэсэгт оруулна уу.")
BAD_WORKSPACE = ("Workspace ID буруу эсвэл энэ түлхүүрт нээлттэй биш. Claude Console → Workspaces хэсгээс ID-г шалгаад "
                 "Харьцуулалт → Тохиргоо хэсэгт засна уу.")
KEY_FORMAT = re.compile(r"sk-ant-[A-Za-z0-9_-]{20,400}")
WORKSPACE_FORMAT = re.compile(r"wrkspc_[A-Za-z0-9]{6,64}")
TEMPLATE = """\
# Худалдан авалтын платформ: Claude API-ийн ганц түлхүүр.
# Харьцуулалтын шинжилгээ ба Тусгай нөхцөлийн (COSMOS) AI шалгалт энэ файлаас уншина. Засварласны дараа сервер дахин асаах шаардлагагүй.
# Энэ файлыг хэнд ч бүү илгээ; git, OneDrive, имэйлд бүү хуул.
#
# Зөвхөн байгууллагын түвшний (organization-scoped) түлхүүрт: Claude Console → Workspaces → ID (wrkspc_...). Бусад үед хоосон.
ANTHROPIC_WORKSPACE_ID={workspace}
# Claude API түлхүүрээ доорх мөрөнд, «=»-ийн яг ард буулгана:
ANTHROPIC_API_KEY={key}
"""

router = APIRouter(prefix="/api/admin/claude")
Admin = Depends(roles.require("admin"))
_lock = threading.Lock()
_cached: tuple[tuple[str, str], anthropic.Anthropic] | None = None


class NotConfigured(RuntimeError):
    pass


# ---------------------------------------------------------------- the one file (+ database fallback for cloud)

def _db_read():
    """Database-аас Claude key уншина (cloud fallback)."""
    try:
        from . import db
        with db.conn() as con:
            row = con.execute("SELECT value FROM app_settings WHERE key='claude_api_key'").fetchone()
            k = row["value"] if row else ""
            row2 = con.execute("SELECT value FROM app_settings WHERE key='claude_workspace_id'").fetchone()
            ws = row2["value"] if row2 else ""
            return {"key": k, "workspace": ws, "error": ""}
    except Exception:
        return None

def _db_write(key: str, workspace: str):
    """Database-д Claude key бичнэ (cloud fallback)."""
    from . import db
    with db.conn() as con:
        con.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('claude_api_key', %s, now()) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()", (key,))
        con.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('claude_workspace_id', %s, now()) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=now()", (workspace,))

def read() -> dict:
    """Файлаас {"key", "workspace", "error"}. Файл алга бол database, database алга бол хоосон."""
    out = {"key": "", "workspace": "", "error": ""}
    try:
        raw = config.CLAUDE_KEY_FILE.read_bytes()
    except FileNotFoundError:
        db_result = _db_read()
        return db_result if db_result else out
    except OSError as e:
        db_result = _db_read()
        if db_result:
            return db_result
        out["error"] = f"Түлхүүрийн файлыг уншиж чадсангүй ({type(e).__name__})"
        return out
    utf16 = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    text = raw.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")
    named, loose = {}, []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if not sep:
            name, value = "", line
        name = name.strip().removeprefix("export ").strip()
        parts = value.split()
        value = parts[0].strip("\"'") if parts and not parts[0].startswith("#") else ""
        if name in ("ANTHROPIC_API_KEY", "ANTHROPIC_WORKSPACE_ID"):
            named[name] = value
        if value.startswith("sk-ant-"):
            loose.append(value)
    out["key"] = named.get("ANTHROPIC_API_KEY") or (loose[0] if loose else "")
    ws = named.get("ANTHROPIC_WORKSPACE_ID", "")
    out["workspace"] = "" if ws.startswith("sk-ant-") else ws
    if not out["key"]:
        db_result = _db_read()
        if db_result and db_result["key"]:
            return db_result
    return out


def write(key: str, workspace: str) -> None:
    path = config.CLAUDE_KEY_FILE
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(TEMPLATE.format(key=key, workspace=workspace))
            for attempt in range(5):
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05)
        finally:
            tmp.unlink(missing_ok=True)
    except (OSError, PermissionError):
        _db_write(key, workspace)


def ensure_file() -> None:
    """Файл алга бол хоосон загварыг үүсгэнэ: админ Notepad-аар нээж түлхүүрээ буулгана."""
    if not config.CLAUDE_KEY_FILE.exists():
        try:
            write("", "")
        except (OSError, PermissionError) as e:
            print("Claude түлхүүрийн файлыг үүсгэж чадсангүй (cloud дээр хэвийн):", e)


def key() -> str | None:
    return read()["key"] or None


def configured() -> bool:
    return bool(key())


def client() -> anthropic.Anthropic:
    """Файл дахь түлхүүртэй клиент. api_key-г шууд өгдөг тул SDK орчны хувьсагч, профайл хайхгүй."""
    global _cached
    s = read()
    if not s["key"]:
        raise NotConfigured(MISSING)
    sig = (s["key"], s["workspace"])
    with _lock:
        if _cached is None or _cached[0] != sig:
            headers = {"anthropic-workspace-id": s["workspace"]} if s["workspace"] else None
            _cached = (sig, anthropic.Anthropic(api_key=s["key"], default_headers=headers))
        return _cached[1]


def hint(k: str) -> str:
    return f"{k[:7]}…{k[-4:]}" if len(k) >= 20 else "…"


def check_format(k: str) -> str:
    k = k.strip()
    if k.startswith("sk-ant-admin"):
        raise HTTPException(400, "Энэ нь Admin API түлхүүр байна: Claude-ийг дуудаж чадахгүй. Claude Console → API keys "
                                 "хэсгийн Developer API түлхүүр хэрэгтэй.")
    if k.startswith(("sk-ant-oat", "sk-ant-ort")):
        raise HTTPException(400, "Энэ нь Claude Code-ийн нэвтрэлтийн токен байна. Claude Console → API keys хэсгээс "
                                 "Developer API түлхүүр үүсгэнэ үү.")
    if not KEY_FORMAT.fullmatch(k):
        raise HTTPException(400, "Түлхүүрийн хэлбэр буруу байна: sk-ant- гэж эхэлсэн, хоосон зайгүй байх ёстой.")
    return k


def check_workspace(ws: str) -> str:
    ws = ws.strip()
    if ws and not WORKSPACE_FORMAT.fullmatch(ws):
        raise HTTPException(400, "Workspace ID-ийн хэлбэр буруу: wrkspc_ гэж эхэлнэ (Claude Console → Workspaces → ID).")
    return ws


def workspace_problem() -> str:
    """API anthropic-workspace-id-ийн талаар гомдоллосон: ID дутуу эсвэл буруу."""
    return BAD_WORKSPACE if read()["workspace"] else NO_WORKSPACE


# ---------------------------------------------------------------- status, API

def models() -> list[dict]:
    """Энэ түлхүүрээр дуудагдах загварууд."""
    out = [{"use": "Харьцуулалтын шинжилгээ", "model": config.TENDER_MODEL}]
    try:
        from . import sc
        sc.cosmos()
        from cosmos_sc import ai_review
        out.append({"use": "Тусгай нөхцөл (COSMOS): AI шалгалт", "model": ai_review.MODEL})
    except Exception:          # COSMOS хавтас алга бол харьцуулалт л үлдэнэ
        pass
    return out


def status(con) -> dict:
    s = read()
    k, ws, path = s["key"], s["workspace"], config.CLAUDE_KEY_FILE
    if s["error"]:
        problem = s["error"]
    elif k and not KEY_FORMAT.fullmatch(k):
        problem = "Файл дахь түлхүүрийн хэлбэр буруу (sk-ant-… гэж эхэлнэ)"
    elif ws and not WORKSPACE_FORMAT.fullmatch(ws):
        problem = "Файл дахь Workspace ID-ийн хэлбэр буруу (wrkspc_…)"
    else:
        problem = None
    history = con.execute("""SELECT a.at, a.action, a.hint, u.full_name AS by FROM settings_audit a
                             JOIN users u ON u.id=a.changed_by WHERE a.name=%s ORDER BY a.id DESC LIMIT 10""",
                          (NAME,)).fetchall()
    return {"configured": bool(k), "hint": hint(k) if k else None, "workspace_id": ws, "problem": problem,
            "file": str(path),
            "updated_at": datetime.fromtimestamp(path.stat().st_mtime).astimezone() if path.exists() else None,
            "models": models(), "history": [dict(h, at=h["at"].astimezone()) for h in history]}


class KeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str = ""            # хоосон бол файл дахь одоогийн түлхүүр хэвээр
    workspace_id: str = ""


def _write(k: str, ws: str):
    try:
        write(k, ws)
    except OSError as e:
        raise HTTPException(500, f"Түлхүүрийн файлд бичиж чадсангүй: {config.CLAUDE_KEY_FILE} ({type(e).__name__})")


@router.get("")
def get_status(u=Admin):
    with db.conn() as con:
        return status(con)


@router.put("")
def put_key(body: KeyIn, u=Admin):
    k = check_format(body.api_key) if body.api_key.strip() else read()["key"]
    if not k:
        raise HTTPException(400, "Түлхүүр оруулна уу.")
    ws = check_workspace(body.workspace_id)
    with db.conn() as con:      # файлд бичиж чадахгүй бол аудитын мөр ч буцна
        con.execute("INSERT INTO settings_audit (name, action, hint, changed_by) VALUES (%s,'set',%s,%s)",
                    (NAME, hint(k) + (f" · {ws}" if ws else ""), u["id"]))
        _write(k, ws)
        return status(con)


@router.delete("")
def delete_key(u=Admin):
    k = read()["key"]
    with db.conn() as con:
        if k:
            con.execute("INSERT INTO settings_audit (name, action, hint, changed_by) VALUES (%s,'cleared',%s,%s)",
                        (NAME, hint(k), u["id"]))
            _write("", "")
        return status(con)


@router.post("/verify")
def verify(u=Admin):
    """Загвар бүрийг Models API-аар асууна: токен зарцуулахгүй, кредитийн үлдэгдлийг шалгахгүй."""
    try:
        c = client().with_options(timeout=20, max_retries=0)
    except NotConfigured as e:
        return {"ok": False, "detail": str(e), "models": []}

    def fail(detail):
        return {"ok": False, "detail": detail, "models": []}

    ws = read()["workspace"]
    results = []
    for m in models():
        try:
            c.models.retrieve(m["model"])
            results.append(m | {"ok": True})
        except anthropic.BadRequestError as e:
            return fail(workspace_problem() if "anthropic-workspace-id" in str(e) else "Anthropic API алдаа 400.")
        except anthropic.NotFoundError as e:
            if ws and "orkspace" in str(e):                  # «Workspace `…` not found»
                return fail(BAD_WORKSPACE)
            results.append(m | {"ok": False, "detail": "энэ түлхүүрийн байгууллагад нээлттэй биш"})
        except anthropic.AuthenticationError:
            return fail("Түлхүүр буруу, хугацаа нь дууссан эсвэл хүчингүй болсон (401).")
        except anthropic.PermissionDeniedError:
            return fail("Түлхүүрийн эзний эрх энэ workspace-д Claude дуудахыг зөвшөөрөхгүй байна (403).")
        except anthropic.APIConnectionError:
            return fail("Anthropic API-д холбогдож чадсангүй. Сүлжээ, прокси (HTTPS_PROXY), галт ханыг шалгана уу.")
        except anthropic.APIStatusError as e:
            return fail(f"Anthropic API алдаа {e.status_code}.")
    ok = all(r["ok"] for r in results)
    return {"ok": ok, "models": results,
            "detail": "Түлхүүр ажиллаж байна." if ok else "Түлхүүр зөв, гэхдээ зарим загвар нээлттэй биш."}
