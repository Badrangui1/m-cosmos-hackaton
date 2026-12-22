"""Журмын шалгалт: бүх төрөлд нийтлэг дүрэм + төрөл тус бүрийн дүрэм. Тогтмол дүрэм, AI оролцохгүй.

Түвшин: red = шийдэхгүйгээр илгээх, батлах боломжгүй; amber = ХА мэргэжилтэн тайлбар бичнэ; green = хангасан; info = мэдээлэл.
private=True анхааруулга (ашиг сонирхлын зөрчил) хүсэлт үүсгэгчид харагдахгүй, зөвхөн хянагчдад.
"""
import logging
from datetime import date
from decimal import Decimal
from . import config, kinds, special

def money(v):
    return f"{v:,.2f} ₮"

def total(items):
    return sum((i["qty"] * i["price"] for i in items), Decimal(0)).quantize(Decimal("0.01"))

def suggestion(con, r, items):
    """Илгээсний дараа хадгалсан саналыг хэрэглэнэ: хожим өөр хүсэлт гарснаас болж өөрчлөгдөхгүй."""
    s = kinds.suggest_for(con, r, items)
    if r["kind_suggested"] and r["stage"] not in ("draft", "returned") and s["kind"] != r["kind_suggested"]:
        return {"kind": r["kind_suggested"], "condition_no": None, "reasons": ["Илгээх үеийн системийн санал."]}
    return s

def effective_kind(con, r, items):
    return r["kind"] or suggestion(con, r, items)["kind"]

def check(con, r, items):
    out = []
    def add(level, title, hint="", private=False):
        out.append({"level": level, "title": title, "hint": hint} | ({"private": True} if private else {}))
    t = total(items)
    files = [f["kind"] for f in con.execute(
        "SELECT kind FROM attachments WHERE request_id=%s AND is_current", (r["id"],))]
    sug = suggestion(con, r, items)
    kind = r["kind"] or sug["kind"]
    if kind != sug["kind"]:
        if r["kind_reason"]:
            add("amber", f"Системийн санал болгосон төрлөөс өөр: {kinds.LABELS[kind]} (санал: {kinds.LABELS[sug['kind']]})",
                f"Үндэслэл: {r['kind_reason']}")
        else:
            add("red", "Өөр төрөл сонгосон үндэслэлээ бичээгүй",
                f"Систем {kinds.LABELS[sug['kind']]} гэж санал болгосон. Төрөл сонгох алхамд үндэслэлээ бичнэ.")

    if kind in kinds.ADMIN_KINDS and not con.execute(
            "SELECT 1 FROM user_roles WHERE user_id=%s AND role='admin'", (r["requester_id"],)).fetchone():
        add("red", "Харьцуулалт шаардлагатай: зөвхөн админ гүйцэтгэнэ",
            f"Дүн {money(t)}. Тусгай нөхцөлд хамаарахгүй бол админд хандана уу (журам 3.1).")
        return out
    {"direct": _direct, "comparison": _offers, "tender": _offers, "special": _special}[kind](con, r, items, t, files, add, kind)
    _common(con, r, items, t, files, add, kind)
    try:
        clause = special.contract_clauses(con, r, items)
        if clause:
            add("info", "Бичгээр гэрээ байгуулна", clause)
    except Exception:                                     # COSMOS хавтас алга: энэ нь зөвхөн мэдээллийн мөр
        logging.exception("contract clause check failed")
    add("info", f"Шийдвэр гаргах эрх: {kinds.decision_maker(kind, t)}", "Журам 4.2. Батлагчдыг нэгжийн эрх шилжүүлэх матрицаас авна.")
    return out

# ---------------------------------------------------------------- төрөл тус бүр

def _direct(con, r, items, t, files, add, kind):
    if t > config.AMOUNT_LIMIT:
        add("red", f"Дүн {money(config.AMOUNT_LIMIT)}-өөс хэтэрсэн ({money(t)})", "Харьцуулалт хийнэ (зөвхөн админ), эсвэл тусгай нөхцөлийг баримтаар нотолно.")
    else:
        add("green", "Дүн шууд аргын босгонд багтсан", f"{money(t)} ≤ {money(config.AMOUNT_LIMIT)} (журам 3.1).")
    if "quote" not in files:
        add("red", "Үнийн санал хавсаргаагүй", "Файлыг хавсаргуулна.")
    if "invoice" not in files:
        add("red", "Нэхэмжлэх хавсаргаагүй", "Үнийн саналтай дүйх нэхэмжлэх заавал хавсаргана.")

def _special(con, r, items, t, files, add, kind):
    if "quote" not in files:
        add("red", "Үнийн санал хавсаргаагүй", "Файлыг хавсаргуулна.")
    try:
        for level, title, hint, *private in special.assess(con, r, items)["alerts"]:
            add(level, title, hint, private=bool(private))
    except Exception:                                     # шалгаж чадаагүй бол батлуулахгүй
        logging.exception("special-condition check failed for request %s", r["id"])
        add("red", "Тусгай нөхцөлийн шалгалт ажилласангүй", "Админд хандана уу (server.log).")
    if t > 1_000_000_000:
        add("amber", "1 тэрбумаас дээш тусгай нөхцөл", "ТУЗ тусгайлан шийдвэрлэхээр баталсан эсэхийг шалгана (журам 4.5).")

def _offers(con, r, items, t, files, add, kind):
    offers = kinds.score_offers(kind, r["offers"])
    valid = [o for o in offers if o.get("ok", True)]
    if kind == "comparison":
        if t > config.COMPARISON_LIMIT:
            add("red", f"Дүн {money(config.COMPARISON_LIMIT)}-өөс хэтэрсэн ({money(t)})", "Нээлттэй харьцуулалтаар авна (журам 3.1).")
        if len(valid) < 2:
            add("red", f"Харьцуулах санал дутуу ({len(valid)})", "3 ба түүнээс дээш нийлүүлэгчийн санал авна (журам 3.4).")
        elif len(valid) == 2 and "evidence" not in files:
            add("red", "2 саналын үндэслэлийг нотлоогүй", "3 дахь нийлүүлэгч байхгүйг нотлох баримт хавсаргана (журам 3.4.3).")
        elif len(valid) == 2:
            add("amber", "Зөвхөн 2 санал харьцуулсан", "3 дахь нийлүүлэгч байхгүйг нотолсон баримтыг шалгана (журам 3.4.3).")
        else:
            add("green", f"{len(valid)} саналыг харьцуулсан", "Журам 3.4.")
        if t > 10_000_000 and not r["portal"]:
            add("amber", "М-Си-Эс порталаар зарласан гэж тэмдэглээгүй",
                "Дотоодоос 10 саяас дээш бол порталаар нээлттэй зарлана (журам 3.4.2).")
        if files.count("offer") < len(offers):
            add("red", f"Саналын файл дутуу ({files.count('offer')}/{len(offers)})", "Нийлүүлэгч бүрийн саналыг хавсаргана.")
    else:
        if "committee" not in files:
            add("red", "Хороо томилсон тушаал хавсаргаагүй", "Нээлттэй харьцуулалт бүрт Гүйцэтгэх захирлын тушаалаар хороо томилно (журам 3.1).")
        if "report" not in files:
            add("red", "Үнэлгээний тайлан, хурлын тэмдэглэл хавсаргаагүй", "Журам 3.9, 11.1.")
        if not valid:
            add("red", "Шаардлага хангасан санал бүртгээгүй", "Оролцогч бүрийн үнэ, хорооны өгсөн нийт оноог оруулна.")
        elif len(offers) < 3:
            add("amber", f"Оролцогч 3-аас цөөн ({len(offers)})", "Хүлээн авах хугацааг сунгасан эсэхийг шалгана (журам 6.9).")
        else:
            add("green", f"{len(offers)} оролцогчийг үнэлсэн", "")
        if r["department_id"] and not r["portal"]:
            add("amber", "М-Си-Эс порталаар зарласан гэж тэмдэглээгүй", "Журам 5.1, 5.2.")
    if not offers:
        return
    if any(o["total_score"] is None for o in valid):
        add("red", "Саналын оноо дутуу", "Шаардлага хангасан санал бүрийн хугацаа, оноог бөглөнө.")
    names = [o["supplier"].lower() for o in offers]
    if len(set(names)) < len(names):
        add("red", "Нэг нийлүүлэгчийн санал давхардсан", "Нийлүүлэгч бүр нэг мөртэй байна.")
    win = next((o for o in offers if o["supplier"].lower() == r["supplier"].lower()), None)
    if not win:
        add("red", "Шалгарсан нийлүүлэгч сонгоогүй", "Саналуудаас нэгийг сонгоно.")
        return
    if not win.get("ok", True):
        add("red", "Шаардлага хангаагүй саналыг сонгосон", win["supplier"])
        return
    if abs(Decimal(win["price"]) - t) > 1:
        add("red", "Шалгарсан саналын үнэ барааны нийлбэрээс зөрсөн",
            f"Санал: {money(Decimal(win['price']))}, нийлбэр: {money(t)}. Барааны үнийг 1-р алхамд тааруулна.")
    scored = [o for o in valid if o["total_score"] is not None]
    best = max(scored, key=lambda o: o["total_score"], default=None)
    if best and win["total_score"] is not None:
        if best["total_score"] > win["total_score"]:
            add("amber", "Хамгийн өндөр оноотой саналыг сонгоогүй",
                f"{best['supplier']}: {best['total_score']:g}, сонгосон {win['supplier']}: {win['total_score']:g} (журам 8.4).")
        else:
            add("green", f"Хамгийн өндөр оноотой саналыг сонгосон ({win['total_score']:g})", win["supplier"])

# ---------------------------------------------------------------- нийтлэг

def _common(con, r, items, t, files, add, kind):
    if not r["supplier"] and kind in ("direct", "special"):
        add("red", "Нийлүүлэгч бөглөөгүй")
    if not r["pay_terms"]:
        add("red", "Төлбөрийн нөхцөл бөглөөгүй", "Нийлүүлэгчээс лавлана.")
    if r["valid_until"] is None:
        add("amber", "Үнийн саналын хүчинтэй хугацаа бөглөөгүй", "Үнийн саналаас шалгана.")
    elif r["valid_until"] < date.today():
        add("red", f"Үнийн саналын хугацаа дууссан ({r['valid_until']})", "Шинэ үнийн санал авахаар буцаана.")
    if r["quote_total"] is not None and abs(r["quote_total"] - t) > 1:
        add("red", "Саналын нийт дүн мөрийн нийлбэрээс зөрсөн", f"Санал: {money(r['quote_total'])}, нийлбэр: {money(t)}.")
    if not r["delivery"]:
        add("red", "Нийлүүлэх огноо тодорхойгүй", "Нийлүүлэгчээс лавлана.")
    if not r["warranty"]:
        add("red", "Баталгаат хугацаа тодорхойгүй", "Нийлүүлэгчээс лавлана.")
    if not r["supplier_reg"]:
        add("amber", "Нийлүүлэгчийн регистрийн дугаар алга", "Татварын бүртгэлээс лавлана.")
    if r["quote_no"] and con.execute("""SELECT 1 FROM requests WHERE id<>%s AND lower(supplier)=lower(%s)
            AND quote_no=%s AND stage NOT IN ('cancelled','draft')""", (r["id"], r["supplier"], r["quote_no"])).fetchone():
        add("red", "Ижил нийлүүлэгч, ижил дугаартай санал бүртгэгдсэн", "Давхардсан эсэхийг шалгана.")
    other = kinds.recent_same_supplier(con, r) if kind == "direct" else 0      # 3.2: тусгай нөхцөлд хамаарахгүй
    if other and t + other > config.AMOUNT_LIMIT:
        add("amber", "Хувааж авсан байж болзошгүй",
            f"{config.SPLIT_DAYS} хоногт энэ нийлүүлэгчээс нийт {money(t + other)}. Аргыг дахин тодорхойлно.")
    for i in items:
        prev = con.execute("""SELECT i.price FROM request_items i JOIN requests x ON x.id=i.request_id
            WHERE x.id<>%s AND x.stage='done' AND lower(i.name)=lower(%s) ORDER BY x.updated_at DESC LIMIT 1""",
            (r["id"], i["name"])).fetchone()
        if prev and i["price"] > prev["price"] * Decimal(str(1 + config.PRICE_TOLERANCE)):
            add("amber", f"Үнэ өмнөхөөс их өндөр: {i['name']}", f"Өмнө {money(prev['price'])}, одоо {money(i['price'])}. Үндэслэл бичнэ.")
    for c in con.execute("SELECT * FROM contracts WHERE valid_to >= current_date").fetchall():
        hit = [i["name"] for i in items if c["item_keyword"].lower() in i["name"].lower()]
        if hit:
            add("red", f"Гэрээтэй бараа: {', '.join(hit)}", f"{c['supplier']}-тэй байгуулсан гэрээгээр захиална.")
    if con.execute("SELECT 1 FROM conflicts WHERE user_id=%s AND lower(supplier)=lower(%s)",
                   (r["requester_id"], r["supplier"])).fetchone():
        add("red", "Ашиг сонирхлын зөрчил бүртгэлтэй", "Худалдан авалт болон хяналтын нэгж хянана.", private=True)

def justification(con, r, items):
    """Шийдвэрийн хуудасны үндэслэлийн төсөл."""
    kind = effective_kind(con, r, items)
    if kind == "special":
        try:
            return special.draft_justification(special.assess(con, r, items))
        except Exception:
            logging.exception("special-condition draft failed for request %s", r["id"])
            return ""
    return kinds.draft_justification(kind, r, items, total(items), kinds.score_offers(kind, r["offers"]))
