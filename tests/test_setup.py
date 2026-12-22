"""Тохиргооны хуудас: localhost-оос холболт оруулж, сан, хүснэгт үүсгээд түгжигдэнэ."""
import os
import pytest

URL = os.getenv("TEST_DATABASE_URL")
if not URL or not URL.rsplit("/", 1)[-1].endswith("_test"):
    pytest.skip("TEST_DATABASE_URL шаардлагатай (CREATEDB эрхтэй хэрэглэгч)", allow_module_level=True)
import tempfile
# Тест гэрийн хавтсанд жинхэнэ түлхүүрийн файл үүсгэхгүй
os.environ.setdefault("CLAUDE_KEY_FILE", os.path.join(tempfile.gettempdir(), "procurement_platform_test", "claude.env"))

import psycopg
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from app import config, db
from app.main import app

H = {"X-Requested-With": "shha"}
NAME = "shha_setup_test"
P = conninfo_to_dict(URL)
FORM = {"host": P["host"], "port": int(P.get("port", 5432)), "dbname": NAME, "user": P["user"], "password": P["password"]}

def client(host="127.0.0.1", base="http://localhost"):
    return TestClient(app, base_url=base, client=(host, 5000), headers=H)

@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", "")
    monkeypatch.setattr(config, "AUTH_MODE", "local")
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "db.json")
    def drop():
        db.close()
        with psycopg.connect(URL, autocommit=True) as c:
            c.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
    drop(); yield; drop()

@pytest.mark.parametrize("schema", ["public", "shha_app"])
def test_setup_flow(fresh, schema):
    FORM = globals()["FORM"] | {"schema_name": schema}
    with client() as c:
        assert c.post("/api/setup/create", json=FORM | {"schema_name": "a;drop"}).status_code == 422
        assert c.get("/", follow_redirects=False).headers["location"] == "/setup.html"
        assert c.post("/api/setup/test", json=FORM | {"password": "wrong"}).status_code == 400
        assert c.post("/api/setup/create", json=FORM | {"password": "wrong"}).status_code == 400
        assert not config.SETTINGS_FILE.exists()
        assert "үүсгэнэ" in c.post("/api/setup/test", json=FORM).json()["message"]
        r = c.post("/api/setup/create", json=FORM).json()
        assert "requests" in r["tables"] and r["users"] == 0
        pw = c.post("/api/setup/demo", json={}).json()["password"]
        assert c.post("/api/login", json={"username": "ajiltan", "password": pw}).status_code == 200
        with psycopg.connect(URL.rsplit("/", 1)[0] + "/" + NAME) as raw:
            found = raw.execute("SELECT DISTINCT schemaname FROM pg_tables WHERE tablename IN ('users','requests','actions')").fetchall()
            assert found == [(schema,)]
        # хэрэглэгчтэй болмогц түгжинэ
        assert c.get("/api/setup").json() == {"locked": True}
        assert c.post("/api/setup/create", json=FORM).status_code == 403
        assert c.post("/api/setup/demo", json={}).status_code == 403
        assert c.get("/", follow_redirects=False).status_code == 200

@pytest.mark.parametrize("kw", [{"host": "10.0.0.5"}, {"base": "http://evil.example"}])
def test_setup_is_local_only(fresh, kw):
    with client(**kw) as c:
        assert c.get("/api/setup").status_code == 403
        assert c.post("/api/setup/create", json=FORM).status_code == 403
