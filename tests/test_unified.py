"""Нэгдсэн урсгал: маягт → төрөл → шалгалт, шийдвэрийн хуудас → эрхээр батлах → түгжих → шийдвэрийн сан.

Ажиллуулах: TEST_DATABASE_URL=postgresql://.../shha_test pytest tests/test_unified.py
Анхаар: заасан сангийн public schema-г бүхэлд нь устгана."""
import hashlib
import os
import tempfile
from datetime import date, timedelta
from unittest import mock
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest

URL = os.getenv("TEST_DATABASE_URL")
if not URL or not URL.rsplit("/", 1)[-1].endswith("_test"):
    pytest.skip("TEST_DATABASE_URL (нэр нь _test-ээр төгссөн сан) шаардлагатай", allow_module_level=True)
os.environ.update(DATABASE_URL=URL, AUTH_MODE="local", COOKIE_SECURE="false")
os.environ.setdefault("CLAUDE_KEY_FILE", os.path.join(tempfile.gettempdir(), "procurement_platform_test", "claude.env"))

import psycopg
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import bank, db, kinds, manage
from app.main import app

PW = "test-only-password"
H = {"X-Requested-With": "shha"}
PDF = b"%PDF-1.4 x"
MOCK = Path(__file__).resolve().parent.parent / "cosmos" / "mock_cases" / "Тусгай нөхцөл"
soon = lambda n: str(date.today() + timedelta(days=n))
BASE = {"purpose": "Оффисын хэрэглээ", "supplier": "Жишээ ХХК", "supplier_reg": "1234567", "valid_until": soon(30),
        "pay_terms": "Хүлээн авснаас хойш 10 хоногт", "delivery": soon(10), "warranty": "1 жил",
        "items": [{"name": "Ширээ", "qty": "10", "price": "100000"}]}


@pytest.fixture(scope="module")
def u():
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    with TestClient(app):
        with db.conn() as con:
            manage.demo(con, PW)
        out = {}
        for name in ("ajiltan", "udirdlaga", "ha", "sanhuu", "zahiral", "admin"):
            out[name] = TestClient(app, headers=H)
            assert out[name].post("/api/login", json={"username": name, "password": PW}).status_code == 200
        yield out


def create(u, files=(), who="ajiltan", **kw):
    r = u[who].post("/api/requests", json=BASE | kw)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    for kind, name, data in files:
        r = u[who].post(f"/api/requests/{rid}/files/{kind}", files={"file": (name, data, "application/pdf")})
        assert r.status_code == 201, r.text
    return rid


def get(u, rid, who="ajiltan"):
    return u[who].get(f"/api/requests/{rid}").json()


def decide(u, who, rid, action="approve", **kw):
    return u[who].post(f"/api/requests/{rid}/decision",
                       json={"action": action, "version": get(u, rid, who).get("version", 0), "note": "шалгасан"} | kw)


def approve_all_from(u, rid, people):
    for who in people:
        r = decide(u, who, rid, **({"budget_line": "Төсөв", "budget_amount": "999999999"} if who == "sanhuu" else {}))
        assert r.status_code == 200, (who, r.text)
    assert get(u, rid, "admin")["stage"] == "done"


def approve_all(u, rid):
    approve_all_from(u, rid, ("udirdlaga", "ha", "sanhuu", "ha", "zahiral"))


def titles(r, level):
    return [a["title"] for a in r["alerts"] if a["level"] == level]


DIRECT_FILES = (("quote", "q.pdf", PDF), ("invoice", "i.pdf", PDF))
OFFERS = [{"supplier": "А ХХК", "price": "8000000", "days": 10, "score": "80"},
          {"supplier": "Б ХХК", "price": "9000000", "days": 5, "score": "90"},
          {"supplier": "В ХХК", "price": "10000000", "days": 20, "score": "60"}]


@pytest.mark.parametrize("purpose,names,total,kind,cond", [
    ("Оффисын сандал", ["сандал"], 5_000_000, "direct", None),
    ("Оффисын сандал", ["сандал"], 5_000_001, "comparison", None),
    ("Оффисын сандал", ["сандал"], 300_000_000, "comparison", None),
    ("Оффисын сандал", ["сандал"], 300_000_001, "tender", None),
    ("UPS яаралтай солих", ["UPS"], 60_000_000, "special", 1),
    ("Монголд цорын ганц нийлүүлэгч", ["сервер"], 60_000_000, "special", 2),
    ("ATM-ийн засвар", ["Сэлбэг хэрэгсэл"], 13_000_000, "special", 3),
    ("Лицензийг сунгах", ["core banking"], 400_000_000, "special", 4),
    ("Тосолгооны материал", ["тос"], 6_000_000, "comparison", None),      # "осол" гэж андуурахгүй
    ("Сэлбэг", ["хор"], 1_000_000, "direct", None)])
def test_suggest(purpose, names, total, kind, cond):
    s = kinds.suggest(purpose, names, Decimal(total))
    assert (s["kind"], s["condition_no"]) == (kind, cond) and s["reasons"]


def test_split_purchase_is_summed():
    assert kinds.suggest("Цаас", ["цаас"], Decimal(3_000_000), Decimal(4_000_000))["kind"] == "comparison"


def test_direct_to_bank_and_locked(u):
    rid = create(u, DIRECT_FILES)                       # төрөл өгөөгүй: систем таамаглана
    r = get(u, rid)
    assert r["kind"] is None and r["effective_kind"] == "direct" and not titles(r, "red")
    assert u["ajiltan"].get("/api/decisions").json() == []
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 200
    r = get(u, rid)
    assert r["kind"] == "direct" and "3.3.3" in r["justification"]
    assert u["ajiltan"].put(f"/api/requests/{rid}", json=BASE).status_code == 403      # батлах явцад ч засахгүй
    approve_all(u, rid)

    r = get(u, rid)
    assert r["decision"]["intact"] and r["decision"]["outcome"] == "approved" and not r["can_act"]
    # 1) API-аар засах боломжгүй
    assert u["ajiltan"].put(f"/api/requests/{rid}", json=BASE).status_code == 403
    assert u["ajiltan"].post(f"/api/requests/{rid}/files/quote", files={"file": ("a.pdf", PDF, "application/pdf")}).status_code == 403
    assert u["ajiltan"].delete(f"/api/requests/{rid}/files/{r['files'][0]['id']}").status_code == 403
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 403
    assert decide(u, "ajiltan", rid, "cancel").status_code == 403
    # 2) SQL-ээр ч боломжгүй
    for q in ("UPDATE requests SET purpose='x' WHERE id=%s", "UPDATE requests SET stage='draft' WHERE id=%s", "DELETE FROM requests WHERE id=%s",
              "UPDATE request_items SET price=1 WHERE request_id=%s", "DELETE FROM request_items WHERE request_id=%s",
              "INSERT INTO request_items (request_id,line,name,qty,price) VALUES (%s,9,'x',1,1)",
              "UPDATE attachments SET is_current=FALSE WHERE request_id=%s", "UPDATE request_approvers SET approved_at=NULL WHERE request_id=%s",
              "UPDATE decisions SET total=1 WHERE request_id=%s", "DELETE FROM decisions WHERE request_id=%s"):
        with pytest.raises(psycopg.errors.RaiseException), db.conn() as con:
            con.execute(q, (rid,))
    # 3) Санд бүгд бий; татсан хуудас нь хадгалсан хуудас мөн
    with db.conn() as con:
        d = con.execute("SELECT * FROM decisions WHERE request_id=%s", (rid,)).fetchone()
    s = d["snapshot"]
    assert s["request"]["purpose"] == BASE["purpose"] and s["items"][0]["name"] == "Ширээ" and s["checks"]
    assert [h["action"] for h in s["history"]] == ["submit"] + ["approve"] * 5 and len(s["files"]) == 2
    x = u["zahiral"].get(f"/api/requests/{rid}/sheet.xlsx").content
    assert hashlib.sha256(x).hexdigest() == d["sheet_sha256"]
    text = " ".join(str(c.value) for row in load_workbook(BytesIO(x)).active.iter_rows() for c in row if c.value)
    assert "ШУУД" in text and "Туршилтын захирал" in text and "НООРОГ" not in text
    assert [x["no"] for x in u["ajiltan"].get("/api/decisions").json()] == [r["no"]]
    db.init()                                           # дахин асаахад schema.sql түгжигдсэн мөр дээр унахгүй
    assert get(u, rid)["stage"] == "done"


def test_tampering_is_detected(u):
    rid = next(x["id"] for x in u["ajiltan"].get("/api/decisions").json())
    with psycopg.connect(URL) as con:                   # trigger-ийг санаатай унтраасан DBA
        con.row_factory = psycopg.rows.dict_row
        con.execute("SET session_replication_role = replica")
        con.execute("UPDATE attachments SET data='%%PDF-changed' WHERE request_id=%s", (rid,))
        assert bank.status(con, rid)["intact"] is False
        con.rollback()


def test_checks_stop_submission(u):
    rid = create(u)
    r = u["ajiltan"].post(f"/api/requests/{rid}/submit")
    assert r.status_code == 400 and "Нэхэмжлэх хавсаргаагүй" in r.json()["detail"]
    # дүн 5 саяас дээш хэрнээ шууд гэж сонгосон
    rid = create(u, DIRECT_FILES, kind="direct", items=[{"name": "Ширээ", "qty": "1", "price": "6000000"}])
    red = titles(get(u, rid), "red")
    assert any("хэтэрсэн" in t for t in red) and any("үндэслэлээ бичээгүй" in t for t in red)
    # ноорогт нийлүүлэгч хоосон байж болно, илгээж болохгүй
    rid = create(u, DIRECT_FILES, supplier="", pay_terms="")
    assert {"Нийлүүлэгч бөглөөгүй", "Төлбөрийн нөхцөл бөглөөгүй"} <= set(titles(get(u, rid), "red"))


def test_conflict_of_interest_is_hidden_from_requester(u):
    with db.conn() as con:
        con.execute("INSERT INTO conflicts SELECT id,'Хамаатан ХХК' FROM users WHERE username='ajiltan'")
    rid = create(u, DIRECT_FILES, supplier="Хамаатан ХХК")
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 200
    assert not any("зөрчил" in a["title"] for a in get(u, rid)["alerts"])
    assert decide(u, "udirdlaga", rid).status_code == 200
    assert any("зөрчил" in a["title"] for a in get(u, rid, "ha")["alerts"])
    assert not any("зөрчил" in a["title"] for a in get(u, rid)["alerts"])
    assert decide(u, "ha", rid).status_code == 400


def test_comparison(u):
    items = [{"name": "Сандал", "qty": "1", "price": "8000000"}]
    files = [("offer", f"{n}.pdf", PDF + n.encode()) for n in "abc"]
    rid = create(u, files, who="admin", supplier="", items=items, offers=OFFERS[:1])
    red = titles(get(u, rid, "admin"), "red")
    assert any("санал дутуу (1)" in t for t in red) and "Шалгарсан нийлүүлэгч сонгоогүй" in red
    rid = create(u, files[:2], who="admin", supplier="А ХХК", items=items, offers=OFFERS[:2])
    assert "2 саналын үндэслэлийг нотлоогүй" in titles(get(u, rid, "admin"), "red")
    rid = create(u, files, who="admin", supplier="А ХХК", items=items, offers=OFFERS)
    r = get(u, rid, "admin")
    assert r["effective_kind"] == "comparison" and len(r["files"]) == 3 and not titles(r, "red")
    # 45*8/8 + 10*5/10 + 45*.8 = 86.0;  45*8/9 + 10 + 45*.9 = 90.5;  45*8/10 + 10*5/20 + 45*.6 = 65.5
    assert [o["total_score"] for o in r["offers"]] == [86.0, 90.5, 65.5]
    assert "Хамгийн өндөр оноотой саналыг сонгоогүй" in titles(r, "amber")
    assert u["admin"].post(f"/api/requests/{rid}/submit").status_code == 200
    assert decide(u, "udirdlaga", rid).status_code == 200
    assert decide(u, "ha", rid, note="").status_code == 400        # шар анхааруулгад тайлбар заавал
    with db.conn() as con:
        con.execute("UPDATE requests SET stage='returned' WHERE id=%s", (rid,))
    r = get(u, rid, "admin")
    assert u["admin"].delete(f"/api/requests/{rid}/files/{r['files'][0]['id']}").status_code == 200
    assert any("Саналын файл дутуу (2/3)" in t for t in titles(get(u, rid, "admin"), "red"))
    wrong = BASE | {"supplier": "Б ХХК", "items": items, "offers": OFFERS}
    assert u["admin"].put(f"/api/requests/{rid}", json=wrong).status_code == 200
    assert "Шалгарсан саналын үнэ барааны нийлбэрээс зөрсөн" in titles(get(u, rid, "admin"), "red")


def test_comparison_and_tender_reach_the_bank(u):
    for kind, price, files in (("comparison", "8000000", [("offer", f"{n}.pdf", PDF) for n in "abc"]),
                               ("tender", "400000000", [("committee", "t.pdf", PDF), ("report", "r.pdf", PDF)])):
        offers = [OFFERS[0] | {"price": price, "score": "95"}, *[o | {"price": "450000000"} for o in OFFERS[1:]]]
        rid = create(u, files, who="admin", supplier="А ХХК", portal=True, offers=offers, items=[{"name": "Тавилга", "qty": "1", "price": price}])
        r = get(u, rid, "admin")
        assert r["effective_kind"] == kind and not titles(r, "red"), titles(r, "red")
        assert u["admin"].post(f"/api/requests/{rid}/submit").status_code == 200
        approve_all(u, rid)
        x = u["admin"].get(f"/api/requests/{rid}/sheet.xlsx").content
        text = " ".join(str(c.value) for row in load_workbook(BytesIO(x)).active.iter_rows() for c in row if c.value)
        assert "А ХХК (ШАЛГАРСАН)" in text and ("ТЕНДЕР" if kind == "tender" else "ХАРЬЦУУЛАЛТ") in text
    assert {"direct", "comparison", "tender"} <= {d["kind"] for d in u["admin"].get("/api/decisions").json()}


def test_comparison_is_admin_only(u):
    items = [{"name": "Сандал", "qty": "1", "price": "8000000"}]
    for who in ("ajiltan", "ha"):
        for kind in ("comparison", "tender"):
            assert u[who].post("/api/requests", json=BASE | {"kind": kind, "items": items}).status_code == 403
    rid = create(u, DIRECT_FILES, items=items)               # төрөл сонгоогүй, дүн нь харьцуулалт шаардана
    assert titles(get(u, rid), "red") == ["Харьцуулалт шаардлагатай: зөвхөн админ гүйцэтгэнэ"]
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 400
    assert u["ajiltan"].put(f"/api/requests/{rid}", json=BASE | {"kind": "comparison", "items": items}).status_code == 403

    files = [("offer", f"{n}.pdf", PDF) for n in "abc"]
    rid = create(u, files, who="admin", supplier="А ХХК", items=items, offers=OFFERS)
    assert u["admin"].post(f"/api/requests/{rid}/submit").status_code == 200
    sees = lambda who: (u[who].get(f"/api/requests/{rid}").status_code == 200, rid in [x["id"] for x in u[who].get("/api/requests").json()])
    yes, no = (True,) * 2, (False,) * 2
    assert rid not in [x["id"] for x in u["admin"].get("/api/dash/direct").json()["recent"]]      # зөвхөн шууд ХА-ын үзүүлэлт
    assert sees("admin") == sees("udirdlaga") == yes and sees("ajiltan") == sees("ha") == sees("sanhuu") == sees("zahiral") == no
    assert decide(u, "udirdlaga", rid).status_code == 200
    assert sees("ha") == yes and sees("sanhuu") == no        # зөвхөн ээлж нь ирсэн хүнд
    approve_all_from(u, rid, ("ha", "sanhuu", "ha", "zahiral"))
    assert not any(x["id"] == rid for x in u["ajiltan"].get("/api/decisions").json())


def mock_special(u, folder, quote, proof, **kw):
    d = MOCK / folder
    return create(u, [("quote", quote, (d / quote).read_bytes()), ("evidence", proof, (d / proof).read_bytes())], **kw)


def test_special_condition_proved_by_evidence(u):
    rid = mock_special(u, "01_server_exclusive_distributor", "Uniin sanal Эм Дата.pdf", "Vantor_certification_MDATA.pdf",
                       purpose="Монголд цорын ганц албан ёсны нийлүүлэгчээс сервер авах", supplier="Эм Дата ХХК",
                       items=[{"name": "Vantor сервер", "spec": "server", "qty": "1", "price": "155040000"}])
    r = get(u, rid)
    assert r["effective_kind"] == "special" and not titles(r, "red"), titles(r, "red")
    assert any("нотлогдсон: 2." in t for t in titles(r, "green"))
    assert "3.6" in r["draft_justification"]
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 200
    assert get(u, rid)["condition_no"] == 2              # баримтаас автоматаар
    approve_all(u, rid)
    x = u["ajiltan"].get(f"/api/requests/{rid}/sheet.xlsx").content
    ws = load_workbook(BytesIO(x)).active                # банкны албан ёсны загвар
    assert ws["D7"].value == "Эм Дата ХХК" and "☑" in ws["F24"].value and "Туршилтын захирал" in ws["D41"].value
    assert "ТӨСӨЛ" not in str(ws["B1"].value)


def from_mock(u, prefix, **kw):
    """COSMOS-ийн жишээ хэргийг нэгдсэн маягтаар оруулна: бараа, нийлүүлэгч нь үнийн саналаас."""
    from app import sc
    sc.cosmos()
    from cosmos_sc import inputs, rules as cr
    d = next(x for x in MOCK.iterdir() if x.name.startswith(prefix))
    files = [x for x in d.iterdir() if x.suffix in (".pdf", ".xlsx")]
    quote = next(x for x in files if "sanal" in x.name.lower())
    task = next((x for x in files if x.suffix == ".xlsx" and x != quote), None)
    q, factor = inputs.read_quote(str(quote)), 1
    factor = cr.discount_factor(q)
    form = {"kind": "special", "kind_reason": "жишээ", "supplier": q.supplier, "purpose": inputs.read_request(str(task)).purpose,
            "items": [{"name": x.name, "spec": x.spec[:500], "qty": f"{x.qty:g}", "price": str(round(x.unit_price * factor, 2))} for x in q.lines]}
    attach = [("quote", quote.name, quote.read_bytes())] + [("evidence", x.name, x.read_bytes()) for x in files if x not in (quote, task)]
    return create(u, attach, **form | kw)


@pytest.mark.parametrize("prefix,no,confidence,extra", [
    ("01_", 2, "high", None), ("02_", 2, "medium", None), ("03_", 2, "low", None), ("04_", 2, "low", "Мастер гэрээтэй ангилал"),
    ("05_", 2, "low", "Файл дээрх үнийн саналын хугацаа дууссан"), ("06_", 2, "high", "Үнийн саналын тооцоо буруу"),
    ("07_", 1, "medium", None), ("08_", 3, "medium", None), ("09_", 4, "medium", None), ("10_", 5, "high", None)])
def test_cosmos_cases_give_the_same_answer_in_the_unified_flow(u, prefix, no, confidence, extra):
    """10 жишээ хэргийн expected.json: нөхцөл, итгэлцэл нэгдсэн урсгалд ижил гарна."""
    r = get(u, from_mock(u, prefix))
    level, start = {"high": ("green", f"Нөхцөл баримтаар нотлогдсон: {no}."), "medium": ("amber", f"Нөхцөл хэсэгчлэн нотлогдсон: {no}."),
                    "low": ("red", "Хавсаргасан баримт тусгай нөхцөлийг нотлохгүй")}[confidence]
    assert any(x.startswith(start) for x in titles(r, level)), [(a["level"], a["title"], a["hint"]) for a in r["alerts"]]
    if extra:
        assert extra in titles(r, "red") + titles(r, "amber"), [a["title"] for a in r["alerts"]]


def test_specialist_assessment_goes_into_the_sheet(u):
    rid = from_mock(u, "08_")
    r = u["ajiltan"].post(f"/api/requests/{rid}/submit")
    assert r.status_code == 200, r.text
    assert decide(u, "udirdlaga", rid).status_code == 200
    assert decide(u, "ha", rid, note="").status_code == 400
    assert decide(u, "ha", rid, note="Анхны гэрээг шалгав").status_code == 200
    assert get(u, rid)["justification"].endswith("ХА мэргэжилтний үнэлгээ: Анхны гэрээг шалгав")


def test_special_ai_second_look(u):
    """COSMOS-ийн AI хоёр дахь шалгалт: ишлэл нь баримтад үгчлэн байвал л дүрэм дахин ажиллана."""
    rid = from_mock(u, "02_")
    from cosmos_sc import ai_review
    r = get(u, rid)
    assert r["ai"]["questions"] and not r["ai"]["done"]
    assert u["ha"].post(f"/api/requests/{rid}/ai").status_code == 404                # бусдын ноорог

    with mock.patch.object(ai_review, "call_claude", side_effect=ai_review.AIUnavailable("түлхүүр алга")):
        assert u["ajiltan"].post(f"/api/requests/{rid}/ai").status_code == 503
    assert not get(u, rid)["ai"]["done"]

    def reply(quote_from_doc):
        def call(system, prompt):
            doc = prompt.split('<document id="E1">', 1)[1].split("</document>")[0].strip()
            ids = [x.split(":")[0] for x in prompt.split("Questions:")[-1].strip().splitlines()]
            return ([{"id": i, "verdict": "yes", "line": 1, "quote": doc[:60] if quote_from_doc else "ийм өгүүлбэр байхгүй", "note": ""} for i in ids], {"model": "test"})
        return call
    with mock.patch.object(ai_review, "call_claude", side_effect=reply(False)):       # зохиомол ишлэл: хүчингүй
        assert u["ajiltan"].post(f"/api/requests/{rid}/ai").status_code == 200
    r = get(u, rid)
    assert r["ai"]["done"] and any(t.startswith("AI шалгалт: хүн") for t in titles(r, "amber")) and not any("нотлогдсон: 2" in t for t in titles(r, "green"))
    with mock.patch.object(ai_review, "call_claude", side_effect=reply(True)):
        assert u["ajiltan"].post(f"/api/requests/{rid}/ai").status_code == 200
    with mock.patch.object(ai_review, "call_claude", side_effect=AssertionError("шалгалт бүрт API дуудахгүй")):
        r = get(u, rid)
    assert any("нотлогдсон: 2" in t for t in titles(r, "green")) and "AI шалгалтаар баталгаажсан" in titles(r, "info")


def test_special_quote_must_match_the_form(u):
    d = "01_server_exclusive_distributor"
    rid = mock_special(u, d, "Uniin sanal Эм Дата.pdf", "Vantor_certification_MDATA.pdf", kind="special", kind_reason="x", supplier="Эм Дата ХХК",
                       items=[{"name": "Оффисын сандал", "qty": "1", "price": "155040000"}])
    assert "Захиалга үнийн саналтай зөрсөн" in titles(get(u, rid), "red")
    d = next(p for p in MOCK.iterdir() if p.name.startswith("06_"))
    quote = next(p for p in d.iterdir() if "sanal" in p.name.lower())
    if quote.suffix == ".pdf":
        rid = create(u, [("quote", quote.name, quote.read_bytes())], kind="special", kind_reason="x")
        assert "Үнийн саналын тооцоо буруу" in titles(get(u, rid), "red")


def test_special_condition_not_proved(u):
    rid = mock_special(u, "03_scanner_expired_letter", "Uniin sanal Докутек.pdf", "Scanova_distributor_letter_DOCUTEK.pdf",
                       kind="special", kind_reason="Дистрибьютер", supplier="Докутек ХХК",
                       items=[{"name": "Scanova сканнер", "spec": "scanner", "qty": "1", "price": "12300000"}])
    assert "Хавсаргасан баримт тусгай нөхцөлийг нотлохгүй байна" in titles(get(u, rid), "red")
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 400
    rid = create(u, [("quote", "q.pdf", PDF)], kind="special", kind_reason="x", items=[{"name": "Сервер", "qty": "1", "price": "9000000"}])
    assert "Нотлох баримт хавсаргаагүй" in titles(get(u, rid), "red")
    # уншигдахгүй (скан) баримт: нөхцөлөө сонговол хүнээр шалгуулна, систем "нотлогдсон" гэж хэлэхгүй
    scan = [("quote", "q.pdf", PDF), ("evidence", "scan.pdf", PDF)]
    kw = dict(kind="special", kind_reason="x", items=[{"name": "Сервер", "qty": "1", "price": "9000000"}])
    assert "Тусгай нөхцөлөө сонгоогүй" in titles(get(u, create(u, scan, **kw)), "red")
    r = get(u, create(u, scan, condition_no=2, **kw))
    assert not titles(r, "red") and any("баталгаажуулж чадсангүй" in t for t in titles(r, "amber"))
    assert not any("нотлогдсон" in t for t in titles(r, "green"))


def test_cancelled_goes_to_bank_but_draft_does_not(u):
    before = len(u["ajiltan"].get("/api/decisions").json())
    rid = create(u)
    assert decide(u, "ajiltan", rid, "cancel").status_code == 200
    assert len(u["ajiltan"].get("/api/decisions").json()) == before
    db.init()                                           # төрөлгүй цуцлагдсан ноорогтой сан дээр апп дахин асна
    rid = create(u, DIRECT_FILES, supplier="Цуцлах ХХК")
    assert u["ajiltan"].post(f"/api/requests/{rid}/submit").status_code == 200
    assert decide(u, "udirdlaga", rid, "cancel", note="хэрэггүй болсон").status_code == 200
    d = u["ajiltan"].get("/api/decisions").json()
    assert len(d) == before + 1 and next(x for x in d if x["id"] == rid)["outcome"] == "cancelled"


def test_bank_visibility(u):
    old = [d for d in u["ha"].get("/api/decisions").json() if d["id"] is None]
    assert len(old) == 9                                 # өмнөх COSMOS-ийн сан хянагчдад
    assert all(d["id"] for d in u["ajiltan"].get("/api/decisions").json())
    with db.conn() as con:
        manage.add_user(con, "busad", "Өөр ажилтан", "Маркетинг", password=PW)
    c = TestClient(app, headers=H)
    assert c.post("/api/login", json={"username": "busad", "password": PW}).status_code == 200
    assert c.get("/api/decisions").json() == []
    for who in ("ajiltan", "admin"):
        recent = {x["id"] for x in u[who].get("/api/dash/direct").json()["recent"]}
        kind = {x["id"]: x["kind"] for x in u[who].get("/api/requests").json()}
        assert recent and {kind[i] for i in recent} <= {"direct", None}
