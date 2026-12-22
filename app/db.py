"""Өгөгдлийн сангийн холболт. DATABASE_URL орчны хувьсагч, эсвэл тохиргооны хуудаснаас хадгалсан db.json."""
import json, os, re
from pathlib import Path
from fastapi import HTTPException
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from . import config

SCHEMA = Path(__file__).parent / "schema.sql"
SCHEMA_NAME = r"^(?!pg_)[a-z_][a-z0-9_]{0,62}$"     # жижиг латин үсэг, тоо, доогуур зураас
pool = None

def saved():
    """db.json доторх холболтын мэдээлэл, байхгүй бол None."""
    try:
        return json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

def save(fields: dict):
    config.SETTINGS_FILE.write_text(json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(config.SETTINGS_FILE, 0o600)

def url():
    if config.DATABASE_URL:
        return config.DATABASE_URL
    s = saved()
    if not s:
        return None
    s = dict(s)
    name = schema_name(s.pop("schema_name", "public"))
    return make_conninfo(**s, connect_timeout=5, options=f"-c search_path={name}")

def schema_name(name):
    if not re.match(SCHEMA_NAME, name):
        raise ValueError("Schema нэр буруу")
    return name

def init():
    """Холбогдоод хүснэгтүүдийг (байхгүй бол) үүсгэнэ."""
    global pool
    close()
    p = ConnectionPool(url(), kwargs={"row_factory": dict_row}, open=False, max_size=10)
    try:
        p.open(wait=True, timeout=10)
        with p.connection() as con:
            con.execute("SELECT pg_advisory_xact_lock(727001)")
            if not config.DATABASE_URL:
                name = schema_name(saved().get("schema_name", "public"))
                # байгаа schema-д санд CREATE эрх шаардахгүйн тулд эхлээд шалгана
                if not con.execute("SELECT 1 FROM pg_namespace WHERE nspname=%s", (name,)).fetchone():
                    con.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
            con.execute(SCHEMA.read_text(encoding="utf-8"))
    except Exception:
        p.close()
        raise
    pool = p

def ready():
    return pool is not None

def close():
    global pool
    if pool:
        pool.close()
    pool = None

def conn():
    """Нэг хүсэлт = нэг transaction. Алдаа гарвал бүгд буцна."""
    if not pool:
        try:
            if not url():
                raise ValueError
            init()
        except Exception:
            raise HTTPException(503, "Өгөгдлийн сантай холбогдоогүй байна")
    return pool.connection()
