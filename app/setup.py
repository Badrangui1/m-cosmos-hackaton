"""Тохиргооны хуудас: сангийн холболт оруулах, хүснэгт үүсгэх.
Зөвхөн сервер ажиллаж буй компьютерээс (localhost) нээгдэнэ. Хэрэглэгч бүртгэгдсэний дараа түгжинэ."""
import re, secrets

import psycopg
from fastapi import APIRouter, HTTPException, Request
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic import BaseModel, ConfigDict, Field

from . import config, db, manage

router = APIRouter(prefix="/api/setup")
LOCAL = ("127.0.0.1", "::1", "localhost")
TABLES = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", db.SCHEMA.read_text(encoding="utf-8"))

class Conn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1, max_length=200)
    port: int = Field(ge=1, le=65535)
    dbname: str = Field(min_length=1, max_length=63)
    schema_name: str = Field("public", pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    user: str = Field(min_length=1, max_length=63)
    password: str = Field("", max_length=200)

def is_local(request: Request):
    # DATABASE_URL өгөгдсөн (Docker, сервер) үед тохиргооны хуудас хэрэггүй тул хаалттай
    return (not config.DATABASE_URL and request.client is not None and request.client.host in LOCAL
            and request.url.hostname in LOCAL and "x-forwarded-for" not in request.headers)

def user_count():
    """Холбогдсон санд бүртгэлтэй хэрэглэгчийн тоо; холбогдоогүй бол None."""
    try:
        with db.conn() as con:
            return con.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
    except (HTTPException, psycopg.Error):
        return None

def guard(request: Request):
    if not is_local(request):
        raise HTTPException(403, "Тохиргоог зөвхөн сервер ажиллаж буй компьютерээс нээнэ")

def guard_unlocked(request: Request):
    guard(request)
    if user_count():
        raise HTTPException(403, "Тохируулга дууссан. Дахин тохируулах бол db.json файлыг устгана.")

def connect(c: Conn, dbname=None):
    fields = c.model_dump(exclude={"schema_name"}) | ({"dbname": dbname} if dbname else {})
    return psycopg.connect(make_conninfo(**fields, connect_timeout=5), autocommit=True)

def existing_tables(con, schema):
    return [r[0] for r in con.execute("SELECT tablename FROM pg_tables WHERE schemaname=%s", (schema,))]

def fail(e):
    raise HTTPException(400, "Холбогдож чадсангүй: " + str(e).strip()[:400])

@router.get("")
def status(request: Request):
    guard(request)
    users = user_count()
    if users:
        return {"locked": True}
    s = db.saved() or {}
    return {"locked": False, "ready": db.ready(), "local_auth": config.AUTH_MODE == "local",
            "saved": {k: s[k] for k in ("host", "port", "dbname", "schema_name", "user") if k in s}}

@router.post("/test")
def test(c: Conn, request: Request):
    guard_unlocked(request)
    try:
        with connect(c) as con:
            found = existing_tables(con, c.schema_name)
    except psycopg.OperationalError as e:
        # сан өөрөө байхгүй ч сервер, нууц үг зөв эсэхийг шалгана
        try:
            with connect(c, "postgres") as con:
                if not con.execute("SELECT 1 FROM pg_database WHERE datname=%s", (c.dbname,)).fetchone():
                    return {"message": f"Сервертэй холбогдлоо. «{c.dbname}» сан алга, «Хүснэгт үүсгэх» дарахад үүсгэнэ."}
        except psycopg.Error:
            pass
        fail(e)
    have = sum(t in found for t in TABLES)
    return {"message": f"Холболт амжилттай. «{c.schema_name}» schema дахь системийн хүснэгт: {have}/{len(TABLES)}."}

@router.post("/create")
def create(c: Conn, request: Request):
    guard_unlocked(request)
    if c.schema_name.startswith("pg_"):
        raise HTTPException(400, "pg_ гэж эхэлсэн schema нэр ашиглахгүй")
    try:
        try:
            con = connect(c)
        except psycopg.OperationalError as first:
            try:
                with connect(c, "postgres") as admin:
                    admin.execute(sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0").format(sql.Identifier(c.dbname)))
            except psycopg.Error:
                fail(first)
            con = connect(c)
        with con:
            found = set(existing_tables(con, c.schema_name))
        if found & set(TABLES) and "approval_matrix" not in found:
            raise HTTPException(400, "Энэ санд ижил нэртэй өөр хүснэгт байна. Хоосон сан ашиглана уу.")
        old = db.saved()
        db.save(c.model_dump())
        try:
            db.init()
        except Exception:
            db.save(old) if old else config.SETTINGS_FILE.unlink()
            raise
    except psycopg.Error as e:
        fail(e)
    with db.conn() as con:
        rows = con.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema() ORDER BY 1").fetchall()
    return {"tables": [r["tablename"] for r in rows if r["tablename"] in TABLES], "users": user_count()}

@router.post("/demo")
def demo(request: Request):
    guard_unlocked(request)
    if config.AUTH_MODE != "local":
        raise HTTPException(400, "Туршилтын хэрэглэгчийг зөвхөн AUTH_MODE=local үед үүсгэнэ")
    password = secrets.token_urlsafe(9)
    with db.conn() as con:
        manage.demo(con, password)
    return {"password": password}
