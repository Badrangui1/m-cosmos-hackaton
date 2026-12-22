"""Худалдан авалтын төрөл (арга): тодорхойлолт, хүсэлтийн мэдээллээс таамаглах, саналын оноо, шийдвэрийн үндэслэлийн төсөл.

Тогтмол дүрэм, AI оролцохгүй. Босго: журам 3.1 (шууд ≤ 5 сая, харьцуулалт ≤ 300 сая, түүнээс дээш нээлттэй);
тусгай нөхцөл (3.6) босго харгалзахгүй ч нотлох баримт шаардана (3.7).
"""
import re
from decimal import Decimal

from . import config

KINDS = ("direct", "comparison", "special", "tender")
LABELS = {"direct": "Шууд худалдан авалт", "special": "Тусгай нөхцөл", "comparison": "Харьцуулалт", "tender": "Харьцуулалт (нээлттэй)"}
# Үндсэн 3 төрөл: Шууд, Тусгай нөхцөл, Харьцуулалт. "tender" нь Харьцуулалтын 300 сая ₮-өөс дээш хэлбэр.
ADMIN_KINDS = ("comparison", "tender")                  # зөвхөн админ үүсгэнэ, бусдад харагдахгүй (workflow.can_view)
CONDITIONS = {1: "Хэвийн үйл ажиллагаа алдагдах", 2: "Нийлүүлэгч хязгаарлагдмал", 3: "Анхны нийлүүлэгч",
              4: "Анхны гэрээлэгч", 5: "Төслийн захиалагчийн шаардлага"}
# Хавсралтын төрөл; MULTI = олон файл байж болно (шинэ файл хуучныгаа солихгүй)
FILE_KINDS = {"quote": "Үнийн санал", "invoice": "Нэхэмжлэх", "evidence": "Нотлох баримт", "offer": "Нийлүүлэгчийн санал",
              "committee": "Үнэлгээний хороо томилсон тушаал", "report": "Үнэлгээний тайлан, хурлын тэмдэглэл"}
MULTI = ("evidence", "offer", "report")
WEIGHTS = {"price": 45, "time": 10, "tech": 45}          # журам 8.3, Харьцуулалт

# Тусгай нөхцөлийн шинж тэмдэг: үгийн эхлэлээр тулгана ("осол" нь "тосолгоо"-той таарахгүй)
SIGNALS = (
    (5, ("төслийн захиалагч", "санхүүжүүлэгч")),
    (2, ("цорын ганц", "цор ганц", "онцгой эрх", "дистрибьютер", "албан ёсны эрх", "exclusive", "sole source")),
    (4, ("нэмэлт гэрээ", "гэрээ сунга", "сунгах", "сунгалт")),
    (3, ("сэлбэг", "эд анги", "анхны нийлүүлэгч")),
    (1, ("яаралтай", "гэнэтийн", "осол", "гамшиг", "цар тахал", "давагдашгүй")),
)


def money(v):
    return f"{v:,.0f} ₮"


def by_amount(total):
    if total <= config.AMOUNT_LIMIT:
        return "direct"
    return "comparison" if total <= config.COMPARISON_LIMIT else "tender"


def recent_same_supplier(con, r):
    """Тухайн нэгж ижил нийлүүлэгчээс SPLIT_DAYS хоногт авсан бусад хүсэлтийн дүн (журам 3.2)."""
    if not r["supplier"]:
        return Decimal(0)
    return con.execute("""SELECT COALESCE(SUM(i.qty*i.price),0) AS s FROM requests x
        JOIN request_items i ON i.request_id=x.id
        WHERE x.id<>%s AND x.department_id=%s AND lower(x.supplier)=lower(%s) AND x.stage NOT IN ('cancelled','draft')
          AND x.created_at BETWEEN %s - make_interval(days => %s) AND %s + make_interval(days => %s)""",
        (r["id"], r["department_id"], r["supplier"], r["created_at"], config.SPLIT_DAYS,
         r["created_at"], config.SPLIT_DAYS)).fetchone()["s"]


def suggest(purpose, names, total, recent=Decimal(0)):
    """{kind, condition_no, reasons}. names: барааны нэр, тодорхойлолт."""
    base = by_amount(total)
    if total <= config.AMOUNT_LIMIT:
        if recent and total + recent > config.AMOUNT_LIMIT:
            kind = by_amount(total + recent)
            return {"kind": kind, "condition_no": None, "reasons": [
                f"Энэ хүсэлт {money(total)} боловч {config.SPLIT_DAYS} хоногт ижил нийлүүлэгчээс нийт {money(total + recent)}. "
                "Хувааж авахыг хориглосон тул нийлбэр дүнгээр тооцов (журам 3.2)."]}
        return {"kind": "direct", "condition_no": None,
                "reasons": [f"Дүн {money(total)} нь шууд аргын босго {money(config.AMOUNT_LIMIT)}-өөс хэтрээгүй (журам 3.1)."]}
    text = " ".join([purpose, *names]).lower()
    for no, words in SIGNALS:
        hit = next((w for w in words if re.search(r"(?<!\w)" + re.escape(w), text)), None)
        if hit:
            return {"kind": "special", "condition_no": no, "reasons": [
                f"«{hit}» гэж дурдсан нь тусгай нөхцөлийн {no}-р нөхцөл «{CONDITIONS[no]}»-д хамаарч магадгүй (журам 3.6).",
                f"Нотлох баримт заавал хавсаргана (3.7). Баримтгүй бол дүнгээр нь {LABELS[base]} аргаар явуулна."]}
    limit = (f"{money(config.AMOUNT_LIMIT)} – {money(config.COMPARISON_LIMIT)} хооронд" if base == "comparison"
             else f"{money(config.COMPARISON_LIMIT)}-өөс дээш")
    return {"kind": base, "condition_no": None, "reasons": [f"Дүн {money(total)} нь {limit} тул {LABELS[base]} (журам 3.1)."]}


def suggest_for(con, r, items):
    total = sum((i["qty"] * i["price"] for i in items), Decimal(0))
    names = [f"{i['name']} {i['spec']}" for i in items]
    return suggest(r["purpose"], names, total, recent_same_supplier(con, r))


def score_offers(kind, offers):
    """Санал бүрт нийт оноо нэмж буцаана. Харьцуулалт: 45/10/45 (8.3); нээлттэй: хорооны өгсөн нийт оноо."""
    out = [dict(o) for o in offers or []]
    if kind == "tender":
        for o in out:
            o["total_score"] = float(o["score"]) if o.get("score") is not None else None
        return out
    ok = [o for o in out if o.get("ok", True)]
    low = min((Decimal(o["price"]) for o in ok), default=None)
    fast = min((max(o["days"], 1) for o in ok if o.get("days") is not None), default=None)
    for o in out:
        if not o.get("ok", True) or o.get("score") is None or o.get("days") is None:
            o["total_score"] = None                       # мэдээлэл дутуу эсвэл шаардлага хангаагүй: оноо тооцохгүй
            continue
        o["total_score"] = round(float(
            WEIGHTS["price"] * low / Decimal(o["price"])
            + WEIGHTS["time"] * Decimal(fast) / max(o["days"], 1)
            + WEIGHTS["tech"] * Decimal(o["score"]) / 100), 1)
    return out


def decision_maker(kind, total):
    """Журмын 4.2, 4.5: шийдвэр гаргах эрх бүхий албан тушаалтан."""
    if kind == "direct" or (kind != "tender" and total <= 5_000_000):
        return "Нэгжийн хариуцсан газрын захирал"
    if kind == "comparison":
        return "Нэгжийн хариуцсан газрын захирал" if total <= 50_000_000 else "Санхүү хариуцсан захирал"
    if kind == "tender":
        return "Гүйцэтгэх захирал (журмын 10.2-т заасан бол ТУЗ)"
    if total <= 50_000_000:
        return "Санхүү хариуцсан захирал"
    return "Гүйцэтгэх захирал" if total <= 1_000_000_000 else "Гүйцэтгэх захирал (4.5-д заасан бол ТУЗ)"


def draft_justification(kind, r, items, total, offers):
    """Шийдвэрийн хуудасны ТАЙЛБАР-ын төсөл (тусгай нөхцөлийнх: app/special.py)."""
    names = ", ".join(i["name"] for i in items[:3]) + (f" болон бусад {len(items) - 3} зүйл" if len(items) > 3 else "")
    who = r["supplier"] or "…"
    head = f"«{r['purpose']}» зориулалтаар {names} худалдан авна. "
    if kind == "direct":
        return head + f"Нийт дүн {money(total)} тул журмын 3.3.3-ын дагуу шууд аргаар {who}-аас авна."
    best = next((o for o in offers if o["supplier"].lower() == r["supplier"].lower()), None)
    score = f" {best['total_score']:g} оноо авсан" if best and best.get("total_score") is not None else ""
    how = ("журмын 3.4-ийн дагуу харьцуулж" if kind == "comparison" else "нээлттэй харьцуулалтын журмын дагуу үнэлж")
    return head + f"Нийт {len(offers)} саналыг {how},{score} {who}-ийг {money(total)}-өөр сонгов."
