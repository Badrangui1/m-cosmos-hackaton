"""Ажиллуулах: TEST_DATABASE_URL=postgresql://.../shha_test pytest
Анхаар: заасан сангийн public schema-г бүхэлд нь устгана."""
import os
from datetime import date, timedelta
from io import BytesIO

import pytest

URL = os.getenv("TEST_DATABASE_URL")
if not URL or not URL.rsplit("/", 1)[-1].endswith("_test"):
    pytest.skip("TEST_DATABASE_URL (нэр нь _test-ээр төгссөн сан) шаардлагатай", allow_module_level=True)
os.environ.update(DATABASE_URL=URL, AUTH_MODE="local", COOKIE_SECURE="false")
# Тест гэрийн хавтсанд жинхэнэ түлхүүрийн файл үүсгэхгүй
import tempfile
os.environ.setdefault("CLAUDE_KEY_FILE", os.path.join(tempfile.gettempdir(), "procurement_platform_test", "claude.env"))

import psycopg
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import db, manage
from app.main import app

PW = "test-only-password"
H = {"X-Requested-With": "shha"}
ITEMS = [{"name": "Туршилтын бараа А", "qty": "10", "price": "4000"}, {"name": "Туршилтын бараа Б", "qty": "10", "price": "7200"}]
FORM = {"purpose": "Туршилт", "supplier": "Жишээ Нийлүүлэгч ХХК", "supplier_reg": "0000000", "quote_no": "Q1",
        "valid_until": str(date.today() + timedelta(days=30)), "quote_total": "112000", "pay_terms": "Шууд",
        "delivery": str(date.today() + timedelta(days=3)), "warranty": "1 жил", "items": ITEMS}

@pytest.fixture(scope="module")
def users():
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    with TestClient(app) as base:
        with db.conn() as con:
            manage.demo(con, PW)
        out = {}
        for name in ("ajiltan", "udirdlaga", "ha", "sanhuu", "zahiral"):
            c = TestClient(app, headers=H)
            assert c.post("/api/login", json={"username": name, "password": PW}).status_code == 200
            out[name] = c
        out["anon"] = base
        yield out

def test_claude_key_one_place(users, tmp_path, monkeypatch):
    """Claude API түлхүүр нэг файлд: вэб тэр файлыг засна, гараар зассан ч шууд хэрэгжинэ, API бүтнээр нь буцаахгүй."""
    from app import claude, config
    path = tmp_path / "claude.env"
    monkeypatch.setattr(config, "CLAUDE_KEY_FILE", path)
    admin = TestClient(app, headers=H)
    assert admin.post("/api/login", json={"username": "admin", "password": PW}).status_code == 200
    key = "sk-ant-usr-" + "T" * 40 + "abcd"
    ws = "wrkspc_01AbCdEfGhJkLmNpQrStUvWx"
    assert users["ha"].put("/api/admin/claude", json={"api_key": key}).status_code == 403
    assert users["ha"].get("/api/admin/claude").status_code == 403
    s = admin.get("/api/admin/claude").json()
    assert s["configured"] is False and s["file"] == str(path)
    r = admin.put("/api/admin/claude", json={"api_key": "  " + key + "\n"})
    assert r.status_code == 200 and r.json()["hint"] == "sk-ant-…abcd"
    assert f"ANTHROPIC_API_KEY={key}\n" in path.read_text(encoding="utf-8")
    for page in (r, admin.get("/api/admin/claude"), admin.get("/api/dash/admin")):
        assert "T" * 40 not in page.text
    assert admin.get("/api/dash/admin").json()["claude"]["configured"] is True
    r = admin.put("/api/admin/claude", json={"workspace_id": ws})           # түлхүүр хэвээр, workspace нэмнэ
    assert r.json()["workspace_id"] == ws and claude.read() == {"key": key, "workspace": ws, "error": ""}
    assert claude.client().default_headers["anthropic-workspace-id"] == ws
    path.write_text(f"ANTHROPIC_API_KEY={key[:-4]}wxyz\n", encoding="utf-8")   # файлыг гараар засна
    s = admin.get("/api/admin/claude").json()
    assert (s["hint"], s["workspace_id"]) == ("sk-ant-…wxyz", "") and claude.client().api_key.endswith("wxyz")
    assert admin.delete("/api/admin/claude").json()["configured"] is False
    assert claude.key() is None
    hist = admin.get("/api/admin/claude").json()["history"]
    assert [(h["action"], h["hint"]) for h in hist] == [("cleared", "sk-ant-…wxyz"), ("set", f"sk-ant-…abcd · {ws}"),
                                                        ("set", "sk-ant-…abcd")]
    assert all(h["by"] for h in hist)
    with pytest.raises(psycopg.errors.RaiseException):
        with db.conn() as con:
            con.execute("DELETE FROM settings_audit")

def new(u, **kw):
    rid = u["ajiltan"].post("/api/requests", json=FORM | kw).json()["id"]
    for kind in ("quote", "invoice"):
        r = u["ajiltan"].post(f"/api/requests/{rid}/files/{kind}", files={"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")})
        assert r.status_code == 201
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 200
    return rid

def decide(u, who, rid, action="approve", **kw):
    version = u[who].get(f"/api/requests/{rid}").json().get("version", 0)
    return u[who].post(f"/api/requests/{rid}/decision", json={"action": action, "version": version} | kw)

def test_full_flow(users):
    u = users
    rid = new(u)
    assert decide(u, "ajiltan", rid).status_code == 403          # өөрийгөө батлахгүй
    assert decide(u, "ha", rid).status_code == 403               # шат алгасахгүй
    assert decide(u, "udirdlaga", rid).status_code == 200
    assert decide(u, "ha", rid).status_code == 200
    assert decide(u, "sanhuu", rid, budget_line="IT", budget_amount="1000").status_code == 400
    assert decide(u, "sanhuu", rid, budget_line="IT", budget_amount="500000").status_code == 200
    assert decide(u, "ha", rid).status_code == 200
    assert decide(u, "zahiral", rid).status_code == 200
    r = u["ajiltan"].get(f"/api/requests/{rid}").json()
    assert r["stage"] == "done" and len(r["history"]) == 6
    x = u["ha"].get(f"/api/requests/{rid}/sheet.xlsx")
    ws = load_workbook(BytesIO(x.content)).active
    assert any(c.value and str(c.value).startswith("=SUM(") for row in ws.iter_rows() for c in row)

def test_red_alert_blocks_and_resubmit(users):
    u = users
    # Улаан анхааруулгатай хүсэлтийг илгээж болохгүй
    d = u["ajiltan"].post("/api/requests", json=FORM | {"quote_no": "Q2", "valid_until": "2020-01-01"}).json()["id"]
    r = u["ajiltan"].post(f"/api/requests/{d}/submit")
    assert r.status_code == 400 and "хугацаа дууссан" in r.json()["detail"]
    # Илгээсний дараа хугацаа нь дуусвал батлах шатанд мөн зогсооно
    rid = new(u, quote_no="Q2")
    with db.conn() as con:
        con.execute("UPDATE requests SET valid_until='2020-01-01' WHERE id=%s", (rid,))
    assert decide(u, "udirdlaga", rid).status_code == 200
    assert decide(u, "ha", rid).status_code == 400
    assert decide(u, "ha", rid, "return").status_code == 400     # шалтгаан заавал
    assert decide(u, "ha", rid, "return", note="шинэ санал").status_code == 200
    body = FORM | {"quote_no": "Q2"}
    assert u["ajiltan"].put(f"/api/requests/{rid}", json=body).status_code == 200
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 200

def test_security(users):
    u = users
    rid = new(u, quote_no="Q3", purpose='=HYPERLINK("http://x")')
    assert u["anon"].get("/api/requests").status_code == 401
    assert u["ajiltan"].post("/api/logout", headers={"X-Requested-With": ""}).status_code == 403
    bad = u["ajiltan"].post("/api/requests", json=FORM | {"stage": "done"})
    assert bad.status_code == 422
    d = u["ajiltan"].post("/api/requests", json=FORM).json()["id"]
    assert u["ha"].get(f"/api/requests/{d}").status_code == 404  # бусдын ноорог харагдахгүй
    r = u["ajiltan"].post(f"/api/requests/{d}/files/quote", files={"file": ("a.pdf", b"<html>", "application/pdf")})
    assert r.status_code == 400
    ws = load_workbook(BytesIO(u["ha"].get(f"/api/requests/{rid}/sheet.xlsx").content)).active
    assert all(c.data_type != "f" for row in ws.iter_rows() for c in row if "HYPERLINK" in str(c.value))
    assert u["udirdlaga"].post(f"/api/requests/{rid}/decision", json={"action": "approve", "version": 1}).status_code == 409
    with pytest.raises(psycopg.errors.RaiseException), db.conn() as con:
        con.execute("DELETE FROM actions")

def test_lockout(users):
    c = TestClient(app, headers=H)
    for _ in range(5):
        assert c.post("/api/login", json={"username": "sanhuu", "password": "x"}).status_code == 401
    assert c.post("/api/login", json={"username": "sanhuu", "password": PW}).status_code == 401

@pytest.mark.parametrize("bad", [
    {"delivery": "3 хоног"}, {"valid_until": "маргааш"}, {"warranty": "нэг жил"}, {"warranty": "12"},
    {"quote_total": "112,000₮"}, {"items": [ITEMS[0] | {"unit": "ширхэг орчим"}]}, {"items": [ITEMS[0] | {"qty": "арав"}]}])
def test_typed_fields_reject_free_text(users, bad):
    assert users["ajiltan"].post("/api/requests", json=FORM | bad).status_code == 422
