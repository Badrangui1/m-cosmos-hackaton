"""Тусгай нөхцөл (журам 3.6): COSMOS агентын дүрмийг (cosmos_sc) нэгдсэн урсгалын хүсэлт дээр ажиллуулна.

Агентын дараалал хэвээр: үнийн санал, нотлох баримт унших → тооцоо, хугацаа, захиалгын хүрээ, мастер гэрээ → 1–5-р нөхцөл
тогтоох → AI хоёр дахь шалгалт (товчоор, дүрэм шийдээгүй асуултад л) → өмнөх ижил шийдвэр, үнэ → албан ёсны загвар.
AI нөхцөлийг өөрөө тогтоохгүй: хариу нь баримтын үгчилсэн ишлэлээр нотлогдвол дүрэм дахин ажиллана.
cosmos/agent/out/-ийг зөвхөн уншина (өмнөх шийдвэр, үнэ).
"""
import copy
import os
import tempfile
from collections import OrderedDict
from datetime import date

from . import kinds, sc

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_cache: OrderedDict = OrderedDict()           # (төрөл, sha256, нэр) -> уншсан үр дүн; алдаа бол None


def _read(kind, f):
    """Хуулбар буцаана: AI-ийн баталсан баримт, өөр нэр зэрэг нь cache-д үлдэхгүй."""
    return copy.deepcopy(_read_cached(kind, f))


def _read_cached(kind, f):
    key = (kind, f["sha256"], f["filename"])
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    from cosmos_sc import inputs
    result = None
    ext = {"application/pdf": "pdf", XLSX: "xlsx"}.get(f["content_type"])
    if ext and not (kind == "evidence" and ext == "xlsx"):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, f"file.{ext}")
            with open(path, "wb") as fh:
                fh.write(bytes(f["data"]))
            try:
                result = (inputs.read_evidence if kind == "evidence" else inputs.read_quote)(path)
                result.source_file = f["filename"]
            except Exception:                 # эвдэрсэн, түгжээтэй файл: хүнээр шалгуулна
                result = None
    _cache[key] = result
    while len(_cache) > 64:
        _cache.popitem(last=False)
    return result


def _precedents(con, r, request, doc, evidence, cond):
    """Өмнөх COSMOS-ийн сан (ижил шийдвэр, үнийн түүх) болон платформын өөрийн шийдвэрүүд."""
    from cosmos_sc import agent, archive, history, rules as cr
    out_dir, out = sc.cosmos().OUT, []
    for f in (history.precedent_finding(history.similar(out_dir, request, doc, evidence), cond, date.today()),
              agent.price_finding(archive.price_history(os.path.join(out_dir, "archive"), doc.lines, cr.discount_factor(doc)))):
        if f.severity != "ok":
            out.append(("amber", "Өмнөх ижил шийдвэрт анхаарах зүйл байна" if f.check == "precedent" else "Өмнө авснаас үнэтэй", f.message))
        elif f.data.get("cases") or f.data.get("hits"):
            out.append(("info", "Өмнөх ижил худалдан авалт" if f.check == "precedent" else "Өмнөх үнэтэй нийцсэн", f.message))
        tip = f.data.get("suggestion")
        if tip:
            out.append(("info", "ХА мэргэжилтний өмнөх үнэлгээ", f"{tip['from']}: {tip['text']}"))
    for p in con.execute("""SELECT x.no,x.stage,x.condition_no,(SELECT note FROM actions a WHERE a.request_id=x.id ORDER BY a.id DESC LIMIT 1) AS note
            FROM requests x WHERE x.id<>%s AND x.kind='special' AND x.stage IN ('done','cancelled')
              AND lower(x.supplier)=lower(%s) ORDER BY x.id DESC LIMIT 3""", (r["id"], r["supplier"])):
        done = p["stage"] == "done"
        out.append(("info" if done else "amber", f"Ижил нийлүүлэгчийн өмнөх хүсэлт: {p['no']}",
                    f"{'Батлагдсан' if done else 'Цуцлагдсан'}. {p['note'] or ''}", True))      # бусдын хүсэлт: зөвхөн хянагчид
    return out


def _with_files(evidence, files, fn):
    """AI асуулт баримтын бүтэн текст шаардана: PDF-ийг түр файлд гаргаж fn-ийг дуудна."""
    by_name = {f["filename"]: f for f in files}
    names = [ev.source_file for ev in evidence]
    with tempfile.TemporaryDirectory() as d:
        try:
            for n, ev in enumerate(evidence):
                path = os.path.join(d, f"{n}.pdf")
                with open(path, "wb") as fh:
                    fh.write(bytes(by_name[ev.source_file]["data"]))
                ev.source_file = path
            return fn()
        finally:
            for ev, name in zip(evidence, names):
                ev.source_file = name


def assess(con, r, items, ask=None):
    """{"cond", "detected", "evidence", "request", "quote", "ai", "alerts": [(level, title, hint[, private])]}

    ask: AI-аас асуух функц (run_ai). None бол зөвхөн хадгалсан хариуг хэрэглэнэ: шалгалт бүрт API дуудахгүй."""
    sc.cosmos()                               # cosmos_sc-г sys.path-д оруулна
    from cosmos_sc import rules as cr
    from cosmos_sc.models import ConditionResult, Quote, QuoteLine, Request

    files = con.execute("""SELECT kind,filename,content_type,sha256,data FROM attachments
        WHERE request_id=%s AND is_current AND kind IN ('quote','evidence') ORDER BY id""", (r["id"],)).fetchall()
    dept = con.execute("SELECT name FROM departments WHERE id=%s", (r["department_id"],)).fetchone()["name"]
    lines = [QuoteLine(no=i["line"], name=i["name"], spec=i["spec"], qty=float(i["qty"]), unit_price=float(i["price"]),
                       total=float(i["qty"] * i["price"]), warranty=r["warranty"], delivery=r["delivery"], unit=i["unit"])
             for i in items]
    total = round(sum(x.total for x in lines), 2)
    quote = Quote(supplier=r["supplier"], supplier_aliases=[], number=r["quote_no"], quote_date=None, validity_days=None,
                  lines=lines, subtotal=total, discount_pct=0, discount_amount=0, total=total, payment_terms=r["pay_terms"])
    request = Request(unit=dept, purpose=r["purpose"], requested_items=[i["name"] for i in items],
                      budget_amount=float(r["budget_amount"]) if r["budget_amount"] is not None else None,
                      budgeted=True if r["budget_amount"] is not None else None,
                      preparer="", budget_reviewer="", procurement_reviewer="")
    alerts = []

    parsed = next((_read("quote", f) for f in files if f["kind"] == "quote"), None)
    doc = quote                               # дүрэмд өгөх санал: файлаас уншигдсан мөрүүд, үгүй бол маягтынх
    if any(f["kind"] == "quote" for f in files) and not (parsed and parsed.lines):
        alerts.append(("amber", "Үнийн саналын файлыг систем уншиж чадсангүй",
                       "Бараа, тоо, үнийг ХА мэргэжилтэн маягттай нүдээр тулгана."))
    if parsed and parsed.lines:
        for f in cr.check_math(parsed):
            if f.severity == "flag":
                alerts.append(("red", "Үнийн саналын тооцоо буруу", f.message))
        f = cr.check_validity(parsed, date.today())
        if f.severity == "flag":
            alerts.append(("red", "Файл дээрх үнийн саналын хугацаа дууссан", f.message))
    if parsed and parsed.supplier:
        if cr._same_company(parsed.supplier, quote):
            quote.supplier_aliases = list(parsed.supplier_aliases)      # албан бичгийн латин нэртэй тулгахад
            if parsed.lines:
                doc = parsed
        else:
            alerts.append(("amber", "Үнийн санал дээрх нийлүүлэгч маягтаас өөр",
                           f"Файлаас уншсан: {parsed.supplier}. Маягт: {r['supplier'] or 'хоосон'}."))
    if parsed and parsed.total and abs(parsed.total - total) > 1:
        alerts.append(("amber", "Үнийн саналын файлын дүн маягтаас зөрсөн",
                       f"Файлаас уншсан: {kinds.money(parsed.total)}. Маягт: {kinds.money(total)}."))

    # Үндсэн бараа, дагалдахыг агентын адил зориулалтаас ялгана (суурилуулалт, тууз зэрэг дагалдах нь нөхцөлийг үгүйсгэхгүй).
    # Зориулалтаас танигдахгүй бол бүх мөрийг үндсэн гэж үзнэ: илүү хатуу тал руу
    from cosmos_sc import inputs
    main = copy.copy(request)
    main.requested_items = inputs._derive_items(r["purpose"])
    if not main.requested_items or len(cr.match_items(main, doc)[0]) < len(main.requested_items):
        main = request

    proofs = [f for f in files if f["kind"] == "evidence"]
    evidence, unread = [], []
    for f in proofs:
        ev = _read("evidence", f)
        if ev is None or not ev.text_chars or ev.kind == "other":
            unread.append(f["filename"])
        if ev is not None:
            evidence.append(ev)
    detected = cr.classify_condition(main, doc, evidence, date.today())

    # AI хоёр дахь шалгалт: хариуг асуултын түлхүүрээр хадгална, баримт эсвэл маягт өөрчлөгдвөл хүчингүй
    from cosmos_sc import ai_review
    ai, saved = {"questions": 0, "done": False}, r.get("ai_review") or {}
    if ai_review.select_questions(main, doc, evidence, detected):
        def second_look():
            questions = ai_review.select_questions(main, doc, evidence, detected)
            key = ai_review.queue_key(ai_review.SYSTEM, ai_review.build_prompt(questions, main, doc, evidence)[0])
            call = ask or ((lambda *a: (saved["answers"], saved["usage"])) if saved.get("key") == key else None)
            return len(questions), key, ai_review.review(main, doc, evidence, detected, call=call) if call else None
        n, key, review = _with_files(evidence, [f for f in files if f["kind"] == "evidence"], second_look)
        ai = {"questions": n, "done": review is not None}
        if review:
            ai["save"] = {"key": key, "answers": list(review.answers.values()), "usage": review.usage}
            if review.changes:
                detected = cr.classify_condition(main, doc, evidence, date.today())
                alerts.append(("info", "AI шалгалтаар баталгаажсан", " ".join(review.changes)))
            if review.notes:
                alerts.append(("amber", "AI шалгалт: хүн шийдэх зүйл үлдсэн", " ".join(review.notes)))
        else:
            alerts.append(("info", f"Дүрэм шийдэж чадаагүй {n} асуулт байна", "«AI-аар дахин шалгах» товчоор баримтаас хариуг нь хайлгаж болно."))

    if doc is not quote:
        quote.supplier_aliases = list(doc.supplier_aliases)
        f = cr.check_scope(request, doc)
        if f.severity != "ok":
            alerts.append(("red" if f.severity == "flag" else "amber", "Захиалга үнийн саналтай зөрсөн" if f.severity == "flag"
                           else "Үнийн саналд захиалаагүй мөр байна", f.message))
    f = inputs.check_master_contract(r["supplier"], " ".join(request.requested_items))
    if f.severity == "flag":
        alerts.append(("amber", "Мастер гэрээтэй ангилал", f.message))
    if items and r["supplier"]:
        alerts += _precedents(con, r, request, doc, evidence, detected)
    found = detected.condition_no is not None and detected.confidence != "low"
    chosen = r["condition_no"]

    if not proofs:
        alerts.append(("red", "Нотлох баримт хавсаргаагүй", "Тусгай нөхцөлийг нотлох баримтыг заавал хавсаргана (журам 3.7)."))
    elif found:
        name = f"{detected.condition_no}. {kinds.CONDITIONS[detected.condition_no]}"
        if detected.confidence == "high":
            alerts.append(("green", f"Нөхцөл баримтаар нотлогдсон: {name}", " ".join(detected.reasons)))
        else:
            alerts.append(("amber", f"Нөхцөл хэсэгчлэн нотлогдсон: {name}",
                           " ".join(detected.gaps) + " ХА мэргэжилтэн үнэлгээгээ бичиж батална."))
        if chosen and chosen != detected.condition_no:
            alerts.append(("amber", "Сонгосон нөхцөл баримтаас тогтоосноос өөр",
                           f"Сонгосон: {chosen}. {kinds.CONDITIONS[chosen]}. Баримтаас: {name}."))
    elif unread:
        # Скан, зураг, танигдаагүй баримт: систем дүгнэхгүй, хүн нээж шалгана (ХА мэргэжилтэн тайлбар заавал бичнэ)
        alerts.append(("amber", "Нотлох баримтыг систем уншиж баталгаажуулж чадсангүй",
                       f"{', '.join(unread)}: ХА мэргэжилтэн файлыг нээж шалгаад дүгнэлтээ бичнэ."))
        if not chosen:
            alerts.append(("red", "Тусгай нөхцөлөө сонгоогүй", "Журмын 3.6-ийн 1–5-р нөхцөлөөс сонгоно."))
    else:
        alerts.append(("red", "Хавсаргасан баримт тусгай нөхцөлийг нотлохгүй байна",
                       " ".join(detected.gaps) + f" Нотлогдохгүй бол {detected.fallback_method} аргаар явуулна (3.6)."))

    cond = detected
    if chosen and (not found or chosen != detected.condition_no):
        cond = ConditionResult(chosen, cr.CONDITION_NAMES[chosen], "medium" if found or unread else "low", [], [], None)
    return {"cond": cond, "detected": detected.condition_no if found else None, "evidence": evidence,
            "request": request, "quote": quote, "ai": ai, "alerts": alerts}


def run_ai(con, r, items):
    """AI хоёр дахь шалгалтыг ажиллуулж хариуг хүсэлтэд хадгална. Боломжгүй бол ai_review.AIUnavailable."""
    from psycopg.types.json import Jsonb
    sc.cosmos()
    from cosmos_sc import ai_review
    ai = assess(con, r, items, ask=ai_review.call_claude)["ai"]
    if ai.get("save"):
        con.execute("UPDATE requests SET ai_review=%s WHERE id=%s", (Jsonb(ai["save"]), r["id"]))
    return ai["questions"]


def draft_justification(a):
    from cosmos_sc import rules as cr
    if a["cond"].condition_no is None:
        return ""                              # нөхцөл тогтоогдоогүй байхад үндэслэл зохиохгүй
    return cr.draft_justification(a["request"], a["quote"], a["evidence"], a["cond"])


def contract_clauses(con, r, items):
    """Журам 9.3: бичгээр гэрээ заавал байгуулах үндэслэл (бүх төрөлд)."""
    sc.cosmos()
    from cosmos_sc import rules as cr
    from cosmos_sc.models import Quote, QuoteLine
    lines = [QuoteLine(i["line"], i["name"], i["spec"], float(i["qty"]), float(i["price"]), 0, warranty=r["warranty"])
             for i in items]
    f = cr.check_contract_required(Quote(r["supplier"], [], "", None, None, lines, 0, 0, 0, 0,
                                         payment_terms=r["pay_terms"] or "—"))
    return f.message if f.data["required"] else None


def sheet(con, r, items, signers, approvals, draft_note, checks):
    """Банкны «Тусгай нөхцөлөөр худалдан авах шийдвэр» загварыг бөглөсөн xlsx (bytes)."""
    a = assess(con, r, items)
    from cosmos_sc import agent, rules as cr
    from cosmos_sc.models import Approver, Decision
    from cosmos_sc.sheet import fill_sheet
    lines, ex_vat, vat, incl = cr.build_sheet_lines(a["quote"])
    d = Decision(request=a["request"], quote=a["quote"], evidence=a["evidence"], condition=a["cond"],
                 justification=r["justification"], sheet_lines=lines, amount_ex_vat=ex_vat, vat=vat, amount_incl_vat=incl,
                 payment_terms=r["pay_terms"], delivery=r["delivery"], warranty=r["warranty"],
                 approvers=[Approver(order=n, role=role, action="Батлах", sheet_row=row, name=name)
                            for n, (row, role, name) in enumerate(signers, 1)],
                 findings=[], decision_date=date.today(), blockers=draft_note, checks=checks, approvals=approvals)
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, "sheet.xlsx")
        fill_sheet(agent.TEMPLATE, d, out)
        with open(out, "rb") as fh:
            return fh.read()
