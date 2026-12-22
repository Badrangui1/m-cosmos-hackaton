"""Turn the agent's findings into issue cards a person can act on without reading the files.

Each card answers four questions in this order:
  what is wrong        title + answer (the agent's conclusion in one sentence)
  where it is written  evidence: the exact sentence (PDF page) or row (Excel), highlighted
  what it should be    compare: required vs found, and the journal clause text
  what to do now       actions

Two levels only:
  fix    red    — the decision cannot go ahead until this is solved
  check  yellow — the agent has an answer; a glance at the quoted text confirms it
Things that are not about the case (e.g. the AI step was skipped) go to `notes`.
"""
from __future__ import annotations

import os
import re
from datetime import date

from . import locate
from .locate import lit

FIX, CHECK = "fix", "check"

# condition gap code -> level and where to look in the letter / contract
GAP = {
    "issuer_unknown":   (FIX,   [r"subsidiary of", r"manufacturer"]),
    "territory":        (FIX,   [r"\(\W*Territory\W*\)", r"territor"]),
    "beneficiary":      (FIX,   [r"certify that", r"hereby"]),
    "letter_expired":   (FIX,   [r"valid until", r"valid (?:through|till)", r"хүчинтэй"]),
    "product_missing":  (FIX,   [r"SCHEDULE", r"Products"]),
    "product_unlisted": (CHECK, [r"SCHEDULE", r"Products"]),
    "not_exclusive":    (CHECK, [r"other authori[sz]ed", r"may also be supplied", r"non-?exclusive",
                                 r"one of (?:our|the) authori[sz]ed", r"authori[sz]ed (?:reseller|partner|dealer|distributor)"]),
    "party_mismatch":   (FIX,   []),
    "owner_mismatch":   (FIX,   []),
    "contract_expired": (FIX,   [r"хүчинтэй", r"дуусна", r"valid"]),
    "price_rise":       (FIX,   [r"\d+\s*%", r"үнэ"]),
    "memo_quantify":    (CHECK, [r"эрсдэл", r"зогс", r"гэмт", r"доголдол"]),
    "same_goods_check": (CHECK, [r"сэлбэг", r"загвар", r"model", r"нийлүүл"]),
    "extension_check":  (CHECK, [r"сунга", r"нэмэлт гэрээ", r"хугацаа"]),
    "no_memo":          (FIX,   []),
    "no_evidence":      (FIX,   []),
}

TITLES = {
    "issuer_unknown":   "Албан бичгийг үйлдвэрлэгч гаргасан нь нотлогдоогүй",
    "territory":        "Албан бичиг Монголыг хамраагүй",
    "beneficiary":      "Албан бичигт өөр компанийн нэр бичигдсэн",
    "letter_expired":   "Албан бичгийн хугацаа дууссан",
    "product_missing":  "Худалдан авах бараа албан бичгийн жагсаалтад алга",
    "product_unlisted": "Дагалдах бараа албан бичгийн жагсаалтад шууд нэрлэгдээгүй",
    "not_exclusive":    "Эрх бүхий борлуулагч цөөн эсэхийг ХА мэргэжилтэн үнэлнэ",
    "party_mismatch":   "Гэрээний тал үнийн санал өгсөн компани биш",
    "owner_mismatch":   "Төслийн захиалагчийн заасан нийлүүлэгч өөр",
    "contract_expired": "Үндсэн гэрээний хугацаа дууссан",
    "price_rise":       "Үнэ гэрээнд заасан хязгаараас их өссөн",
    "memo_quantify":    "Яаралтай байдлын эрсдэлийг тоогоор илэрхийлээгүй",
    "same_goods_check": "Анх нийлүүлсэн бараатай ижил эсэхийг шалгах",
    "extension_check":  "Гэрээг нэмэлт гэрээгээр сунгах боломжийг шалгах",
    "no_memo":          "Яаралтай гэдгийг нотлох албан бичиг алга",
    "no_evidence":      "Тусгай нөхцөлийг нотлох баримт алга",
}

CLAUSE_FOR = {"memo_quantify": ("3.6", "1"), "no_memo": ("3.7", ""), "same_goods_check": ("3.6", "3"),
              "extension_check": ("3.6", "4"), "contract_expired": ("3.6", "4"), "price_rise": ("3.6", "4"),
              "owner_mismatch": ("3.6", "5"), "party_mismatch": ("3.6", "3"), "no_evidence": ("3.7", "")}


def _m(x) -> str:
    return "—" if x is None else f"{x:,.0f}₮"


def _d(x) -> str:
    if isinstance(x, date):
        return x.strftime("%Y.%m.%d")
    return str(x or "?")


def _rule(clause: str, row: str = "") -> dict | None:
    text = locate.clause_text(clause, row)
    return {"clause": clause, "text": text} if text else None


def _ev(loc, role):
    if not loc:
        return None
    return {**loc, "role": role}


def _card(level, title, answer="", evidence=(), compare=(), actions=(), rule=None, check="", code="",
          columns=("Шаардлага", "Баримтад")):
    return {"level": level, "title": title, "answer": answer,
            "evidence": [e for e in evidence if e], "compare": [c for c in compare if c],
            "columns": list(columns), "actions": [a for a in actions if a], "rule": rule,
            "check": check, "code": code}


# ---------------------------------------------------------------- per check

def _quote_line_loc(quote, line_no):
    line = next((l for l in quote.lines if l.no == line_no), None)
    if not line:
        return None
    return _ev(locate.find_row(quote.source_file, line.no, line.name), "Үнийн санал")


def _validity_loc(quote):
    """'Огноо: 10/20/2026' and 'ХҮЧИНТЭЙ ХУГАЦАА: 14 Хоног' as one snippet."""
    path = quote.source_file
    if path.lower().endswith(".pdf"):
        date_loc = locate.find_in_pdf(path, [r"огноо\W*[\d./-]+"], exact=True)
        valid = locate.find_in_pdf(path, [r"хүчинтэй\s+хугацаа\W*\d+\s*\w+"], exact=True)
        if valid:
            if date_loc:
                valid["text"] = f"{date_loc['text']} … {valid['text']}"
            return _ev(valid, "Үнийн санал")
    return _ev(locate.find(path, [r"хүчинтэй", r"valid", r"огноо"]), "Үнийн санал")


def _purpose_loc(request):
    return _ev(locate.find(request.source_file, [r"зориулалт", r"purpose"]), "Даалгавар")


STATUS_LABEL = {"approved": "Батлагдсан", "returned": "Буцаасан", "switched": "Шилжүүлсэн",
                "blocked": "Хүлээгдэж буй", "stopped": "Зогссон"}


def from_findings(ctx) -> list[dict]:
    request, quote, today = ctx["request"], ctx["quote"], ctx["today"]
    cards = []
    math = [f for f in ctx["findings"] if f.check == "check_math" and f.severity == "flag"]
    if math:
        rows = []
        for f in math:
            d = f.data
            label = f"{d['line']}-р мөр" if "line" in d else "Нийт дүн"
            rows.append({"label": label, "need": _m(d.get("expected")), "have": _m(d.get("printed"))})
        locs = []
        for f in math:
            if "line" in f.data:
                loc = _quote_line_loc(quote, f.data["line"])
                if loc:   # highlight the wrong amount, not the product name
                    printed = f"{f.data['printed']:,.2f}"
                    loc["mark"] = printed if printed in loc["text"] else f"{f.data['printed']:,.0f}"
                locs.append(loc)
        cards.append(_card(FIX, "Үнийн саналын тооцоо буруу",
                           "Тоо × нэгж үнэ эсвэл нийлбэр саналд бичигдсэнтэй таарахгүй байна.",
                           locs or [_ev(locate.file_ref(quote.source_file), "Үнийн санал")], rows,
                           ["Нийлүүлэгчээс засварласан үнийн санал авах."], _rule("8.4"), "check_math",
                           columns=("Зөв дүн", "Саналд")))

    for f in ctx["findings"]:
        if f.severity == "ok" or f.check == "check_math":
            continue
        d = f.data or {}
        c = f.check

        if f.message.startswith("Алдаа:"):
            cards.append(_card(FIX, f"Агент {c} алхмыг гүйцэтгэж чадсангүй", f.message, [], [],
                               ["Файл зөв (PDF эсвэл Excel, гэмтээгүй) эсэхийг шалгаад дахин оруулна уу."], None, c))

        elif c == "read_quote":
            cards.append(_card(FIX, f.message.split(":")[0].rstrip("."), f.message,
                               [_ev(locate.file_ref(quote.source_file), "Үнийн санал")], [],
                               d.get("actions") or ["Нийлүүлэгчээс нэр, бараа, үнэ бүхий бүрэн үнийн санал авах."],
                               _rule("3.7"), c))

        elif c == "price_history":
            rows = [{"label": f"{h['line']}. {h['name'][:40]}",
                     "need": f"{_m(h['then'])} ({h['number']}, {h['date']}, {h['supplier']})",
                     "have": f"{_m(h['now'])} ({'+' if (h['change_pct'] or 0) > 0 else ''}{h['change_pct']}%)"}
                    for h in d.get("hits", [])]
            cards.append(_card(CHECK, "Өмнө авснаас үнэ өндөр", f.message, [], rows,
                               ["Нийлүүлэгчээс өмнөх үнээр тохиролцох эсвэл үнийн өсөлтийн үндэслэл авах."],
                               _rule("9.4.4"), c, columns=("Өмнө (архив)", "Одоо")))

        elif c == "precedent":
            rows = [{"label": f"{p.get('archive_number') or p['date']} · {p.get('supplier') or '?'}",
                     "need": f"{STATUS_LABEL.get(p['status'], p['status'])}"
                             + (f" — {p['condition']}" if p.get("condition") else ""),
                     "have": ((p.get("returned_by") or {}).get("comment") or p.get("outcome") or "")[:160]
                             + f" ({', '.join(p.get('why') or [])})"}
                    for p in d.get("cases", [])]
            cards.append(_card(CHECK, "Өмнөх ижил худалдан авалтаас анхаарах зүйл", " ".join(d.get("points", [])),
                               [], rows,
                               ["Өмнөх буцаалт, шилжүүлэлтийн шалтгаан энэ худалдан авалтад шийдэгдсэн эсэхийг ТАЙЛБАР-т бичих.",
                                "Ялгаатай шийдвэр гаргах бол яагаад гэдгийг тэмдэглэх."],
                               None, c, columns=("Өмнөх шийдвэр", "Шалтгаан")))

        elif c == "check_validity":
            loc = _validity_loc(quote)
            if f.severity == "flag":
                cards.append(_card(FIX, f"Үнийн саналын хугацаа {d.get('days_expired')} хоногийн өмнө дууссан",
                                   f"Санал {_d(d.get('quote_date'))}-нд гарсан, {quote.validity_days} хоног хүчинтэй.",
                                   [loc], [{"label": "Хүчинтэй байх ёстой", "need": f"{_d(today)} хүртэл",
                                            "have": f"{d.get('expires')} хүртэл"}],
                                   ["Нийлүүлэгчээс шинэ огноотой үнийн санал авах."], _rule("8.4"), c))
            else:
                cards.append(_card(CHECK, "Үнийн саналын огноо эсвэл хүчинтэй хугацаа олдсонгүй", f.message,
                                   [loc or _ev(locate.file_ref(quote.source_file), "Үнийн санал")], [],
                                   ["Саналын огноо, хүчинтэй хугацааг нийлүүлэгчээс тодруулах."], _rule("8.4"), c))

        elif c == "check_scope":
            extra = [l for l in quote.lines if l.no in d.get("extra_lines", [])]
            if d.get("missing"):
                cards.append(_card(FIX, "Захиалсан зүйл үнийн саналд алга",
                                   f"Даалгаварт байгаа {', '.join(d['missing'])} саналын аль ч мөрөнд таарсангүй.",
                                   [_purpose_loc(request), _ev(locate.file_ref(quote.source_file), "Үнийн санал")],
                                   [{"label": "Захиалсан", "need": "; ".join(d["missing"]),
                                     "have": "; ".join(l.name for l in quote.lines)}],
                                   ["Санал дутуу эсэхийг шалгаж, нийлүүлэгчээс бүрэн санал авах.",
                                    "Эсвэл бараа өөр нэрээр бичигдсэн бол хүсэлтийг засах."], _rule("5.3"), c))
            elif extra:
                extra_sum = d.get("extra_subtotal", 0)
                cards.append(_card(CHECK, f"Захиалгад ороогүй {len(extra)} мөр саналд байна",
                                   f"{', '.join(l.name for l in extra)} — {_m(extra_sum)}. "
                                   f"Хасвал нийт дүн {_m(quote.total - extra_sum)} болно.",
                                   [_purpose_loc(request)] + [_quote_line_loc(quote, l.no) for l in extra],
                                   [{"label": "Захиалга", "need": request.purpose,
                                     "have": "; ".join(f"{l.no}. {l.name} ({_m(l.total)})" for l in extra)}],
                                   [f"Захиалагч нэгжээс ({request.preparer or 'бэлтгэсэн ажилтан'}) энэ мөр хэрэгтэй эсэхийг асуух.",
                                    "Хэрэггүй бол нийлүүлэгчээр хасуулж шинэ санал авах."], _rule("5.3"), c))

        elif c == "check_budget":
            loc = _ev(locate.find(request.source_file, [r"ТӨСӨВТ ДҮН", r"төсөв"]), "Даалгавар")
            src = f"Төсвийн мөр: {d['budget_line']}" if d.get("budget_line") else "Хүсэлтийн НИЙТ ТӨСӨВТ ДҮН"
            if d.get("budget") is not None:
                cards.append(_card(FIX, f"Төсвөөс {_m(d['amount'] - d['budget'])} хэтэрсэн", src,
                                   [loc], [{"label": "Төсөв", "need": f"≤ {_m(d['budget'])}", "have": _m(d["amount"])}],
                                   ["Нийлүүлэгчтэй үнэ тохиролцох, эсвэл ТУЗ-өөр шийдвэрлүүлэх (4.3)."], _rule("4.3"), c))
            else:
                cards.append(_card(FIX if f.severity == "flag" else CHECK,
                                   "Төсөвгүй худалдан авалт" if d.get("unbudgeted") else "Төсөв тодорхойгүй",
                                   f.message, [loc], [],
                                   ["Төсвийн мөрийг Санхүүгээс тодруулах; төсөвгүй бол ТУЗ шийдвэрлэнэ (4.3)."],
                                   _rule("4.3"), c))

        elif c == "check_master_contract":
            cards.append(_card(FIX, f"{d.get('category', 'Энэ ангилалд')} мастер гэрээ байгаа", f.message, [],
                               [{"label": "Нийлүүлэгч", "need": f"{d.get('contract_supplier')} ({d.get('contract_id')})",
                                 "have": quote.supplier}],
                               [f"{d.get('contract_supplier')}-ээс авах, эсвэл өөр нийлүүлэгчээс авах үндэслэл, "
                                "эрх бүхий зөвшөөрөл авах."], _rule("9.4.3"), c))

        elif c == "check_contract_required" and f.severity != "ok":
            cards.append(_card(CHECK, "Төлбөрийн нөхцөл үнийн саналд алга", f.message,
                               [_ev(locate.file_ref(quote.source_file), "Үнийн санал")], [],
                               ["Нийлүүлэгчээс төлбөрийн нөхцөл тодруулах (урьдчилгаатай бол гэрээ заавал, 9.3.6)."],
                               _rule("9.3"), c))

        elif c == "check_approver_conflict":
            cards.append(_card(CHECK, "Батлах эрх: журам, эрх шилжүүлэх матриц өөр",
                               f"Агент матрицын дагуу {', '.join(d.get('matrix_roles') or ['?'])}-оор батлуулахаар бэлтгэсэн.",
                               [], [{"label": "Батлах", "need": f"Журам 4.2: {d.get('journal_role')}",
                                     "have": f"Матриц: {', '.join(d.get('matrix_roles') or ['заагаагүй'])}"}],
                               ["ХА хянагч матриц (ГЗ-ын 4.1-ийн тушаал) хүчинтэй эсэхийг баталгаажуулах."],
                               _rule("4.2", "Тусгай нөхцөл"), c))
    return cards


# ---------------------------------------------------------------- condition gaps

def from_condition(ctx) -> list[dict]:
    cond, quote, request, evidence = ctx["cond"], ctx["quote"], ctx["request"], ctx["evidence"]
    if cond is None:
        return []
    cards = []
    for g in cond.details:
        code = g["code"]
        level, patterns = GAP.get(code, (CHECK, []))
        ev = evidence[g["ev"]] if g.get("ev") is not None and g["ev"] < len(evidence) else None
        path = ev.source_file if ev else ""
        role = "Нотлох баримт"
        extra = [lit(g[k]) for k in ("beneficiary", "issuer", "territory") if g.get(k)]
        loc = _ev(locate.find(path, patterns + extra), role) or _ev(locate.file_ref(path), role)
        compare, actions, answer = [], [], g["text"]
        clause, row = CLAUSE_FOR.get(code, ("3.6", str(cond.condition_no or "")))

        if code == "not_exclusive":
            # 3.6 condition 2 covers "a limited number of official authorised suppliers", not
            # only a sole one. The letter proves the supplier is official; whether "limited"
            # holds is a judgement for the procurement specialist, so this is yellow, not red.
            level = CHECK
            found = loc and loc.get("mark") and "authori" in loc["mark"].lower()
            answer = (f"{g.get('beneficiary')} нь {g.get('issuer') or 'үйлдвэрлэгч'}-ийн албан ёсны эрх бүхий "
                      "нийлүүлэгч мөн. Албан бичигт онцгой эрх гэж бичээгүй"
                      + (", бусад эрх бүхий борлуулагч ч байж болно." if found else ".")
                      + " 3.6-ийн 2-р нөхцөл «албан ёсны эрх бүхий нийлүүлэгчийн тоо хязгаарлагдмал» "
                        "бол хангана — үүнийг ХА мэргэжилтэн үнэлж, үндэслэлээ бичиж батална.")
            compare = [{"label": "3.6, 2-р нөхцөл", "need": "Цорын ганц эсвэл цөөн тооны албан ёсны эрх бүхий нийлүүлэгч",
                        "have": "Албан ёсны эрх бүхий нийлүүлэгч; онцгой эрх гэж заагаагүй"}]
            fallback = cond.fallback_method or ctx.get("method") or "Харьцуулалт"
            actions = [f"ХА мэргэжилтэн: Монголд {g.get('issuer') or 'үйлдвэрлэгч'}-ийн эрх бүхий борлуулагч хэд "
                       "байгааг (вэб, өмнөх худалдан авалт) тодруулаад, цөөн бол үнэлгээгээ бичиж зөвшөөрнө.",
                       f"Цөөн биш гэж үзвэл {fallback} аргаар явуулна: 3 ба түүнээс дээш нийлүүлэгчээс санал авна (3.4)."]
            row = "2"
        elif code == "beneficiary":
            compare = [{"label": "Компани", "need": f"{g.get('supplier')} ({', '.join(g.get('aliases') or [])})",
                        "have": g.get("beneficiary") or "?"}]
            actions = ["Нийлүүлэгчээс уг компани мөн гэдгийг нотлох баримт (улсын бүртгэл, англи нэр) авах.",
                       "Өөр компани бол тухайн нийлүүлэгчийн нэр дээрх албан бичиг шаардах."]
        elif code == "territory":
            compare = [{"label": "Нутаг дэвсгэр", "need": "Монгол", "have": g.get("territory") or "заагаагүй"}]
            actions = ["Монголыг хамарсан албан бичиг авах."]
        elif code == "letter_expired":
            compare = [{"label": "Хүчинтэй", "need": f"{g.get('today')}-ээс хойш", "have": f"{g.get('valid_until')} хүртэл"}]
            actions = ["Үйлдвэрлэгчээс шинэчилсэн албан бичиг авах."]
        elif code == "issuer_unknown":
            compare = [{"label": "Илгээгч", "need": "Үйлдвэрлэгч эсвэл түүний охин компани",
                        "have": g.get("issuer") or "?"}]
            actions = ["Үйлдвэрлэгчийн өөрийн албан бичиг, эсвэл илгээгч нь охин компани гэдгийг нотлох баримт авах."]
        elif code in ("product_missing", "product_unlisted"):
            sched = g.get("schedule") or []
            shown = "; ".join(sched[:6]) + (f" … (нийт {len(sched)} ангилал)" if len(sched) > 6 else "")
            compare = [{"label": f"{g.get('line')}-р мөр", "need": g.get("product"),
                        "have": "Жагсаалт: " + (shown or "хоосон")}]
            actions = (["Уг барааг хамарсан албан бичиг авах."] if code == "product_missing" else
                       ["Дагалдах бараа гэж үзэж болох эсэхийг ХА мэргэжилтэн шийдэх."])
            loc = _quote_line_loc(quote, g.get("line")) or loc
            loc2 = _ev(locate.find(path, [r"SCHEDULE"]), role)
            cards.append(_card(level, TITLES[code], g["text"], [loc, loc2], compare, actions,
                               _rule(clause, row), "classify_condition", code))
            continue
        elif code == "price_rise":
            compare = [{"label": "Үнэ", "need": f"≤ {_m(g.get('max_allowed'))} (+{g.get('cap'):g}%)",
                        "have": f"{_m(g.get('now'))} (+{g.get('rise')}%)"}]
            actions = [f"Нийлүүлэгчтэй {_m(g.get('max_allowed'))}-өөс ихгүй үнээр тохиролцох.",
                       "Эсвэл үнийн өсөлтийн үндэслэлийг бичгээр авах."]
        elif code in ("party_mismatch", "owner_mismatch"):
            compare = [{"label": "Компани", "need": g.get("supplier"), "have": g.get("beneficiary") or "?"}]
            actions = ["Баримтад заасан компани, үнийн санал өгсөн компани нэг эсэхийг тодруулах."]
        elif code == "contract_expired":
            actions = ["Гэрээ дуусахаас өмнө нэмэлт гэрээ байгуулах, эсвэл шинээр худалдан авалт зарлах."]
        elif code == "memo_quantify":
            actions = ["Албан бичигт үйл ажиллагаа хэр удаан, ямар хэмжээгээр доголдохыг тоогоор нэмүүлэх."]
        elif code == "same_goods_check":
            actions = ["Үнийн саналын бараа анх нийлүүлсэн тоног төхөөрөмжийн загвартай таарч буйг шалгах."]
        elif code == "extension_check":
            actions = ["Гэрээнд нэмэлт гэрээгээр сунгах заалт байгаа эсэхийг шалгах."]
        elif code == "no_memo":
            loc = _purpose_loc(request)
            actions = ["Яаралтай байдлыг нотлох албан бичиг (эрсдэл, хугацаатай) хавсаргах."]
        elif code == "no_evidence":
            loc = None
            actions = ["Нотлох баримт (дистрибьютерийн албан бичиг, анхны гэрээ, яаралтай албан бичиг г.м.) оруулах.",
                       f"Байхгүй бол {cond.fallback_method or 'дүнд тохирох'} аргаар явуулна (3.1)."]
        cards.append(_card(level, TITLES.get(code, g["text"]), answer, [loc], compare, actions,
                           _rule(clause, row), "classify_condition", code))

    # gaps with no structured detail (e.g. AI notes)
    known = {g["text"] for g in cond.details}
    has_excl = any(c["code"] == "not_exclusive" for c in cards)
    for text in cond.gaps:
        if text in known:
            continue
        if has_excl and ("бусад эрх бүхий" in text or "онцгой эрх" in text):
            continue
        cards.append(_card(CHECK, text if len(text) < 90 else text[:88] + "…", text, [], [], [], None,
                           "ai_review" if text.startswith("AI") else "classify_condition"))
    return cards


# ---------------------------------------------------------------- every evidence file

KIND_MN = {"distributor_letter": "Дистрибьютерийн албан бичиг", "exclusivity": "Онцгой эрхийн албан бичиг",
           "original_contract": "Анхны гэрээ", "emergency_memo": "Яаралтай байдлын албан бичиг",
           "project_owner_letter": "Төслийн захиалагчийн албан бичиг", "other": "Танигдаагүй баримт"}
CONF_MN = {"high": "өндөр", "medium": "дунд", "low": "бага"}
LEVEL_BY_CONF = {"high": "ok", "medium": "ask", "low": "flag"}


def evidence_status(ctx) -> list[dict]:
    """One line per uploaded evidence file: what it is and what it proved (or why not)."""
    evidence, cond = ctx.get("evidence") or [], ctx.get("cond")
    failed = ctx.get("evidence_failed") or {}
    paths = list(ctx.get("evidence_files") or [e.source_file for e in evidence])
    out = []
    for path in paths:
        shown = re.sub(r"^(evidence|sanal|task)_", "", os.path.basename(path))   # web storage prefix
        row = {"file": shown, "path": os.path.abspath(path) if path else "",
               "kind": "", "used": False}
        ev = next((e for e in evidence if e.source_file == path), None)
        if ev is None:
            row.update(level="flag", kind="Уншигдаагүй",
                       text=f"Файлыг уншиж чадсангүй: {failed.get(path, 'алдаа')}. Гэмтээгүй PDF дахин оруулна уу.")
            out.append(row)
            continue
        i = evidence.index(ev)
        row["kind"] = KIND_MN.get(ev.kind, ev.kind)
        who = " → ".join(x for x in (ev.issuer, ev.beneficiary) if x)
        valid = f", {_d(ev.valid_until)} хүртэл" if ev.valid_until else ""
        row["detail"] = f"{who}{valid}" if who else ""
        mine = [c for c in (getattr(cond, "candidates", None) or []) if c["ev"] == i]
        if not ev.text_chars:
            row.update(level="ask", text="Текстгүй (скан) PDF тул агент уншиж чадсангүй. Текст давхаргатай "
                                         "хувилбар оруулах эсвэл ХА мэргэжилтэн нүдээр шалгана.")
        elif cond is not None and cond.condition_no and cond.evidence_index == i and cond.confidence != "low":
            row.update(level=LEVEL_BY_CONF.get(cond.confidence, "ask"), used=True,
                       text=f"Нөхцөл {cond.condition_no}-ийг энэ баримтаар тогтоосон (итгэл {CONF_MN.get(cond.confidence)}).")
        elif cond is not None and cond.condition_no and cond.evidence_index == i:
            why = "; ".join(TITLES.get(d["code"], d["code"]) for d in cond.details
                            if GAP.get(d["code"], (CHECK,))[0] == FIX) or "нотолгоо хангалтгүй"
            row.update(level="flag", text=f"Хамгийн ойр баримт боловч нөхцөл {cond.condition_no}-ийг "
                                          f"тогтоож чадсангүй — {why}.")
        elif mine:
            best = sorted(mine, key=lambda c: {"high": 0, "medium": 1, "low": 2}[c["confidence"]])[0]
            why = "; ".join(TITLES.get(g, g) for g in best["gaps"] if GAP.get(g, (CHECK,))[0] == FIX) or \
                  "өөр баримт илүү хүчтэй"
            row.update(level="ask", text=f"Ашиглаагүй: нөхцөл {best['condition_no']}, итгэл "
                                         f"{CONF_MN.get(best['confidence'])} — {why}.")
        elif ev.kind == "other":
            row.update(level="ask", text="Тусгай нөхцөлийн баримт гэж танигдсангүй (дистрибьютер, онцгой эрх, "
                                         "анхны гэрээ, яаралтай байдал, төслийн захиалагчийн албан бичиг биш).")
        else:
            row.update(level="ask", text=f"{row['kind']} гэж танигдсан боловч энэ худалдан авалтад аль нөхцөлд "
                                         "ч хамаарсангүй.")
        out.append(row)
    return out


def from_evidence(status: list[dict]) -> list[dict]:
    """One yellow card when some uploaded evidence files were not used, so nobody misses them."""
    if not any(s["used"] for s in status):
        return []   # nothing proved the condition: the condition's own red cards already say so
    idle = [s for s in status if not s["used"] and s["level"] != "flag"]
    if not idle:
        return []
    return [_card(CHECK, f"{len(idle)} нотлох баримт ашиглагдаагүй",
                  "Агент эдгээр файлыг уншиж шалгасан боловч нөхцөлийг тогтооход ашиглаагүй.",
                  [{"file": s["file"], "where": s["kind"], "text": s["text"], "path": s["path"],
                    "role": "Нотлох баримт"} for s in idle], [],
                  ["Файл зөв оруулагдсан эсэхийг шалгах; хэрэггүй бол хасах."], None, "read_evidence",
                  "evidence_unused")]


# ---------------------------------------------------------------- all together

def _merge_same(cards: list[dict]) -> list[dict]:
    """One card per gap code: two accessories missing from the schedule are one thing to check."""
    out, by_code = [], {}
    for c in cards:
        key = (c["code"], c["level"]) if c["code"] else None
        if key is None or key not in by_code:
            out.append(c)
            if key:
                by_code[key] = c
            continue
        m = by_code[key]
        m["answer"] = f"{m['answer']} {c['answer']}".strip()
        seen = {(e.get("path"), e.get("text")) for e in m["evidence"]}
        m["evidence"] += [e for e in c["evidence"] if (e.get("path"), e.get("text")) not in seen]
        m["compare"] += c["compare"]
        m["actions"] += [a for a in c["actions"] if a not in m["actions"]]
    return out

def build(ctx) -> dict:
    """{"verdict", "fix", "check", "cards", "notes"} for the result page, the log and the CLI."""
    cards = []
    status = evidence_status(ctx)
    if ctx.get("request") is not None and ctx.get("quote") is not None:
        cards = from_condition(ctx) + from_findings(ctx) + from_evidence(status)
    else:
        cards = [_card(FIX, "Хүсэлт эсвэл үнийн санал уншигдсангүй", ctx.get("outcome", ""), [], [],
                       ["Даалгаврын Excel болон үнийн саналаа дахин оруулна уу."])]
    cards = _merge_same(cards)
    order = {FIX: 0, CHECK: 1}
    cards.sort(key=lambda c: order[c["level"]])
    for i, c in enumerate(cards, 1):
        c["id"] = f"i{i}"
        for e in c["evidence"]:
            e["path"] = os.path.abspath(e["path"]) if e.get("path") else ""

    fix = sum(1 for c in cards if c["level"] == FIX)
    check = len(cards) - fix
    cond = ctx.get("cond")
    gated = any(f.check == "proof_gate" for f in ctx.get("findings", []))
    method = (cond.fallback_method if cond else None) or ctx.get("method") or "Харьцуулалт"
    if cond is None or cond.condition_no is None or cond.confidence == "low":
        verdict = f"Тусгай нөхцөл тогтоогдсонгүй. Доорх зүйлийг шийдэх эсвэл {method} аргаар явуулна."
    elif fix:
        verdict = f"Тусгай нөхцөл тогтсон. Батлуулахын өмнө {fix} зүйл шийдэх шаардлагатай."
    elif gated:
        verdict = (f"Тусгай нөхцөл {cond.condition_no}: албан ёсны нийлүүлэгч нотлогдсон. Борлуулагч цөөн эсэхийг "
                   f"ХА мэргэжилтэн үнэлж батлана, эсвэл {method} аргаар явуулна.")
    elif check:
        verdict = f"Тусгай нөхцөл тогтсон. {check} зүйлийг доорх ишлэлээр нүдээр шалгахад хангалттай."
    else:
        verdict = "Бүх шалгалт зөв. Шийдвэрийн хуудсыг татаж гарын үсэгт оруулна уу."
    # the decision pool: what was decided for similar purchases before
    prec = ctx.get("precedent") or {}
    cases = prec.get("cases") or []
    if cases:
        by = {}
        for p in cases:
            by.setdefault(STATUS_LABEL.get(p["status"], p["status"]).lower(), []).append(
                p.get("archive_number") or p.get("date") or "")
        verdict += (" Өмнөх ижил төстэй " + str(len(cases)) + " худалдан авалт: "
                    + ", ".join(f"{len(v)} {k} ({', '.join(v)})" for k, v in by.items()) + ".")
        if prec.get("suggestion") and gated:
            verdict += f" {prec['suggestion']['from']}-д ХА мэргэжилтний өгсөн үнэлгээг эхлэл болгож болно."
    return {"verdict": verdict, "fix": fix, "check": check, "cards": cards, "notes": ctx.get("notes", []),
            "evidence": status}


def print_cards(review: dict):
    """Plain-text cards for the console."""
    print("\n" + review["verdict"])
    if review.get("evidence"):
        mark = {"ok": "✓", "ask": "?", "flag": "✗"}
        print(f"\nНотлох баримт ({len(review['evidence'])} файл):")
        for s in review["evidence"]:
            print(f"   {mark.get(s['level'], '-')} {s['file']} — {s['kind']}: {s['text']}")
    for c in review["cards"]:
        tag = "ШИЙДЭХ" if c["level"] == FIX else "ШАЛГАХ"
        print(f"\n[{tag}] {c['title']}")
        if c["answer"]:
            print(f"   {c['answer']}")
        for e in c["evidence"]:
            print(f"   ▸ {e['file']} · {e['where']}" + (f": “{e['text']}”" if e.get("text") else ""))
        need, have = c["columns"]
        for r in c["compare"]:
            print(f"   {r['label']}: {need.lower()} {r['need']} | {have.lower()} {r['have']}")
        for a in c["actions"]:
            print(f"   → {a}")
        if c["rule"]:
            print(f"   Журам {c['rule']['clause']}: {c['rule']['text'][:160]}")
    for n in review["notes"]:
        print(f"\n(i) {n}")
