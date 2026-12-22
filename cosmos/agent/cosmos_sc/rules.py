"""Business rules for special-conditions (Тусгай нөхцөл) purchases.

Pure functions: they take the shared dataclasses from models.py and return
Findings / results. No file IO. Clause numbers refer to the procurement journal
(procedures/02_hudaldan_avaltiin_uil_ajillagaanii_juram.md).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

from .models import (
    VAT_RATE, Approver, ConditionResult, Evidence, Finding, Quote, QuoteLine,
    Request, SheetLine,
)

MONEY_TOLERANCE = 1.0  # 1₮

# Journal 3.1 thresholds (VAT incl.)
DIRECT_MAX = 5_000_000
COMPARISON_MAX = 300_000_000

# Journal 3.6 table — exact names as they appear on the decision sheet
CONDITION_NAMES = {
    1: "Компанийн болон төслийн хэвийн үйл ажиллагаа алдагдах",
    2: "Нийлүүлэгч хязгаарлагдмал (1 нийлүүлэгчтэй бол)",
    3: "Анхны нийлүүлэгч",
    4: "Анхны гэрээлэгч",
    5: "Төслийн захиалагчийн шаардлага",
}

# Small keyword table (Mongolian + English). A word matches a keyword when the
# word starts with it, so "өнгөт" also matches "өнгөтийг", "mono" matches "monochrome".
CONCEPTS = {
    "color":    ["өнгөт", "color", "colour"],
    "mono":     ["хар", "mono", "monochrome", "black"],
    "printer":  ["принтер", "printer", "copier", "хувилагч", "mfp", "multifunction", "imagerunner", "imageforce"],
    "software": ["software", "программ", "лиценз", "license", "subscription", "uniflow"],
    "scanner":  ["scanner", "сканнер", "скан"],
    "laptop":   ["laptop", "notebook", "зөөврийн"],
    "server":   ["server", "сервер"],
    "firewall": ["firewall", "ngfw", "utm", "utp"],
    "toner":    ["toner", "тонер", "хор", "cartridge", "картриж"],
}

# Which concepts point to which words in a distributor letter's product schedule.
# "certain" = the category clearly names the product; "likely" = an umbrella category.
CATEGORY_HINTS = {
    "printer":  (["copier", "printer", "multifunction"], "certain"),
    "scanner":  (["scanner"], "certain"),
    "server":   (["server"], "certain"),
    "firewall": (["firewall", "network security"], "certain"),
    "toner":    (["toner", "cartridge", "consumables"], "certain"),
    "software": (["software", "solution", "workspace"], "likely"),
}

URGENT_WORDS = ["яаралтай", "гэнэтийн", "осол", "гамшиг", "цар тахал", "emergency", "urgent"]
SPARE_WORDS = ["сэлбэг", "засвар", "эд анги", "spare", "repair", "parts"]
EXTENSION_WORDS = ["сунгах", "нэмэлт гэрээ", "extension", "extend"]

# Journal 9.3 — written contract required
MACHINE_WORDS = ["машин", "тоног төхөөрөмж", "принтер", "хувилагч", "printer", "copier",
                 "multifunction", "device", "machine", "reader", "уншигч", "server", "сервер", "компьютер"]
SOFTWARE_WORDS = CONCEPTS["software"] + ["cloud"]
ADVANCE_WORDS = ["урьдчилгаа", "урьдчилж", "advance", "prepay", "prepaid"]

LEGAL_SUFFIXES = ["ххк", "хк", "llc", "ltd", "inc", "co", "pte", "company"]


# ---------------------------------------------------------------- helpers

def _words(text: str) -> list[str]:
    return re.findall(r"\w+", (text or "").lower())


def _concepts_in(text: str) -> set[str]:
    """Concepts from CONCEPTS whose keywords appear in text."""
    words = _words(text)
    found = set()
    for concept, keywords in CONCEPTS.items():
        if any(w.startswith(k) for w in words for k in keywords):
            found.add(concept)
    return found


def _has_any(text: str, keywords: list[str]) -> bool:
    low = (text or "").lower()
    return any(k in low for k in keywords)


def _norm_name(name: str) -> str:
    """Company name for comparison: lower case, no punctuation/spaces/legal suffix."""
    words = [w for w in _words(name) if w not in LEGAL_SUFFIXES]
    return "".join(words)


CYR_TO_LAT = dict(zip("абвгдеёжзийклмноөпрстуүфхцчшщъыьэюя",
                      ["a", "b", "v", "g", "d", "e", "yo", "j", "z", "i", "i", "k", "l", "m", "n", "o", "o", "p",
                       "r", "s", "t", "u", "u", "f", "kh", "ts", "ch", "sh", "sh", "", "y", "", "e", "yu", "ya"]))
NAME_SIMILARITY = 0.8


def _latin(name: str) -> str:
    """Mongolian Cyrillic company name -> rough Latin spelling, for comparing with the
    English name in a foreign letter ('гринтекмониторинг' -> 'grintekmonitoring')."""
    return "".join(CYR_TO_LAT.get(ch, ch) for ch in name)


def _same_company(name: str, quote: Quote) -> bool:
    """Exact match on the normalised name or an alias; otherwise a close match after
    transliteration ('GreenTech Monitoring LLC' ~ 'Гринтек Мониторинг ХХК')."""
    target = _norm_name(name)
    if not target:
        return False
    names = [_norm_name(n) for n in [quote.supplier] + list(quote.supplier_aliases)]
    if target in names:
        return True
    if len(target) < 6:          # short names: too easy to confuse, exact match only
        return False
    from difflib import SequenceMatcher
    return any(n and SequenceMatcher(None, _latin(n), _latin(target)).ratio() >= NAME_SIMILARITY for n in names)


def _money(x: float) -> str:
    return f"{x:,.0f}₮" if abs(x - round(x)) < 0.005 else f"{x:,.2f}₮"


def _d(x: Optional[date]) -> str:
    return x.strftime("%Y.%m.%d") if x else "?"


def _line_text(line: QuoteLine) -> str:
    return f"{line.name} {line.spec}"


# Words that say nothing about which product is meant.
MATCH_STOPWORDS = {"авах", "хийх", "хийлгэх", "солих", "сунгах", "төхөөрөмж", "ширхэг", "яаралтай",
                   "шинэ", "болон", "улмаас", "зориулалт", "нэмэлт"}


def _match_by_words(item: str, quote: Quote, used: set[int]):
    """Fallback when the item has no known concept (UPS, ATM, core banking...): the unused
    quote line sharing the most words with the item. Words are compared on their first
    5 letters (Mongolian case endings), Latin words also as substrings ('core' ~ 'FinCore')."""
    def stems(text):
        return {w[:5] for w in _words(text) if len(w) >= 3 and not w.isdigit()
                and not any(w.startswith(s) for s in MATCH_STOPWORDS)}
    wanted = stems(item)
    best_no, best_score = None, 0
    for line in quote.lines:
        if line.no in used:
            continue
        words = _words(_line_text(line))
        have = {w[:5] for w in words}
        score = sum(1 for s in wanted
                    if s in have or (s.isascii() and len(s) >= 3 and any(s in w for w in words)))
        if score > best_score:
            best_no, best_score = line.no, score
    return best_no


def match_items(request: Request, quote: Quote) -> tuple[dict[str, int], list[int]]:
    """Map each requested item to a quote line number; return (matches, extra line numbers).

    An item matches a line when every concept in the item (e.g. color + printer)
    is present in the line. Concepts found in the line name count double, so a
    mono copier whose spec mentions "color scanning" still loses to the color one.
    """
    matches: dict[str, int] = {}
    used: set[int] = set()
    line_nos = {l.no for l in quote.lines}
    for item, no in (request.confirmed_matches or {}).items():
        if item in request.requested_items and no in line_nos and no not in used:
            matches[item] = no
            used.add(no)
    for item in request.requested_items:
        if item in matches:
            continue
        wanted = _concepts_in(item)
        best_no, best_score = None, 0
        for line in quote.lines:
            if not wanted or line.no in used:
                continue
            in_name = _concepts_in(line.name)
            in_all = in_name | _concepts_in(line.spec)
            if not wanted <= in_all:
                continue
            score = 2 * len(wanted & in_name) + len(wanted - in_name)
            if score > best_score:
                best_no, best_score = line.no, score
        if best_no is None:
            best_no = _match_by_words(item, quote, used)
        if best_no is not None:
            matches[item] = best_no
            used.add(best_no)
    extras = [l.no for l in quote.lines if l.no not in used]
    return matches, extras


def _main_lines(request: Request, quote: Quote) -> list[QuoteLine]:
    matches, _ = match_items(request, quote)
    nos = set(matches.values())
    return [l for l in quote.lines if l.no in nos]


# ---------------------------------------------------------------- checks

def check_math(quote: Quote) -> list[Finding]:
    """Line totals, subtotal, discount and final total add up (tolerance 1₮)."""
    problems = []
    for line in quote.lines:
        expected = line.qty * line.unit_price
        if abs(expected - line.total) > MONEY_TOLERANCE:
            problems.append(Finding("check_math", "flag",
                f"{line.no}-р мөр: {line.qty:g} × {_money(line.unit_price)} = {_money(expected)}, "
                f"үнийн саналд {_money(line.total)} байна.", "8.4",
                {"line": line.no, "expected": expected, "printed": line.total}))

    lines_sum = sum(l.total for l in quote.lines)
    if abs(lines_sum - quote.subtotal) > MONEY_TOLERANCE:
        problems.append(Finding("check_math", "flag",
            f"Мөрүүдийн нийлбэр {_money(lines_sum)}, үнийн саналын дүн {_money(quote.subtotal)} зөрж байна.",
            "8.4", {"expected": lines_sum, "printed": quote.subtotal}))

    discount = quote.subtotal * quote.discount_pct / 100
    if abs(discount - quote.discount_amount) > MONEY_TOLERANCE:
        problems.append(Finding("check_math", "flag",
            f"Хөнгөлөлт {quote.discount_pct:g}% = {_money(discount)}, үнийн саналд {_money(quote.discount_amount)} байна.",
            "8.4", {"expected": discount, "printed": quote.discount_amount}))

    total = quote.subtotal - quote.discount_amount
    if abs(total - quote.total) > MONEY_TOLERANCE:
        problems.append(Finding("check_math", "flag",
            f"Дүн − хөнгөлөлт = {_money(total)}, үнийн саналын нийт дүн {_money(quote.total)} байна.",
            "8.4", {"expected": total, "printed": quote.total}))

    if problems:
        return problems
    return [Finding("check_math", "ok",
        f"Үнийн саналын тооцоо зөв: {len(quote.lines)} мөр, дүн {_money(quote.subtotal)}, "
        f"хөнгөлөлт {quote.discount_pct:g}%, нийт {_money(quote.total)}.", "8.4",
        {"subtotal": quote.subtotal, "total": quote.total})]


def check_validity(quote: Quote, today: date) -> Finding:
    """Quote date + validity days must not be in the past."""
    if quote.quote_date is None or quote.validity_days is None:
        return Finding("check_validity", "ask",
            "Үнийн саналын огноо эсвэл хүчинтэй хугацаа тодорхойгүй. Нийлүүлэгчээс тодруулна уу.", "8.4")
    expires = quote.quote_date + timedelta(days=quote.validity_days)
    data = {"quote_date": quote.quote_date.isoformat(), "expires": expires.isoformat()}
    if today <= expires:
        left = (expires - today).days
        return Finding("check_validity", "ok",
            f"Үнийн санал {_d(expires)} хүртэл хүчинтэй ({left} хоног үлдсэн).", "8.4", data)
    ago = (today - expires).days
    data["days_expired"] = ago
    return Finding("check_validity", "flag",
        f"Үнийн саналын хугацаа {_d(expires)}-нд дууссан ({ago} хоногийн өмнө). "
        f"Нийлүүлэгчээс шинэчилсэн үнийн санал авна уу.", "8.4", data)


def check_scope(request: Request, quote: Quote) -> Finding:
    """Compare what the unit asked for with what the quote offers."""
    matches, extras = match_items(request, quote)
    missing = [i for i in request.requested_items if i not in matches]
    extra_lines = [l for l in quote.lines if l.no in extras]
    extra_sum = sum(l.total for l in extra_lines)
    data = {"matches": matches, "missing": missing, "extra_lines": extras, "extra_subtotal": extra_sum}

    if missing:
        return Finding("check_scope", "flag",
            f"Захиалсан зүйл үнийн саналд олдсонгүй: {', '.join(missing)}.", "5.3", data)
    if extra_lines:
        names = ", ".join(l.name for l in extra_lines)
        return Finding("check_scope", "ask",
            f"Захиалгад байхгүй нэмэлт {len(extra_lines)} мөр ({names}) нийт {_money(extra_sum)} "
            f"(хөнгөлөлтөөс өмнө). Захиалагч нэгжээр баталгаажуулна уу.", "5.3", data)
    return Finding("check_scope", "ok", "Үнийн санал захиалгатай нийцэж байна.", "5.3", data)


def method_by_amount(amount_incl_vat: float) -> Finding:
    """Default method by amount, journal 3.1."""
    if amount_incl_vat <= DIRECT_MAX:
        method = "Шууд"
    elif amount_incl_vat <= COMPARISON_MAX:
        method = "Харьцуулалт"
    else:
        method = "Тендер"
    return Finding("method_by_amount", "ok",
        f"{_money(amount_incl_vat)} дүнгээр үндсэн арга нь {method}. "
        f"Тусгай нөхцөлөөр авахын тулд 3.6-д заасан нөхцөлийг нотолж, баримтыг хавсаргана (3.7).",
        "3.1", {"method": method})


# ---------------------------------------------------------------- special condition

def _gapper(gaps: list, details: Optional[list], ev_index: Optional[int]):
    """gap(code, text, **facts): add a gap sentence and, if asked, its structured detail."""
    def gap(code, text, front=False, **facts):
        if front:
            gaps.insert(0, text)
        else:
            gaps.append(text)
        if details is not None:
            d = {"code": code, "text": text, "ev": ev_index, **facts}
            details.insert(0, d) if front else details.append(d)
    return gap


def _check_distributor(ev: Evidence, request: Request, quote: Quote, today: date,
                       details: Optional[list] = None, ev_index: Optional[int] = None):
    """Condition 2 checks on one distributor/exclusivity letter.

    Returns (key_checks_passed, reasons, gaps). With details=[] each gap is also
    recorded there as {"code", "text", "ev", ...facts}.
    """
    reasons, gaps = [], []
    gap = _gapper(gaps, details, ev_index)
    ok = True

    if ev.issuer_is_manufacturer:
        reasons.append(f"Албан бичгийг үйлдвэрлэгч {ev.issuer} гаргасан.")
    else:
        ok = False
        gap("issuer_unknown", f"{ev.issuer or 'Илгээгч'} үйлдвэрлэгч эсэх нь тодорхойгүй.", issuer=ev.issuer)

    if _has_any(ev.territory, ["mongolia", "монгол"]):
        reasons.append(f"Хамрах нутаг дэвсгэр: {ev.territory}.")
    else:
        ok = False
        gap("territory", f"Албан бичиг Монголд хамаарахгүй байна ({ev.territory or 'заагаагүй'}).",
            territory=ev.territory)

    if _same_company(ev.beneficiary, quote):
        reasons.append(f"Эрх авсан {ev.beneficiary} нь үнийн санал өгсөн {quote.supplier} мөн.")
    else:
        ok = False
        gap("beneficiary", f"Албан бичигт нэрлэсэн {ev.beneficiary or '?'} нь {quote.supplier}-тэй таарахгүй.",
            beneficiary=ev.beneficiary, supplier=quote.supplier, aliases=list(quote.supplier_aliases))

    if ev.valid_until and ev.valid_until >= today:
        reasons.append(f"Албан бичиг {_d(ev.valid_until)} хүртэл хүчинтэй.")
    else:
        ok = False
        gap("letter_expired", f"Албан бичгийн хүчинтэй хугацаа дууссан эсвэл заагаагүй ({_d(ev.valid_until)}).",
            valid_until=_d(ev.valid_until), today=_d(today))

    # Do the main quoted products fall into the letter's product schedule?
    for line, category, level, is_main in schedule_status(ev, request, quote):
        if level == "ai":
            reasons.append(f"{line.name} → \"{category}\" ангилалд багтана (AI албан бичгээс баталгаажуулсан).")
        elif level == "certain":
            reasons.append(f"{line.name} → \"{category}\" ангилалд багтана.")
        elif level == "likely":
            reasons.append(f"{line.name} → \"{category}\" ангилалд багтах магадлалтай (тодруулах).")
        elif is_main:
            ok = False
            gap("product_missing", f"{line.name} албан бичгийн бүтээгдэхүүний жагсаалтад олдсонгүй.",
                line=line.no, product=line.name, schedule=list(ev.product_categories))
        elif ev.product_categories:
            gap("product_unlisted", f"{line.name} албан бичгийн жагсаалтад шууд нэрлэгдээгүй (дагалдах).",
                line=line.no, product=line.name, schedule=list(ev.product_categories))

    return ok, reasons, gaps


def schedule_status(ev: Evidence, request: Request, quote: Quote):
    """For each quote line: (line, schedule category or None, level, is_main_line).

    level: "ai" (confirmed by the AI review), "certain", "likely" (umbrella category)
    or "missing".
    """
    main_nos = {l.no for l in _main_lines(request, quote)}
    out = []
    for line in quote.lines:
        is_main = line.no in main_nos
        if line.name in ev.confirmed_products:
            out.append((line, ev.confirmed_products[line.name], "ai", is_main))
            continue
        text = _line_text(line).lower()
        concepts = _concepts_in(text)
        hit = None
        for concept, (words, level) in CATEGORY_HINTS.items():
            if concept not in concepts:
                continue
            # Pick the schedule line sharing the most hint words with this quote line,
            # so a copier lands on "Multifunction Device/Copier", not "Inkjet Printer".
            best, best_score = None, 0
            for c in ev.product_categories:
                score = sum(1 for w in words if w in c.lower() and w in text)
                if score > best_score:
                    best, best_score = c, score
            if not best:  # umbrella category, e.g. software -> "Smart Workspace Solutions"
                ranked = sorted(ev.product_categories, key=lambda c: -sum(len(words) - i for i, w in enumerate(words) if w in c.lower()))  # earlier hint words weigh more
                best = next((c for c in ranked if _has_any(c, words)), None)
            if best:
                hit = (best, level)
                break
        out.append((line, hit[0] if hit else None, hit[1] if hit else "missing", is_main))
    return out


def classify_condition(request: Request, quote: Quote, evidence: list[Evidence], today: date) -> ConditionResult:
    """Pick which of the 5 journal 3.6 conditions this purchase fits, with confidence."""
    fallback = method_by_amount(quote.total).data["method"]
    rank = {"high": 3, "medium": 2, "low": 1}
    candidates: list[ConditionResult] = []

    def add(no, confidence, reasons, gaps, details, ev=None):
        idx = evidence.index(ev) if ev is not None else None
        candidates.append(ConditionResult(no, CONDITION_NAMES[no], confidence, reasons, gaps,
                                          fallback if confidence == "low" else None, details,
                                          evidence_index=idx))

    def fresh(ev=None):
        gaps, details = [], []
        idx = evidence.index(ev) if ev is not None else None
        return gaps, details, _gapper(gaps, details, idx)

    purpose = request.purpose or ""

    # 1. Normal operations at risk
    memos = [e for e in evidence if e.kind == "emergency_memo"]
    for memo in memos:
        gaps, details, gap = fresh(memo)
        gap("memo_quantify", "Үйл ажиллагаа алдагдах эрсдэлийг тоогоор тодорхойлно уу.")
        add(1, "medium", [f"Яаралтай байдлын албан бичиг: {memo.issuer}."], gaps, details, memo)
    if not memos and _has_any(purpose, URGENT_WORDS):
        gaps, details, gap = fresh()
        gap("no_memo", "Яаралтай байдлыг нотлох албан бичиг байхгүй (3.7).", purpose=purpose)
        add(1, "low", ["Захиалгын зориулалтад яаралтай гэж дурдсан."], gaps, details)

    # 2. Limited suppliers
    for ev in [e for e in evidence if e.kind in ("distributor_letter", "exclusivity")]:
        details = []
        ok, reasons, gaps = _check_distributor(ev, request, quote, today, details, evidence.index(ev))
        gap = _gapper(gaps, details, evidence.index(ev))
        if ok and ev.exclusive:
            reasons.append("Албан бичигт онцгой (цор ганц) эрх гэж заасан.")
            add(2, "high", reasons, gaps, details, ev)
        elif ok:
            gap("not_exclusive",
                "Албан бичиг онцгой эрх биш: үйлдвэрлэгч шууд эсвэл бусад эрх бүхий борлуулагчаар "
                "дамжуулан борлуулж болзошгүй. Монголд өөр эрх бүхий борлуулагч байхгүйг нотлох "
                f"баримт авах, эсвэл 3.6-ийн дагуу {fallback} аргаар явуулна уу.", front=True,
                beneficiary=ev.beneficiary, issuer=ev.issuer)
            add(2, "medium", reasons, gaps, details, ev)
        else:
            add(2, "low", reasons, gaps, details, ev)

    # 3 / 4. Original supplier / original contractor
    for ev in [e for e in evidence if e.kind == "original_contract"]:
        same = _same_company(ev.beneficiary, quote)

        def party(gap):
            if not same:
                gap("party_mismatch", f"Гэрээний тал {ev.beneficiary or '?'} нь үнийн санал өгсөн {quote.supplier or '?'} биш.",
                    beneficiary=ev.beneficiary, supplier=quote.supplier)

        if _has_any(purpose, SPARE_WORDS) or any(_has_any(_line_text(l), SPARE_WORDS) for l in quote.lines):
            reasons = [f"Анхны гэрээ ({ev.issuer}) болон сэлбэг/засварын худалдан авалт."]
            if ev.exclusive:
                reasons.append("Гэрээнд нийлүүлэгчийг цорын ганц эрх бүхий засварын төв гэж заасан.")
            gaps, details, gap = fresh(ev)
            party(gap)
            gap("same_goods_check", "Анх нийлүүлсэн бараатай ижил эсэхийг шалгана уу.")
            add(3, "medium" if same else "low", reasons, gaps, details, ev)
        if _has_any(purpose, EXTENSION_WORDS):
            gaps, details, gap = fresh(ev)
            party(gap)
            gap("extension_check", "Гэрээний хугацаа, нэмэлт гэрээ байгуулах боломжийг шалгана уу.")
            if ev.valid_until and ev.valid_until < today:
                gap("contract_expired", f"Үндсэн гэрээ {_d(ev.valid_until)}-нд дууссан: сунгалтыг дуусахаас өмнө байгуулах ёстой.",
                    valid_until=_d(ev.valid_until))
            if ev.price_cap_pct is not None and ev.previous_amount:
                rise = (quote.total / ev.previous_amount - 1) * 100
                if rise > ev.price_cap_pct:
                    gap("price_rise", f"Үнэ өмнөх жилийн {_money(ev.previous_amount)}-өөс {rise:.1f}% өссөн, "
                                      f"гэрээнд {ev.price_cap_pct:g}%-иас ихгүй гэж заасан. Үнийг тохиролцох эсвэл үндэслэл авна уу.",
                        front=True, previous=ev.previous_amount, now=quote.total, rise=round(rise, 1),
                        cap=ev.price_cap_pct, max_allowed=round(ev.previous_amount * (1 + ev.price_cap_pct / 100)))
            add(4, "medium" if same else "low", [f"Хүчинтэй гэрээ ({ev.issuer})-г нэмэлт гэрээгээр сунгах."], gaps, details, ev)

    # 5. Project owner requirement
    for ev in [e for e in evidence if e.kind == "project_owner_letter"]:
        gaps, details, gap = fresh(ev)
        if _same_company(ev.beneficiary, quote):
            add(5, "high", [f"Төслийн захиалагч {ev.issuer} нийлүүлэгчийг {ev.beneficiary} гэж заасан."], gaps, details, ev)
        else:
            gap("owner_mismatch", f"Албан бичигт заасан нийлүүлэгч {ev.beneficiary or '?'} нь {quote.supplier} биш.",
                beneficiary=ev.beneficiary, supplier=quote.supplier)
            add(5, "low", [f"Төслийн захиалагчийн албан бичиг: {ev.issuer}."], gaps, details, ev)

    summary = [{"ev": c.evidence_index, "condition_no": c.condition_no, "confidence": c.confidence,
                "gaps": [d["code"] for d in c.details]} for c in candidates]
    if not candidates:
        text = "Тусгай нөхцөлийг нотлох баримт олдсонгүй (3.6, 3.7)."
        return ConditionResult(None, "", "low", [], [text], fallback,
                               [{"code": "no_evidence", "text": text, "ev": None, "files": len(evidence)}])
    # sort is stable: on a tie the file uploaded first wins
    candidates.sort(key=lambda c: (-rank[c.confidence], c.condition_no))
    best = candidates[0]
    best.candidates = summary
    return best


def draft_justification(request: Request, quote: Quote, evidence: list[Evidence], cond: ConditionResult) -> str:
    """ТАЙЛБАР paragraph for the decision sheet, built from the case data."""
    main = _main_lines(request, quote) or quote.lines
    items = ", ".join(l.name for l in main)
    extra_count = len(quote.lines) - len(main)
    buy = f"{request.unit} нэгж {request.purpose.strip()} зорилгоор {items}"
    if extra_count > 0:
        buy += f" болон дагалдах {extra_count} зүйлийг"
    else:
        buy += "-ийг"
    buy += f" {quote.supplier}-аас худалдан авна."

    if cond.condition_no is None:
        return (f"{buy} Худалдан авалт журмын 3.6-д заасан тусгай нөхцөлийг хангахгүй тул "
                f"{_money(quote.total)} дүнд тохирох {cond.fallback_method} аргаар (3.1) зохион байгуулахыг санал болгож байна.")

    proof = ""
    letters = [e for e in evidence if e.kind in ("distributor_letter", "exclusivity")]
    # the file that proved the condition, not simply the first one uploaded
    chosen = (evidence[cond.evidence_index]
              if cond.evidence_index is not None and cond.evidence_index < len(evidence) else None)
    if cond.condition_no == 2 and letters:
        ev = chosen if chosen in letters else letters[0]
        who = "Үйлдвэрлэгч " if ev.issuer_is_manufacturer else ""
        sole = "цорын ганц " if ev.exclusive else ""
        proof = (f" {who}{ev.issuer} {_d(ev.issued)}-ны албан бичгээр {ev.beneficiary} ({quote.supplier})-ийг "
                 f"{ev.territory} дахь {sole}албан ёсны эрх бүхий нийлүүлэгчээр баталгаажуулсан, "
                 f"албан бичиг {_d(ev.valid_until)} хүртэл хүчинтэй.")
    elif evidence:
        ev = chosen or evidence[0]
        proof = f" Нотолгоо: {ev.issuer} {_d(ev.issued)}-ны албан бичиг."

    return (f"{buy}{proof} Иймд журмын 3.6-д заасан {cond.condition_no}-р нөхцөл "
            f"\"{cond.condition_name}\"-д хамааруулан тусгай нөхцөлөөр худалдан авна. "
            f"Нотлох баримтыг хавсаргав (3.7).")


def check_contract_required(quote: Quote) -> Finding:
    """Journal 9.3: when a written contract is mandatory regardless of amount."""
    texts = [_line_text(l) for l in quote.lines]
    reasons = {}
    if any(_has_any(t, MACHINE_WORDS) for t in texts):
        reasons["9.3.1"] = "машин, тоног төхөөрөмж"
    if any(l.warranty.strip() and not _has_any(l.warranty, ["байхгүй", "үгүй"]) for l in quote.lines):
        reasons["9.3.3"] = "баталгаат хугацаатай бараа"
    if any(_has_any(t, SOFTWARE_WORDS) for t in texts):
        reasons["9.3.5"] = "программ хангамж"
    if quote.payment_terms and _has_any(quote.payment_terms, ADVANCE_WORDS):
        reasons["9.3.6"] = "урьдчилгаа төлбөртэй"

    data = {"required": bool(reasons), "subclauses": list(reasons)}
    if reasons:
        why = "; ".join(f"{k} {v}" for k, v in reasons.items())
        msg = f"Бичгээр гэрээ байгуулах шаардлагатай ({why})."
    else:
        msg = "9.3-т заасан заавал гэрээ байгуулах тохиолдол илрээгүй."

    if not quote.payment_terms:
        return Finding("check_contract_required", "ask",
            msg + " Үнийн саналд төлбөрийн нөхцөл байхгүй тул нийлүүлэгчээс тодруулна уу (урьдчилгаа бол 9.3.6).",
            "9.3", data)
    return Finding("check_contract_required", "ok", msg, "9.3", data)


def required_approver_role(amount_incl_vat: float) -> tuple[str, str]:
    """Journal 4.2 decision maker for a special-conditions purchase -> (role, clause)."""
    if amount_incl_vat <= 5_000_000:
        return "Нэгжийн хариуцсан газрын захирал", "4.2"
    if amount_incl_vat <= 50_000_000:
        return "Санхүү хариуцсан захирал", "4.2"
    if amount_incl_vat > 1_000_000_000:
        return "Гүйцэтгэх захирал (ТУЗ тусгайлан шийдвэрлэсэн бол ТУЗ)", "4.5"
    return "Гүйцэтгэх захирал", "4.2"


def check_approver_conflict(amount_incl_vat: float, approvers: list[Approver]) -> Finding:
    """Compare the journal 4.2 decision maker with the 'Баталсан' row from the approval matrix."""
    role, clause = required_approver_role(amount_incl_vat)
    core = role.split(" (")[0].lower()
    approving = [a.role for a in approvers if a.sheet_row == "Баталсан"]
    data = {"journal_role": role, "matrix_roles": approving}

    if any(core in r.lower() for r in approving):
        return Finding("check_approver_conflict", "ok",
            f"Батлах эрх журмын {clause}-тай нийцэж байна: {role}.", clause, data)
    shown = ", ".join(approving) if approving else "заагаагүй"
    # "ask", not "flag": the matrix is delegated authority (4.1) and is followed; a person confirms it
    return Finding("check_approver_conflict", "ask",
        f"Журмын {clause}-аар {_money(amount_incl_vat)} тусгай нөхцөлийг {role} батална; "
        f"эрх шилжүүлэх матрицад батлах нь: {shown}. Матриц нь Гүйцэтгэх захирлын 4.1-ийн дагуу "
        f"шилжүүлсэн эрх тул матрицыг баримталж байна — ХА хянагчаар баталгаажуулна уу.", clause, data)


# ---------------------------------------------------------------- sheet lines

def discount_factor(quote: Quote) -> float:
    """1 - discount share (11% -> 0.89); 1.0 when there is no discount."""
    if quote.discount_pct:
        return 1 - quote.discount_pct / 100
    if quote.discount_amount and quote.subtotal:
        return 1 - quote.discount_amount / quote.subtotal
    return 1.0


def build_sheet_lines(quote: Quote) -> tuple[list[SheetLine], float, float, float]:
    """Sheet lines that an auditor can tie back to the quote line by line.

    Each unit price is the quote's own price without VAT (quote price ÷ 1.1), before any
    discount; the discount is taken once on the "Дүн" row (see sheet.py). Returns
    (lines, amount_ex_vat, vat, amount_incl_vat) with amount_ex_vat + vat == quote.total:
    amount_ex_vat = round(sum(line totals) × discount factor, 2), VAT takes the cent rest.
    """
    vat_div = 1 + VAT_RATE if quote.vat_included else 1.0
    lines = []
    for line in quote.lines:
        unit_price = round(line.unit_price / vat_div, 2)
        total = round(unit_price * line.qty, 2) if line.qty else round(line.total / vat_div, 2)
        lines.append(SheetLine(name=line.name, spec=line.spec, quality="",
                               unit=line.unit, qty=line.qty,
                               unit_price_ex_vat=unit_price, total_ex_vat=total))
    amount_incl = round(quote.total, 2)
    amount_ex = round(sum(l.total_ex_vat for l in lines) * discount_factor(quote), 2)
    if not lines:
        amount_ex = round(amount_incl / vat_div, 2)
    vat = round(amount_incl - amount_ex, 2)
    return lines, amount_ex, vat, amount_incl


def group_by_value(values: list[tuple[int, str]]) -> str:
    """[(1,'12 сар'), (2,'12 сар'), (3,'1 сар')] -> '12 сар (1, 2-р мөр); 1 сар (3-р мөр)';
    one shared value -> just the value."""
    groups: dict[str, list[int]] = {}
    for no, v in values:
        if v and v.strip():
            groups.setdefault(v.strip(), []).append(no)
    if not groups:
        return ""
    if len(groups) == 1:
        return next(iter(groups))
    return "; ".join(f"{v} ({', '.join(map(str, nos))}-р мөр)" for v, nos in groups.items())
