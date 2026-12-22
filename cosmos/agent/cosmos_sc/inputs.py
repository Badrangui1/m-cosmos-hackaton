"""Part A — tools that read things: the task sheet, the supplier quote, the
evidence letter, and the mock bank data (budget, master contracts, approval matrix).

Everything here is plain regex / openpyxl / pypdf. Parsers look for labels and
patterns, not for Canon-specific strings.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime

import openpyxl
from pypdf import PdfReader

from cosmos_sc.models import Approver, Evidence, Finding, Quote, QuoteLine, Request

MOCK_DIR = os.path.join(os.path.dirname(__file__), "mockdata")

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}

# A few English product words the units write in the purpose field.
EN_TO_MN = {"printer": "принтер", "copier": "хувилагч", "scanner": "сканнер",
            "laptop": "зөөврийн компьютер", "computer": "компьютер", "monitor": "дэлгэц"}

MONEY_RE = r"\d[\d,]*(?:\.\d+)?"
WARRANTY_RE = r"\d+\s*(?:сар|жил|хоног|өдөр)"


# ----------------------------------------------------------------- helpers

def _load_mock(name: str) -> dict:
    with open(os.path.join(MOCK_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def _money(text: str) -> float:
    """'23,044,900.00 ₮' -> 23044900.0"""
    m = re.search(MONEY_RE, str(text))
    return float(m.group(0).replace(",", "")) if m else 0.0


def _is_number(token: str) -> bool:
    return re.fullmatch(MONEY_RE + r"\s*₮?", token.strip()) is not None


def _norm_name(name: str) -> str:
    """Lowercase, drop legal form (ХХК, LLC, ...) and punctuation, for name matching."""
    n = name.lower()
    n = re.sub(r"\b(ххк|хк|llc|ltd|inc|pte|co)\b\.?", " ", n)
    n = re.sub(r"[^\w]+", " ", n)
    return " ".join(n.split())


def _row_texts(ws) -> list[list]:
    return [[c for c in row] for row in ws.iter_rows()]


def _value_right_of(row, idx):
    """First non-empty cell value to the right of position idx in a row."""
    for c in row[idx + 1:]:
        if c.value not in (None, ""):
            return c.value
    return None


def _strip_label(text: str) -> str:
    """'Бэлгэсэн ажилтан: Б. Номин, ...' -> 'Б. Номин, ...' (only when the prefix is a label)."""
    text = str(text).strip()
    if ":" in text:
        label, rest = text.split(":", 1)
        if "." not in label and rest.strip():
            return rest.strip()
    return text


# ----------------------------------------------------------------- 1. request

def _derive_items(purpose: str) -> list[str]:
    """'Canon printer 1 өнгөт 1 харыг авах' -> ['Canon өнгөт принтер', 'Canon хар принтер'].

    Looks for 'N <word>' pairs; the words before the first number are the product
    (first word = brand if it is Latin and capitalised)."""
    pairs = re.findall(r"(\d+)\s+([^\W\d_]+)", purpose)
    # '12 сараар сунгах' is a duration, not a quantity
    pairs = [p for p in pairs if not re.match(r"(сар|жил|хоног|өдөр|цаг|month|year|day)", p[1], re.I)]
    if not pairs:
        return [purpose]
    head = purpose[:purpose.index(pairs[0][0] + " " + pairs[0][1])].split()
    brand = head[0] if head and re.match(r"[A-Z]", head[0]) else ""
    noun = " ".join(EN_TO_MN.get(w.lower(), w) for w in head[1 if brand else 0:])
    items = []
    for qty, word in pairs:
        word = re.sub(r"(ийг|ыг)$", "", word)          # Mongolian accusative ending
        name = " ".join(x for x in (brand, word, noun) if x)
        items.append(name if qty == "1" else f"{name} ({qty} ш)")
    return items


def get_request(task_xlsx: str) -> Request:
    """Read the request header and the named reviewers from the task sheet.

    Labels are found by text (column B/C), values are the next filled cell to the
    right. Reviewer names are in the last filled cell of their row (column K notes)."""
    wb = openpyxl.load_workbook(task_xlsx, data_only=True)
    ws = wb.worksheets[0]
    unit = purpose = ""
    budget_amount = None
    budgeted = None
    # row label (lower case) -> reviewer name found in that row's notes cell
    names = {"төсөв хянасан": "", "шийдвэрийн хуудсыг хянасан": "", "prepared by": ""}

    for row in _row_texts(ws):
        filled = [c for c in row if c.value not in (None, "")]
        for i, c in enumerate(row):
            if not isinstance(c.value, str):
                continue
            label = c.value.strip()
            low = label.lower()
            if low.startswith("захиалагч нэгж") and not unit:
                unit = str(_value_right_of(row, i) or "").strip()
            elif low.startswith("захиалгын зориулалт") and not purpose:
                purpose = str(_value_right_of(row, i) or "").strip()
            elif low.startswith("нийт төсөвт дүн"):
                v = _value_right_of(row, i)
                budget_amount = float(v) if isinstance(v, (int, float)) else None
            elif low in ("☑ төсөвтэй", "✔ төсөвтэй", "x төсөвтэй"):
                budgeted = True
            elif low in ("☑ төсөвгүй", "✔ төсөвгүй", "x төсөвгүй"):
                budgeted = False
            for key in names:
                # label is the first filled cell; the name is the last one (column K notes)
                if c is filled[0] and key in low and len(filled) > 2:
                    names[key] = _strip_label(filled[-1].value)

    return Request(
        unit=unit,
        purpose=purpose,
        requested_items=_derive_items(purpose) if purpose else [],
        budget_amount=budget_amount,
        budgeted=budgeted,
        preparer=names["prepared by"],
        budget_reviewer=names["төсөв хянасан"],
        procurement_reviewer=names["шийдвэрийн хуудсыг хянасан"],
        source_file=task_xlsx,
    )


REQUEST_FILE = "request.json"   # written by the web page's request form


def request_from_dict(data: dict, source_file: str = "") -> Request:
    """Request from the web form: unit, purpose, items (optional, one per line),
    budget_amount, budgeted (true / false / null), preparer. Reviewers default to
    mockdata/reviewers.json, the people who sign every sheet."""
    defaults = _load_mock("reviewers.json")
    purpose = " ".join(str(data.get("purpose") or "").split())
    raw_items = data.get("items") or []
    if isinstance(raw_items, str):
        raw_items = raw_items.splitlines()
    items = [" ".join(str(i).split()) for i in raw_items if str(i).strip()]
    amount = data.get("budget_amount")
    try:
        amount = float(str(amount).replace(",", "").replace(" ", "")) if amount not in (None, "") else None
    except ValueError:
        amount = None
    budgeted = data.get("budgeted")
    budgeted = budgeted if isinstance(budgeted, bool) else None
    return Request(
        unit=" ".join(str(data.get("unit") or "").split()),
        purpose=purpose,
        requested_items=items or (_derive_items(purpose) if purpose else []),
        budget_amount=amount if budgeted is not False else None,
        budgeted=budgeted,
        preparer=" ".join(str(data.get("preparer") or "").split()),
        budget_reviewer=data.get("budget_reviewer") or defaults.get("budget_reviewer", ""),
        procurement_reviewer=data.get("procurement_reviewer") or defaults.get("procurement_reviewer", ""),
        source_file=source_file,
    )


def read_request(path: str) -> Request:
    """request.json (the web form) or a legacy task sheet (.xlsx)."""
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            return request_from_dict(json.load(fh))
    return get_request(path)


# ----------------------------------------------------------------- 2. quote

def _parse_date(text: str):
    """Finds a date: 2026-11-18, 2026.11.18, or 11/18/2026 (M/D/Y unless first part > 12)."""
    m = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return date(y, b, a) if a > 12 else date(y, a, b)
    return None


def _days(text: str):
    """'14 Хоног' -> 14, '1 сар' -> 30."""
    m = re.search(r"(\d+)\s*(хоног|өдөр|сар|day)", str(text), re.I)
    if not m:
        return None
    n = int(m.group(1))
    return n * 30 if m.group(2).lower() == "сар" else n


def _supplier_from_text(lines: list[str], text: str) -> tuple[str, list[str]]:
    """Supplier = first line of the quote (letterhead). Prefer its mixed-case spelling
    if it appears in the text; aliases come from the base name and the web/email domain."""
    header = ""
    for l in lines:
        name = l.split(",")[0].strip()
        # a company name ending in a legal form, and not the client bank itself
        # ("банк" as a whole word only, so "Секьюр Банкинг ХХК" is still a supplier)
        if re.search(r"\S\s+(ХХК|ХК|LLC)$", name) and not re.search(r"\bбанк\b", name.lower()):
            header = name
            break
    if not header:
        return "", []
    supplier = header
    if header.isupper():
        for m in re.finditer(re.escape(header), text, re.I):
            if not m.group(0).isupper():
                supplier = m.group(0)
                break
    aliases = []
    base = re.sub(r"\s*(ХХК|ХК|LLC)$", "", supplier).strip()
    if base and base != supplier:
        aliases.append(base)
    if header != supplier:
        aliases.append(header)
    aliases += _domain_aliases(text)
    return supplier, aliases


def _domain_aliases(text: str) -> list[str]:
    """'www.itzone.mn' or 'sales@itzone.mn' -> ['ITZONE LLC', 'ITZONE'] (the Latin name
    distributors use in their letters)."""
    m = re.search(r"(?:www\.|@)([a-z0-9-]+)\.(?:mn|com)", text, re.I)
    if not m:
        return []
    latin = m.group(1).upper()
    return [f"{latin} LLC", latin]


def _parse_lines(tokens: list[str]) -> list[QuoteLine]:
    """Walk the table tokens. A row is either on one line
    ('3 Name 1 сар Бэлэн 2 145,000.00 ₮ 290,000.00 ₮') or spread over many lines:
    number, name, spec lines..., warranty, delivery, qty, unit price, total."""
    one_line = re.compile(
        rf"^(\d+)\s+(.+?)\s+({WARRANTY_RE})\s+(.+?)\s+(\d+(?:\.\d+)?)\s+({MONEY_RE})\s*₮?\s+({MONEY_RE})\s*₮?$")
    # end of a multi-line row when the PDF puts the short cells on one line:
    # '12 сар Бэлэн 2 10,450,000.00 ₮ 20,900,000.00 ₮'
    tail_line = re.compile(
        rf"^({WARRANTY_RE})\s+(.+?)\s+(\d+(?:\.\d+)?)\s+({MONEY_RE})\s*₮?\s+({MONEY_RE})\s*₮?$", re.I)
    lines: list[QuoteLine] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        expected = len(lines) + 1
        m = one_line.match(tok)
        if m and int(m.group(1)) == expected:
            lines.append(QuoteLine(no=expected, name=m.group(2).strip(), spec="",
                                   qty=float(m.group(5)), unit_price=_money(m.group(6)),
                                   total=_money(m.group(7)), warranty=m.group(3), delivery=m.group(4)))
            i += 1
            continue
        start = re.match(r"^(\d+)(?:\s+(\S.*))?$", tok)
        if not (start and int(start.group(1)) == expected):
            i += 1
            continue
        # multi-line row
        i += 1
        name = start.group(2)
        if not name and i < len(tokens):
            name, i = tokens[i], i + 1
        spec = []
        while i < len(tokens) and not re.fullmatch(WARRANTY_RE, tokens[i], re.I):
            tail = tail_line.match(tokens[i])
            if tail:
                break
            if not spec and not tokens[i].startswith(("-", "•")) and ":" not in tokens[i]:
                name = f"{name} {tokens[i]}"        # wrapped product name, not a spec line
            else:
                spec.append(tokens[i])
            i += 1
        if i < len(tokens) and tail_line.match(tokens[i]):
            t = tail_line.match(tokens[i])
            lines.append(QuoteLine(no=expected, name=name.strip(), spec="\n".join(spec),
                                   qty=float(t.group(3)), unit_price=_money(t.group(4)),
                                   total=_money(t.group(5)), warranty=t.group(1), delivery=t.group(2)))
            i += 1
            continue
        warranty = tokens[i] if i < len(tokens) else ""
        i += 1
        delivery = ""
        if i < len(tokens) and not _is_number(tokens[i]):
            delivery, i = tokens[i], i + 1
        nums = []
        while i < len(tokens) and len(nums) < 3 and _is_number(tokens[i]):
            nums.append(_money(tokens[i]))
            i += 1
        if len(nums) == 3:
            lines.append(QuoteLine(no=expected, name=name.strip(), spec="\n".join(spec),
                                   qty=nums[0], unit_price=nums[1], total=nums[2],
                                   warranty=warranty, delivery=delivery))
    return lines


def _clean_money_text(text: str) -> str:
    """Thousands written with an apostrophe ("4'000.0000", accounting exports) -> commas."""
    return re.sub(r"(?<=\d)['’](?=\d{3})", ",", text)


def _vat_included(low: str) -> bool:
    """Quote prices are VAT-inclusive unless the quote says otherwise."""
    return not re.search(r"нөат\s*(?:орохгүй|ороогүй|багтаагүй)|нөатгүй|vat\s*excl", low)


def _parse_table_rows(lines: list[str]) -> list[QuoteLine]:
    """Column layout rows: '1  Name ...   10.00 ш   4,000.0000   40,000.00 ₮'
    (number, name, quantity with an optional unit, unit price, line total)."""
    row = re.compile(rf"^(\d+)\s+(.+?)\s{{2,}}(\d+(?:\.\d+)?)\s*([^\d\s₮]{{1,6}})?\s+({MONEY_RE})\s*₮?\s+({MONEY_RE})\s*₮?\s*$")
    out = []
    for l in lines:
        m = row.match(l.strip())
        if not m or int(m.group(1)) != len(out) + 1:
            continue
        qty, price, total = float(m.group(3)), _money(m.group(5)), _money(m.group(6))
        out.append(QuoteLine(no=len(out) + 1, name=" ".join(m.group(2).split()), spec="", qty=qty,
                             unit_price=price, total=total, unit=(m.group(4) or "ш").strip()))
    return out


def _layout_field(lines: list[str], label: str) -> str:
    """A value printed under its label in a column layout ('Label:' row, value row below)."""
    for i, l in enumerate(lines):
        pos = l.lower().find(label.lower())
        if pos < 0:
            continue
        rest = re.sub(r"^\s*:\s?", "", l[pos + len(label):])
        seg = re.split(r"\s{3,}", rest.strip())[0] if rest.strip() else ""
        if seg and not seg.endswith(":") and not rest.startswith("   "):
            return seg.strip()                       # 'Label: value' on one line
        gap = [m.end() for m in re.finditer(r"\s{2,}", l[:pos])]
        col = gap[-1] if gap else 0                  # where this label's column starts
        for nxt in lines[i + 1:i + 3]:
            if nxt.strip():
                cell = nxt[col:] if len(nxt) > col else ""
                return re.split(r"\s{2,}", cell.strip())[0].strip() if cell.strip() else ""
    return ""


def _letter_quote(text: str) -> tuple[list[QuoteLine], float]:
    """A quote written as a letter: '... заслын ажилд үнийн санал хүргүүлж байна. Тус ажлыг
    21,506,210 төгрөгөөр ...' -> one line with the whole amount."""
    flat = " ".join(text.split())
    m = re.search(rf"({MONEY_RE})\s*(?:төгрөг|₮|MNT)", flat, re.I)
    if not m:
        return [], 0.0
    amount = _money(m.group(1))
    if amount < 1000:
        return [], 0.0
    s = re.search(r"([А-ЯӨҮЁ][а-яөүёА-ЯӨҮЁ ]+?(?:ажил|үйлчилгээ|бараа|нийлүүлэлт))(?:д|ын|ийн)?\s+үнийн санал", flat)
    name = s.group(1).strip() if s else "Үнийн саналд заасан ажил, үйлчилгээ"
    return [QuoteLine(no=1, name=name, spec="", qty=1, unit_price=amount, total=amount, unit="цогц")], amount


def _read_quote_pdf(path: str) -> Quote:
    reader = PdfReader(path)
    text = _clean_money_text("\n".join(p.extract_text() or "" for p in reader.pages))
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    quote = _read_quote_text(text, lines, path)
    if quote.lines and quote.supplier:
        return quote
    # Some PDFs (accounting exports) split every word onto its own line in plain mode:
    # the column layout keeps each table row on one line.
    try:
        layout = _clean_money_text("\n".join(p.extract_text(extraction_mode="layout") or "" for p in reader.pages))
    except Exception:  # noqa: BLE001 — older pypdf or odd page: keep the plain result
        layout = ""
    if layout.strip():
        raw = [l.rstrip() for l in layout.splitlines() if l.strip()]
        alt = _read_quote_text(layout, [l.strip() for l in raw], path, raw)
        if len(alt.lines) > len(quote.lines) or (alt.supplier and not quote.supplier):
            quote = alt
    if not quote.lines:   # a letter with just the total amount
        letter_lines, amount = _letter_quote(text)
        if letter_lines:
            quote.lines, quote.subtotal, quote.total = letter_lines, amount, amount
    return quote


def _read_quote_text(text: str, lines: list[str], path: str, raw: list[str] | None = None) -> Quote:
    """Parse quote text (plain or column layout). raw = layout lines with their indentation."""

    supplier, aliases = _supplier_from_text(lines, text)
    m = re.search(r"Дугаар\s*:?\s*(\w[\w/-]*)", text) or re.search(r"санал\s*№\s*(\w[\w/-]*)", text, re.I)
    number = m.group(1) if m else ""
    m = re.search(r"(?<![Хх]үчинтэй )Огноо\s*:?\s*([\d/.-]+)", text)
    quote_date = _parse_date(m.group(1)) if m else None
    m = re.search(r"ХҮЧИНТЭЙ ХУГАЦАА\s*:?\s*([^\n]+)", text, re.I)
    validity = _days(m.group(1)) if m else None
    m = re.search(r"Төлбөрийн нөхцөл(?![а-яөүё])\s*:?\s*([^\n]+)", text, re.I)
    payment_terms = m.group(1).strip() if m and m.group(1).strip() else None
    if raw:   # column layout: labels on one row, values on the row below
        quote_date = quote_date or _parse_date(_layout_field(raw, "саналын огноо"))
        payment_terms = _layout_field(raw, "Төлбөрийн нөхцөл") or None
        valid_to = _parse_date(_layout_field(raw, "Хүчинтэй огноо"))
        if validity is None and valid_to and quote_date:
            validity = max(0, (valid_to - quote_date).days)
    if payment_terms and re.fullmatch(r"[:\s]*", payment_terms):
        payment_terms = None

    # table = between the header row (has "нэр" and "үнэ") and the first total line
    head = next((i for i, l in enumerate(lines) if "нэр" in l.lower() and "үнэ" in l.lower()), 0)
    end = next((i for i in range(head + 1, len(lines))
                if lines[i].lower().startswith(("нийт", "хөнгөлөлт", "татваргүй"))), len(lines))
    quote_lines = _parse_lines(lines[head + 1:end])
    if not quote_lines and raw:
        quote_lines = _parse_table_rows(raw)

    totals, disc_pct, disc_amt = [], 0.0, 0.0
    for l in lines[end:]:
        low = l.lower()
        if "хөнгөлөлт" in low:
            p = re.search(r"(\d+(?:\.\d+)?)\s*%", l)
            disc_pct = float(p.group(1)) if p else 0.0
            disc_amt = _money(l[p.end():] if p else l)
        elif low.startswith("нийт") and re.search(MONEY_RE, l):
            totals.append(_money(re.findall(MONEY_RE + r"\s*₮", l)[-1] if "₮" in l else l))
    subtotal = totals[0] if totals else sum(q.total for q in quote_lines)
    total = totals[-1] if totals else subtotal - disc_amt

    signer = ""
    m = re.search(r"(?:БАТАЛГААЖУУЛСАН|Борлуулагч)\s*:?\s*\n?\s*([А-ЯӨҮЁ]\.\s*[А-ЯӨҮЁ][а-яөүё]+)", text)
    if m:
        signer = m.group(1)

    return Quote(supplier=supplier, supplier_aliases=aliases, number=number,
                 quote_date=quote_date, validity_days=validity, lines=quote_lines,
                 subtotal=subtotal, discount_pct=disc_pct, discount_amount=disc_amt,
                 total=total, vat_included=_vat_included(text.lower()),
                 payment_terms=payment_terms, signer=signer, source_file=path)


def _read_quote_xlsx(path: str) -> Quote:
    """Generic xlsx quote: a header row with 'нэр' + 'тоо'/'үнэ', item rows below it,
    and 'label | value' rows for payment terms, warranty, delivery, validity, date."""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.worksheets[0]
    rows = _row_texts(ws)

    cols, head_idx = {}, None
    for r, row in enumerate(rows):
        texts = {c.column: str(c.value).lower() for c in row if isinstance(c.value, str)}
        if any("нэр" in t for t in texts.values()) and any("тоо" in t or "үнэ" in t for t in texts.values()):
            head_idx = r
            for col, t in texts.items():
                if "үнэ" in t and "нэгж" in t:
                    cols["unit_price"] = col
                elif "үнэ" in t and ("нийт" in t or "эцсийн" in t):
                    cols["total"] = col
                elif "нэгж" in t:
                    cols["unit"] = col
                elif "тоо" in t:
                    cols["qty"] = col
                elif "нэр" in t:
                    cols["name"] = col
                elif "тодорхойлолт" in t or "тайлбар" in t or "specification" in t:
                    cols["spec"] = col
                elif "баталгаат" in t:
                    cols["warranty"] = col
                elif "нийлүүлэх" in t:
                    cols["delivery"] = col
            break

    info = {}
    labels = {"payment": "төлбөрийн нөхцөл", "warranty": "баталгаат хугацаа",
              "delivery": ("гүйцэтгэх хугацаа", "нийлүүлэх хугацаа"), "validity": "хүчинтэй хугацаа",
              "date": "огноо", "supplier": ("оролцогчийн нэр", "нийлүүлэгчийн нэр")}
    for sheet in wb.worksheets:
        for row in _row_texts(sheet):
            for i, c in enumerate(row):
                if not isinstance(c.value, str):
                    continue
                low = c.value.lower()
                for key, words in labels.items():
                    words = words if isinstance(words, tuple) else (words,)
                    if key not in info and any(low.startswith(w) or w in low.split("/")[0] for w in words):
                        v = _value_right_of(row, i)
                        if v is not None:
                            info[key] = v

    quote_lines = []
    if head_idx is not None:
        for row in rows[head_idx + 1:]:
            cell = {c.column: c.value for c in row}
            name, qty = cell.get(cols.get("name")), cell.get(cols.get("qty"))
            price = cell.get(cols.get("unit_price"))
            if not name or not isinstance(qty, (int, float)) or not isinstance(price, (int, float)):
                continue
            total = cell.get(cols.get("total"))
            quote_lines.append(QuoteLine(
                no=len(quote_lines) + 1, name=str(name).strip(),
                spec=str(cell.get(cols.get("spec")) or "").strip(),
                qty=float(qty), unit_price=float(price),
                total=float(total) if isinstance(total, (int, float)) else qty * price,
                warranty=str(cell.get(cols.get("warranty")) or info.get("warranty") or ""),
                delivery=str(cell.get(cols.get("delivery")) or info.get("delivery") or ""),
                unit=str(cell.get(cols.get("unit")) or "ш")))

    d = info.get("date")
    quote_date = d.date() if isinstance(d, datetime) else (_parse_date(str(d)) if d else None)
    subtotal = sum(q.total for q in quote_lines)
    supplier = str(info.get("supplier") or "").strip()
    all_text = " ".join(str(c.value) for s in wb.worksheets for row in s.iter_rows()
                        for c in row if isinstance(c.value, str))
    aliases = []
    base = re.sub(r"\s*(ХХК|ХК|LLC)$", "", supplier).strip()
    if base and base != supplier:
        aliases.append(base)
    aliases += _domain_aliases(all_text)
    m = re.search(r"Дугаар\s*:?\s*(\w[\w/-]*)", all_text)
    number = m.group(1) if m else ""
    return Quote(supplier=supplier, supplier_aliases=aliases, number=number, quote_date=quote_date,
                 validity_days=_days(info["validity"]) if "validity" in info else None,
                 lines=quote_lines, subtotal=subtotal, discount_pct=0.0, discount_amount=0.0,
                 total=subtotal, vat_included=True,
                 payment_terms=str(info["payment"]) if "payment" in info else None,
                 signer="", source_file=path)


def read_quote(path: str) -> Quote:
    """Read a supplier quote (.pdf or .xlsx) into a Quote."""
    if path.lower().endswith(".pdf"):
        return _read_quote_pdf(path)
    if path.lower().endswith((".xlsx", ".xlsm")):
        return _read_quote_xlsx(path)
    raise ValueError(f"Дэмжигдээгүй файл: {path}")


# ----------------------------------------------------------------- 3. evidence

def _en_date(text: str):
    """'31 March 2027' -> date(2027, 3, 31)"""
    m = re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", text)
    if m and m.group(2).lower() in MONTHS:
        return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
    return None


def _snippet(flat: str, start: int, max_words: int = 12) -> str:
    """Up to max_words words from position start, stopping after a word ending in '.' or ','."""
    out = []
    for w in flat[start:].split():
        out.append(w)
        if len(out) >= max_words or (len(out) >= 4 and w[-1] in ".,"):
            break
    return " ".join(out)


URGENT_EVIDENCE_WORDS = ("яаралтай", "гэнэтийн", "urgent", "emergency")
MN_COMPANY = r"[А-ЯӨҮЁ][\wӨөҮүЁё-]*(?: [А-ЯӨҮЁ][\wӨөҮүЁё-]*)* ХХК"


def _sentence_with(flat: str, words, max_words: int = 18) -> str:
    """Short snippet starting at the sentence that contains one of the words."""
    for sentence in re.split(r"(?<=[.!?])\s+", flat):
        if any(w in sentence.lower() for w in words):
            return " ".join(sentence.split()[:max_words])
    return ""


def _mn_dates(text: str) -> list[date]:
    return [date(int(y), int(mo), int(d)) for y, mo, d in re.findall(r"(\d{4})\.(\d{1,2})\.(\d{1,2})", text)]


def _read_special_evidence(text: str, flat: str, path: str):
    """Evidence for conditions 1, 3/4 and 5 (memo, original contract, project owner letter),
    in Mongolian or English. Returns None for anything else (distributor letters)."""
    low = flat.lower()
    common = dict(issuer_is_manufacturer=False, territory="", product_categories=[], source_file=path)

    # 5. project owner / funder letter
    if "project owner" in low or "төслийн захиалагч" in low or "санхүүжүүлэгч" in low:
        m = re.search(r"between (?:the )?([A-Z][\w&.-]*(?: [A-Z][\w&.-]*)*) \(the Project Owner\)", flat) \
            or re.search(r"(?:From|Хэнээс)\s*:\s*([^\n,]+)", text)
        issuer = m.group(1).strip() if m else ""
        m = re.search(r"from ([A-Z][\w&. -]*?(?:LLC|Ltd\.?|Inc\.?))", flat) or re.search(r"(" + MN_COMPANY + ")", flat)
        beneficiary = m.group(1).strip() if m else ""
        m = re.search(r"until (\d{1,2} [A-Za-z]+ \d{4})", flat, re.I)
        valid = _en_date(m.group(1)) if m else None
        territory = "Mongolia" if re.search(r"\bmongolia\b|монгол", low) else ""
        quotes = [q for q in (_sentence_with(flat, ["require", "шаард"]), _sentence_with(flat, ["valid", "хүчинтэй"])) if q]
        return Evidence(kind="project_owner_letter", issuer=issuer, beneficiary=beneficiary,
                        issued=_en_date(flat) or next(iter(_mn_dates(flat)), None), valid_until=valid,
                        exclusive=bool(re.search(r"\b(sole|exclusive)\b|цорын ганц", low)),
                        key_quotes=quotes, **{**common, "territory": territory})

    # 3 / 4. the bank's existing contract with the supplier
    if re.search(r"гэрээ\s*№|contract\s*(?:no|№)", low):
        companies = [c for c in re.findall(MN_COMPANY, flat) if not re.search(r"\bбанк\b", c.lower())]
        party = companies[0] if companies else ""
        dates = _mn_dates(flat)
        m = re.search(r"(\d{4}\.\d{1,2}\.\d{1,2})\s*хүртэл", flat)
        valid = _parse_date(m.group(1)) if m else None
        m = re.search(r"хугацаа\s*:\s*\d{4}\.\d{1,2}\.\d{1,2}\s*-\s*(\d{4}\.\d{1,2}\.\d{1,2})", flat, re.I)
        if m:
            valid = valid or _parse_date(m.group(1))
        m = re.search(r"(\d+(?:\.\d+)?)\s*%[-\s]?(?:иас|аас|оос|ээс)?\s*ихгүй", flat)
        cap = float(m.group(1)) if m else None
        m = re.search(r"төлбөр\s+(" + MONEY_RE + r")\s*₮", flat)
        prev = _money(m.group(1)) if m else None
        quotes = [q for q in (_sentence_with(flat, ["сэлбэг", "spare"]), _sentence_with(flat, ["сунга", "extend"]),
                              _sentence_with(flat, ["цорын ганц", "sole"])) if q]
        return Evidence(kind="original_contract", issuer=party, beneficiary=party,
                        issued=dates[0] if dates else None, valid_until=valid,
                        exclusive=bool(re.search(r"цорын ганц|онцгой эрх|\bsole\b|\bexclusive\b", low)),
                        key_quotes=quotes, price_cap_pct=cap, previous_amount=prev, **common)

    # 1. emergency memo
    if any(w in low for w in URGENT_EVIDENCE_WORDS) and ("албан бичиг" in low or "memo" in low):
        m = re.search(r"(?:Хэнээс|From)\s*:\s*([^\n]+)", text)
        issuer = m.group(1).strip() if m else text.strip().splitlines()[0].strip()
        dates = _mn_dates(flat)
        quotes = [q for q in (_sentence_with(flat, ["эвдэр", "зогс", "failure", "outage"]),
                              _sentence_with(flat, ["эрсдэл", "risk"])) if q]
        return Evidence(kind="emergency_memo", issuer=issuer, beneficiary="", issued=dates[0] if dates else _en_date(flat),
                        valid_until=None, exclusive=False, key_quotes=quotes, **common)
    return None


def read_evidence(path: str) -> Evidence:
    """Read an evidence PDF: distributor / authorisation letter (English), or an emergency
    memo, original contract or project owner letter (Mongolian or English)."""
    pages = [p.extract_text() or "" for p in PdfReader(path).pages]
    text = "\n".join(pages)
    flat = " ".join(text.split())                     # one line, single spaces

    special = _read_special_evidence(text, flat, path)
    if special:
        special.text_chars = len(flat)
        return special
    ev = _read_letter(text, flat, path)
    ev.text_chars = len(flat)
    return ev


def _read_letter(text: str, flat: str, path: str) -> Evidence:
    """Distributor / authorisation letter (English)."""

    company = r"[A-Z][\w&]*(?: [A-Z][\w&]*)* (?:Pte\. Ltd\.|Pte Ltd|Co\., Ltd\.|Ltd\.|LLC|Inc\.|GmbH|Corporation)"
    m = re.search(company, flat)
    issuer = m.group(0) if m else ""

    m = re.search(r"subsidiary of (" + company + ")", flat)
    parent = m.group(1) if m else ""
    brand = issuer.split()[0] if issuer else ""
    is_manufacturer = bool(brand) and (brand in parent or "manufacturer" in flat.lower())

    m = re.search(r"certify that ([A-Z][\w&. -]*?(?:LLC|Ltd\.?|ХХК))", flat)
    beneficiary = m.group(1) if m else ""

    m = re.search(r"\bin ([A-Z][\w ]*?)\s*\(\W*Territory\W*\)", flat)
    territory = m.group(1).strip() if m else ""

    issued = _en_date(flat)
    m = re.search(r"valid until (\d{1,2} [A-Za-z]+ \d{4})", flat, re.I)
    valid_until = _en_date(m.group(1)) if m else None

    # Schedule: lines after the "SCHEDULE" heading; join wrapped lines (open bracket or trailing '&').
    categories = []
    m = re.search(r"^\s*SCHEDULE\s*$", text, re.M)
    if m:
        for raw in text[m.end():].splitlines():
            line = raw.strip()
            if not line or line.lower().startswith("docusign"):
                continue
            if categories and (categories[-1].count("(") > categories[-1].count(")")
                               or categories[-1].endswith("&")):
                categories[-1] += " " + line
            else:
                categories.append(line)

    # Exclusive only if a sentence about the supplier itself says exclusive/sole.
    exclusive = False
    for sentence in re.split(r"(?<=\.)\s+(?=\d+\.|[A-Z])", flat):
        about_supplier = (beneficiary and beneficiary in sentence) or re.search(r"\bDistributor\b", sentence)
        if about_supplier and re.search(r"\b(exclusive|exclusively|sole|solely)\b", sentence, re.I):
            exclusive = True

    quotes = []
    for anchor in (beneficiary, "wholly owned subsidiary", "valid until"):
        pos = flat.find(anchor) if anchor else -1
        if pos >= 0:
            quotes.append(_snippet(flat, pos, 13 if anchor == beneficiary else 12))

    low = flat.lower()
    if exclusive:
        kind = "exclusivity"
    elif "distributor" in low or "dealer" in low or "reseller" in low:
        kind = "distributor_letter"
    else:
        kind = "other"

    return Evidence(kind=kind, issuer=issuer, issuer_is_manufacturer=is_manufacturer,
                    beneficiary=beneficiary, territory=territory, product_categories=categories,
                    issued=issued, valid_until=valid_until, exclusive=exclusive,
                    key_quotes=quotes, source_file=path)


# ----------------------------------------------------------------- 4. budget

def check_budget(request: Request, amount_incl_vat: float) -> Finding:
    """Compare the purchase amount with the request's budget, or with a matching mock budget line."""
    budget = request.budget_amount
    line = None
    if budget is None and request.budgeted is False:
        # the unit ticked Төсөвгүй: a keyword match on some budget line must not overrule that
        return Finding("check_budget", "flag",
                       "Төсөвгүй худалдан авалт: ТУЗ-өөр шийдвэрлүүлнэ (4.3); яаралтай бол ГЗ-ын "
                       "урьдчилсан зөвшөөрөл авна (7.2).", "4.3",
                       {"budget": None, "amount": amount_incl_vat, "budget_line": None, "unbudgeted": True})
    if budget is None:
        words = " ".join([request.purpose] + request.requested_items).lower()
        for b in _load_mock("budget.json")["lines"]:
            if b["unit"].lower() in request.unit.lower() and any(k in words for k in b["keywords"]):
                line, budget = b, float(b["amount"])
                break
    data = {"budget": budget, "amount": amount_incl_vat, "budget_line": line["item"] if line else None}

    if budget is None:
        if request.budgeted is False:
            return Finding("check_budget", "flag",
                           "Төсөвгүй худалдан авалт: ТУЗ-өөр шийдвэрлүүлнэ (4.3); яаралтай бол ГЗ-ын "
                           "урьдчилсан зөвшөөрөл авна (7.2).", "4.3", data)
        return Finding("check_budget", "ask",
                       "НИЙТ ТӨСӨВТ ДҮН хоосон, төсвийн мөр олдсонгүй. Төсөвгүй бол ТУЗ шийдвэрлэнэ (4.3), "
                       "яаралтай бол ГЗ-ын урьдчилсан зөвшөөрөл шаардлагатай (7.2).", "4.3", data)
    if amount_incl_vat > budget:
        return Finding("check_budget", "flag",
                       f"Худалдан авалтын дүн {amount_incl_vat:,.0f}₮ төсөв {budget:,.0f}₮-өөс хэтэрсэн (4.3).",
                       "4.3", data)
    return Finding("check_budget", "ok",
                   f"Төсөвт багтсан: {amount_incl_vat:,.0f}₮ ≤ {budget:,.0f}₮.", "4.3", data)


# ----------------------------------------------------------------- 5. master contract

def check_master_contract(supplier: str, category: str) -> Finding:
    """Journal 9.4.3: if the bank has a master contract for this category, buy from that supplier."""
    cat = category.lower()
    sup = _norm_name(supplier)
    for c in _load_mock("master_contracts.json")["contracts"]:
        if not any(re.search(r"\b" + re.escape(k.lower()), cat) for k in c["keywords"]):
            continue
        names = {_norm_name(n) for n in [c["supplier"]] + c["aliases"]}
        data = {"contract_id": c["id"], "contract_supplier": c["supplier"], "category": c["category"]}
        if sup in names:
            return Finding("check_master_contract", "ok",
                           f"Мастер гэрээт нийлүүлэгч ({c['id']}).", "9.4.3", data)
        return Finding("check_master_contract", "flag",
                       f"{c['category']} ангилалд {c['supplier']}-тэй мастер гэрээ ({c['id']}) байна. "
                       f"Өөр нийлүүлэгчээс авах үндэслэл шаардлагатай (9.4.3).", "9.4.3", data)
    return Finding("check_master_contract", "ok",
                   "Энэ ангилалд мастер гэрээ байхгүй, 9.4.3 саад болохгүй.", "9.4.3", {"category": category})


# ----------------------------------------------------------------- 6. approvers

def lookup_approvers(amount_incl_vat: float, unit: str, method: str, request: Request) -> list[Approver]:
    """Signers from the authority matrix by VAT-incl amount and unit, plus the named reviewers."""
    matrix = _load_mock("approval_matrix.json")
    unit_low = unit.lower()
    groups = {g for g, words in matrix["unit_groups"].items() if any(w in unit_low for w in words)}

    band = next(b for b in matrix["bands"] if b["max"] is None or amount_incl_vat <= b["max"])
    rows = [r for r in band["rows"] if "only" not in r or r["only"] in groups]
    # Slide 9: for Office Management (HR director) and Marketing purchases the unit's own
    # director signs as the approving director. That director IS the unit's "Хариуцсан
    # захирал", so the generic row is dropped instead of listing the same seat twice.
    if any("only" in r for r in rows):
        rows = [r for r in rows if r["role"] != matrix.get("replaced_by_unit_director", "Хариуцсан захирал")]

    board = matrix["board"]
    if amount_incl_vat > board["min"] and board["method_contains"] in method.lower():
        rows = [board["row"]] + rows

    names = {"budget_reviewer": request.budget_reviewer,
             "procurement_reviewer": request.procurement_reviewer,
             "preparer": request.preparer}
    out = [Approver(order=r["order"], role=r["role"], action=r["action"], sheet_row=r["sheet_row"])
           for r in rows]
    for r in matrix["always"]:
        out.append(Approver(order=r["order"], role=r["role"], action=r["action"],
                            sheet_row=r["sheet_row"], name=names.get(r.get("name_from"), "")))
    return out
