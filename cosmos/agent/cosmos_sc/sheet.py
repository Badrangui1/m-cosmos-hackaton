"""Fill the "Тусгай нөхцөл" decision sheet (Part C).

Why not openpyxl for writing: the template has form-control checkboxes
(xl/ctrlProps + VML), drawing shapes and external links. openpyxl drops those
on save. So we copy the .xlsx zip entry by entry and edit only the few XML
parts we need with small, targeted string edits:

  xl/worksheets/sheet1.xml   cell values (inline strings), row heights, merges
  xl/styles.xml              two extra cell styles (wrapped text) appended
  xl/ctrlProps/ctrlPropN.xml checked="Checked" on the chosen checkbox
  xl/drawings/vmlDrawing1.vml  <x:Checked>1</x:Checked> (legacy view of the same box)
  xl/workbook.xml            fullCalcOnLoad="1" so Excel recalculates formulas
  calcChain.xml              removed (Excel rebuilds it)

Everything else is copied byte-for-byte.
"""
from __future__ import annotations

import math
import re
import zipfile
from datetime import date
from xml.sax.saxutils import escape

from .models import Decision, Finding

SHEET = "xl/worksheets/sheet1.xml"
SHEET_RELS = "xl/worksheets/_rels/sheet1.xml.rels"
VML = "xl/drawings/vmlDrawing1.vml"
EMU_PER_PT = 12700

# Rows of the template (1-based Excel rows)
ITEM_ROWS = list(range(12, 18))          # 6 item rows
CONDITION_ROWS = {1: 23, 2: 24, 3: 25, 4: 26, 5: 27}
SIGNER_ROWS = {"Баталсан": 41, "Зөвшөөрсөн": 42, "Төсөв хянасан": 43,
               "ХА хянасан": 44, "Бэлтгэсэн": 45}
FINDINGS_START_ROW = 50

# Which K-column note row a finding belongs to (by Finding.check)
NOTE_ROW_BY_CHECK = {
    "check_math": 12, "check_scope": 12, "build_sheet_lines": 12,
    "price_history": 12, "read_quote": 7,
    "check_master_contract": 22, "proof_gate": 22,   # condition itself is written to K22 separately
    "draft_justification": 30,
    "check_contract_required": 33,
    "check_budget": 36,
    "method_by_amount": 37, "check_validity": 37,
    "lookup_approvers": 41, "check_approver_conflict": 41,
}

SEVERITY_LABEL = {"ok": "OK", "flag": "АНХААР", "ask": "ТОДРУУЛАХ"}
CONFIDENCE_LABEL = {"high": "өндөр", "medium": "дунд", "low": "бага"}

# Existing template styles we reuse (index into cellXfs)
STYLE_MONEY = 11       # #,##0 with border (I12, I18, I20)
STYLE_MONEY_LEFT = 39  # #,##0 left (D37)
STYLE_ITEM_TEXT = 47   # border, left/top, wrap
STYLE_NOTE = 24        # K-column note (red on fill)
STYLE_HEADER = 17      # bold, left


# ---------------------------------------------------------------- small helpers

def col_index(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


def split_ref(ref: str) -> tuple[str, int]:
    m = re.fullmatch(r"([A-Z]+)(\d+)", ref)
    return m.group(1), int(m.group(2))


def excel_date(d: date) -> int:
    return (d - date(1899, 12, 30)).days


def money(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def estimate_lines(text: str, chars_per_line: int) -> int:
    return sum(max(1, math.ceil(len(part) / chars_per_line)) for part in str(text).split("\n"))


def finding_text(f: Finding) -> str:
    clause = f" (журам {f.clause})" if f.clause else ""
    return f"[{SEVERITY_LABEL.get(f.severity, f.severity)}] {f.message}{clause}"


class Formula:
    """A formula cell with a cached value (what Excel shows before recalculation)."""
    def __init__(self, expr: str, cached: float):
        self.expr, self.cached = expr, cached


# ---------------------------------------------------------------- sheet XML editor

class SheetXml:
    """Targeted edits on sheet1.xml text. Untouched cells stay byte-identical."""

    def __init__(self, xml: str):
        self.xml = xml

    def _cell_re(self, ref):
        return re.compile(rf'<c r="{ref}"(?P<attrs>[^>]*?)(?:/>|>(?P<body>.*?)</c>)', re.S)

    def get_style(self, ref):
        m = self._cell_re(ref).search(self.xml)
        if m:
            s = re.search(r'\bs="(\d+)"', m.group("attrs"))
            return s.group(1) if s else None
        return None

    def set(self, ref, value, style=None):
        style = str(style) if style is not None else self.get_style(ref)
        s_attr = f' s="{style}"' if style is not None else ""
        if value is None or value == "":
            new = f'<c r="{ref}"{s_attr}/>'
        elif isinstance(value, Formula):
            new = (f'<c r="{ref}"{s_attr}><f>{escape(value.expr)}</f>'
                   f'<v>{round(float(value.cached), 2)!r}</v></c>')
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            num = round(float(value), 2)
            num_txt = str(int(num)) if num == int(num) else repr(num)
            new = f'<c r="{ref}"{s_attr}><v>{num_txt}</v></c>'
        else:
            text = escape(str(value)).replace("\r", "")
            new = f'<c r="{ref}"{s_attr} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'

        m = self._cell_re(ref).search(self.xml)
        if m:
            self.xml = self.xml[:m.start()] + new + self.xml[m.end():]
        else:
            self._insert_cell(ref, new)

    def _row_match(self, row):
        return re.search(rf'<row r="{row}"(?P<attrs>[^>]*?)(?P<close>/>|>)', self.xml)

    def _ensure_row(self, row):
        m = self._row_match(row)
        if m and m.group("close") == "/>":            # <row .../>  ->  <row ...></row>
            self.xml = self.xml[:m.start()] + f'<row r="{row}"{m.group("attrs")}></row>' + self.xml[m.end():]
        elif not m:
            new_row = f'<row r="{row}"></row>'
            later = [r for r in re.finditer(r'<row r="(\d+)"', self.xml) if int(r.group(1)) > row]
            pos = later[0].start() if later else self.xml.index("</sheetData>")
            self.xml = self.xml[:pos] + new_row + self.xml[pos:]
        return self._row_match(row)

    def _insert_cell(self, ref, cell_xml):
        col, row = split_ref(ref)
        m = self._ensure_row(row)
        row_end = self.xml.index("</row>", m.end())
        insert_at = row_end
        for c in re.finditer(r'<c r="([A-Z]+)\d+"', self.xml[m.end():row_end]):
            if col_index(c.group(1)) > col_index(col):
                insert_at = m.end() + c.start()
                break
        self.xml = self.xml[:insert_at] + cell_xml + self.xml[insert_at:]

    def set_row_height(self, row, height_pt):
        m = self._ensure_row(row)
        attrs = re.sub(r'\s(ht|customHeight)="[^"]*"', "", m.group("attrs"))
        attrs += f' ht="{height_pt:g}" customHeight="1"'
        self.xml = self.xml[:m.start()] + f'<row r="{row}"{attrs}>' + self.xml[m.end():]

    def row_height(self, row, default):
        m = self._row_match(row)
        if m:
            ht = re.search(r'\bht="([\d.]+)"', m.group("attrs"))
            if ht:
                return float(ht.group(1))
        return default

    def add_merge(self, ref):
        if f'<mergeCell ref="{ref}"/>' in self.xml:
            return
        self.xml = self.xml.replace("</mergeCells>", f'<mergeCell ref="{ref}"/></mergeCells>')
        count = self.xml.count("<mergeCell ")
        self.xml = re.sub(r'<mergeCells count="\d+"', f'<mergeCells count="{count}"', self.xml)

    def update_dimension(self):
        rows = [int(r) for r in re.findall(r'<row r="(\d+)"', self.xml)]
        self.xml = re.sub(r'<dimension ref="[^"]*"/>', f'<dimension ref="B2:K{max(rows)}"/>', self.xml)


# ---------------------------------------------------------------- checkbox mapping

def checkbox_map(files: dict[str, bytes]) -> list[dict]:
    """Return every form-control checkbox with its ctrlProp file, Excel row/col and label.

    The anchor in sheet1.xml <controls> gives from/to as 0-based row + EMU offset.
    We take the vertical centre of the box and find which Excel row it falls in,
    using the real row heights of the sheet.
    """
    sheet = files[SHEET].decode("utf-8")
    rels = files[SHEET_RELS].decode("utf-8")
    vml = files.get(VML, b"").decode("utf-8", "replace")

    targets = {}
    for rel in re.findall(r"<Relationship [^>]*/>", rels):
        rid = re.search(r'Id="([^"]+)"', rel).group(1)
        target = re.search(r'Target="([^"]+)"', rel).group(1)
        targets[rid] = "xl/" + target.replace("../", "")

    default_ht = float(re.search(r'defaultRowHeight="([\d.]+)"', sheet).group(1))
    editor = SheetXml(sheet)

    def top_emu(row0):  # top edge of 0-based row, in EMU
        return sum(editor.row_height(r, default_ht) for r in range(1, row0 + 1)) * EMU_PER_PT

    def excel_row_at(emu):
        row = 1
        while top_emu(row) <= emu:
            row += 1
        return row  # 1-based row whose band contains emu

    pos = r"<xdr:col>(\d+)</xdr:col><xdr:colOff>\d+</xdr:colOff><xdr:row>(\d+)</xdr:row><xdr:rowOff>(\d+)</xdr:rowOff>"
    control_re = re.compile(rf'<control shapeId="(\d+)" r:id="(\w+)" name="([^"]*)">.*?<from>{pos}</from><to>{pos}</to>', re.S)
    boxes = []
    for m in control_re.finditer(sheet):
        shape_id, rid, name = m.group(1), m.group(2), m.group(3)
        col0, from_row, from_off = int(m.group(4)), int(m.group(5)), int(m.group(6))
        to_row, to_off = int(m.group(8)), int(m.group(9))
        centre = (top_emu(from_row) + from_off + top_emu(to_row) + to_off) / 2
        label = ""
        shape = re.search(rf'<v:shape id="_x0000_s{shape_id}".*?</v:shape>', vml, re.S)
        if shape:
            box = re.search(r"<v:textbox.*?</v:textbox>", shape.group(0), re.S)
            label = re.sub(r"<[^>]+>|\s+", " ", box.group(0)).strip() if box else ""
        boxes.append({"name": name, "shape_id": shape_id, "ctrl_prop": targets.get(rid, ""),
                      "col": chr(65 + col0), "row": excel_row_at(centre), "label": label})
    return boxes


def set_checked(files: dict[str, bytes], box: dict, checked: bool) -> None:
    prop = files[box["ctrl_prop"]].decode("utf-8")
    prop = re.sub(r'\schecked="[^"]*"', "", prop)
    if checked:
        prop = re.sub(r"(<formControlPr\b[^>]*?)\s*/>", r'\1 checked="Checked"/>', prop, count=1)
    files[box["ctrl_prop"]] = prop.encode("utf-8")

    vml = files[VML].decode("utf-8")
    shape = re.search(rf'<v:shape id="_x0000_s{box["shape_id"]}".*?</v:shape>', vml, re.S)
    if shape:
        block = re.sub(r"\s*<x:Checked>\d</x:Checked>", "", shape.group(0))
        if checked:
            block = block.replace("</x:ClientData>", "   <x:Checked>1</x:Checked>\n  </x:ClientData>")
        vml = vml[:shape.start()] + block + vml[shape.end():]
        files[VML] = vml.encode("utf-8")


# ---------------------------------------------------------------- styles / workbook

def add_wrap_styles(styles_xml: str) -> tuple[str, int, int]:
    """Append two cell styles; return (xml, boxed_wrap_index, plain_wrap_index)."""
    m = re.search(r'<cellXfs count="(\d+)">', styles_xml)
    count = int(m.group(1))
    boxed = ('<xf numFmtId="0" fontId="3" fillId="0" borderId="5" xfId="0" applyFont="1" applyBorder="1" '
             'applyAlignment="1"><alignment horizontal="left" vertical="top" wrapText="1"/></xf>')
    plain = ('<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1" '
             'applyAlignment="1"><alignment horizontal="left" vertical="top" wrapText="1"/></xf>')
    styles_xml = styles_xml.replace("</cellXfs>", boxed + plain + "</cellXfs>", 1)
    styles_xml = styles_xml.replace(m.group(0), f'<cellXfs count="{count + 2}">', 1)
    return styles_xml, count, count + 1


def drop_calc_chain(files: dict[str, bytes]) -> None:
    files.pop("xl/calcChain.xml", None)
    rels = files["xl/_rels/workbook.xml.rels"].decode("utf-8")
    rels = re.sub(r'<Relationship [^>]*Target="calcChain.xml"/>', "", rels)
    files["xl/_rels/workbook.xml.rels"] = rels.encode("utf-8")
    ct = files["[Content_Types].xml"].decode("utf-8")
    ct = re.sub(r'<Override PartName="/xl/calcChain.xml"[^>]*/>', "", ct)
    files["[Content_Types].xml"] = ct.encode("utf-8")
    wb = files["xl/workbook.xml"].decode("utf-8")
    if "fullCalcOnLoad" not in wb:
        wb = re.sub(r"<calcPr\b", '<calcPr fullCalcOnLoad="1"', wb, count=1)
    files["xl/workbook.xml"] = wb.encode("utf-8")


def fix_shared_string_count(files: dict[str, bytes], sheet_xml: str) -> None:
    """We replaced some shared-string cells with inline strings: keep sst count honest."""
    sst = files["xl/sharedStrings.xml"].decode("utf-8")
    used = len(re.findall(r'<c [^>]*t="s"', sheet_xml))
    sst = re.sub(r'(<sst\b[^>]*?)count="\d+"', rf'\g<1>count="{used}"', sst, count=1)
    files["xl/sharedStrings.xml"] = sst.encode("utf-8")


# ---------------------------------------------------------------- main entry

def fill_sheet(template_xlsx: str, decision: Decision, out_xlsx: str) -> str:
    """Copy the template and fill it from the Decision. Returns out_xlsx."""
    with zipfile.ZipFile(template_xlsx) as zin:
        infos = zin.infolist()
        files = {i.filename: zin.read(i.filename) for i in infos}

    sh = SheetXml(files[SHEET].decode("utf-8"))
    styles_xml, WRAP_BOX, WRAP_PLAIN = add_wrap_styles(files["xl/styles.xml"].decode("utf-8"))
    files["xl/styles.xml"] = styles_xml.encode("utf-8")
    d, req, q = decision, decision.request, decision.quote
    notes: dict[int, list[str]] = {}

    # --- header
    sh.set("D5", req.unit)
    sh.set("D6", req.purpose)
    sh.set("D7", q.supplier)
    sh.set("D8", excel_date(d.decision_date))
    sh.set("I7", f"Үнийн санал №{q.number}" if q.number else "")
    sh.set("I8", "")

    # --- items (max 6 rows; more -> 5 + one aggregate row)
    lines = list(d.sheet_lines)
    if len(lines) > len(ITEM_ROWS):
        rest = lines[5:]
        notes.setdefault(12, []).append(
            f"{len(lines)} мөр байсан тул 6-р мөрөнд үлдсэн {len(rest)} мөрийг нэгтгэв.")
        lines = lines[:5] + [None]
    for i, row in enumerate(ITEM_ROWS):
        if i >= len(lines):
            for col in "CDEFGHI":
                sh.set(f"{col}{row}", None, STYLE_MONEY if col in "HI" else None)
            continue
        ln = lines[i]
        if ln is None:  # aggregate row
            total = sum(x.total_ex_vat for x in d.sheet_lines[5:])
            values = {"C": f"Бусад ({len(d.sheet_lines) - 5} мөр)", "D": "Үнийн санал хавсралтыг үзнэ үү",
                      "E": "", "F": "", "G": None, "H": None, "I": total}
        else:
            values = {"C": ln.name, "D": ln.spec, "E": ln.quality, "F": ln.unit, "G": ln.qty,
                      "H": ln.unit_price_ex_vat, "I": ln.total_ex_vat}
        sh.set(f"B{row}", i + 1)
        for col, val in values.items():
            style = STYLE_MONEY if col in "HI" else (STYLE_ITEM_TEXT if col in "CDE" else None)
            sh.set(f"{col}{row}", val, style)
        n = max(estimate_lines(values["C"], 55), estimate_lines(values["D"] or "", 20),
                estimate_lines(values["E"] or "", 16))
        sh.set_row_height(row, min(max(15.6, 15 * n), 150))

    # --- totals: keep formulas, set cached values; Excel recalculates on open.
    # Line prices are the quote's own (÷ 1.1); a discount is taken once, here, in plain sight.
    from .rules import discount_factor
    line_sum = sum(x.total_ex_vat for x in d.sheet_lines)
    share = round((1 - discount_factor(q)) * 100, 4)
    if share > 0:
        sh.set("I18", Formula(f"ROUND(SUM(I12:I17)*(1-{share:g}%),2)", d.amount_ex_vat))
        sh.set("B18", f"Дүн (хөнгөлөлт {share:g}% хассан)")
        notes.setdefault(18, []).append(
            f"Нэгж үнэ = үнийн саналын үнэ ÷ 1.1 (НӨАТ-гүй). Мөрийн нийлбэр {money(line_sum)} − "
            f"хөнгөлөлт {share:g}% ({money(line_sum - d.amount_ex_vat)}) = {money(d.amount_ex_vat)}.")
    else:
        sh.set("I18", Formula("+SUM(I12:I17)", d.amount_ex_vat))
        if abs(line_sum - d.amount_ex_vat) > 1:
            notes.setdefault(18, []).append(
                f"Мөрүүдийн нийлбэр {money(line_sum)} нь Дүн {money(d.amount_ex_vat)}-тай таарахгүй байна.")
    sh.set("I19", d.vat, STYLE_MONEY)
    sh.set("I20", Formula("+I18+I19", d.amount_incl_vat))

    # --- special condition: checkbox + visible fallback mark
    boxes = checkbox_map(files)
    cond = d.condition
    for no, row in CONDITION_ROWS.items():
        for box in boxes:
            if box["col"] == "B" and box["row"] == row:
                set_checked(files, box, no == cond.condition_no)
        if no == cond.condition_no:
            sh.set(f"F{row}", f"☑ Сонгосон (итгэл: {CONFIDENCE_LABEL.get(cond.confidence, cond.confidence)})")
    # budget checkboxes on the "Төсөв хянасан" row (labels Төсөвтэй / Төсөвгүй)
    if req.budgeted is not None:
        for box in boxes:
            if box["row"] == SIGNER_ROWS["Төсөв хянасан"] and "Төсөвтэй" in box["label"]:
                set_checked(files, box, req.budgeted)
            if box["row"] == SIGNER_ROWS["Төсөв хянасан"] and "Төсөвгүй" in box["label"]:
                set_checked(files, box, not req.budgeted)
    cond_note = (f"Нөхцөл {cond.condition_no}: {cond.condition_name}, итгэл "
                 f"{CONFIDENCE_LABEL.get(cond.confidence, cond.confidence)}" if cond.condition_no
                 else "Тусгай нөхцөл тогтоогдоогүй")
    notes.setdefault(22, []).insert(0, cond_note)

    # --- justification
    sh.set("B30", d.justification, WRAP_BOX)
    sh.set_row_height(30, max(37.5, 15 * estimate_lines(d.justification, 150) + 6))
    notes.setdefault(30, []).append("Агентын төсөл — ХА мэргэжилтэн хянаж батална")
    if d.judgement:
        notes[30].append(f"ХА мэргэжилтний үнэлгээ (3.6, 2-р нөхцөл): {d.judgement}")

    # --- other conditions
    sh.set("D33", d.payment_terms or "Дутуу: нийлүүлэгчээс тодруулах")
    sh.set("D34", d.delivery or "Дутуу: нийлүүлэгчээс тодруулах")
    sh.set("D35", d.warranty or "Дутуу: нийлүүлэгчээс тодруулах")
    if req.budget_amount is not None:
        sh.set("D36", req.budget_amount, STYLE_MONEY_LEFT)
    else:
        sh.set("D36", "Дутуу: нэгжээс тодруулах")
    sh.set("D37", d.amount_incl_vat, STYLE_MONEY_LEFT)
    if not d.payment_terms and not any(f.check == "check_contract_required" for f in d.findings):
        notes.setdefault(33, []).append("Төлбөрийн нөхцөл үнийн саналд алга")

    # --- signers
    by_row: dict[int, list] = {}
    for a in sorted(d.approvers, key=lambda a: (a.order is None, a.order or 0)):
        if a.sheet_row in SIGNER_ROWS:
            by_row.setdefault(SIGNER_ROWS[a.sheet_row], []).append(a)
    for row, people in by_row.items():
        names = "; ".join(a.name or "__________" for a in people)
        roles = "; ".join(a.role for a in people)
        sh.set(f"D{row}", f"Нэр: {names}\nАлбан тушаал: {roles}")

    # --- e-approval trail: who decided, and when, in the Signature / Remarks columns
    role_row = {a.role: SIGNER_ROWS[a.sheet_row] for a in d.approvers if a.sheet_row in SIGNER_ROWS}
    stamps: dict[int, list[str]] = {}
    for s in d.approvals:
        row = role_row.get(s.get("role"))
        if row:
            stamps.setdefault(row, []).append(
                f"{s['role']}: {s['decision']} {s.get('at', '')}" + (f" — {s['comment']}" if s.get("comment") else ""))
    for row, items in stamps.items():
        sh.set(f"F{row}", "Цахимаар", WRAP_PLAIN)
        sh.set(f"G{row}", "\n".join(items), WRAP_PLAIN)
        sh.set_row_height(row, max(sh.row_height(row, 30), 15 * sum(estimate_lines(t, 40) for t in items) + 6))

    # --- K-column notes: findings per row (replaces the client's "Автоматаар..." notes)
    for f in d.findings:
        row = NOTE_ROW_BY_CHECK.get(f.check)
        if row:
            notes.setdefault(row, []).append(finding_text(f))
    for ref in ("K12", "K22", "K30", "K33", "K34", "K35", "K37", "K41", "K42", "K43", "K44", "K45"):
        sh.set(ref, "", STYLE_NOTE)  # clear the client's instructions first
    for row, items in notes.items():
        sh.set(f"K{row}", " | ".join(items) if items else "", STYLE_NOTE)

    # --- draft banner: a sheet with red issues must not look ready to sign
    if d.blockers:
        sh.set("B1", f"ТӨСӨЛ — БАТЛАГДААГҮЙ: батлуулахын өмнө {len(d.blockers)} зүйл шийдэх "
                     f"(доор {FINDINGS_START_ROW}-р мөрөөс)", STYLE_HEADER)
        sh.add_merge("B1:I1")
        sh.set_row_height(1, 21)

    # --- printable list below the form: one line per issue (the same red / yellow cards the
    # person saw), then the e-approval trail. Details stay in column K next to their row.
    sh.set(f"B{FINDINGS_START_ROW}", "АГЕНТЫН ТЭМДЭГЛЭЛ — шийдэх / шалгах зүйлс", STYLE_HEADER)
    if d.checks or d.blockers:
        rows_text = [f"ШИЙДЭХ: {b}" for b in d.blockers] + [f"ШАЛГАХ: {c}" for c in d.checks]
    else:   # no cards given (older callers): list the findings that are not OK
        rows_text = [f"{i}. {finding_text(f)}" for i, f in
                     enumerate((f for f in d.findings if f.severity != "ok"), 1)]
    rows_text = rows_text or ["Анхаарах зүйл илрээгүй."]
    if d.approvals:
        rows_text.append("ЦАХИМ БАТЛАЛТ: " + "; ".join(
            f"{s['role']} — {s['decision']} {s.get('at', '')}" for s in d.approvals))
    for i, text in enumerate(rows_text):
        row = FINDINGS_START_ROW + 1 + i
        sh.set(f"B{row}", text, WRAP_PLAIN)
        sh.add_merge(f"B{row}:I{row}")
        sh.set_row_height(row, 15 * estimate_lines(text, 150) + 3)

    sh.update_dimension()
    files[SHEET] = sh.xml.encode("utf-8")
    fix_shared_string_count(files, sh.xml)
    drop_calc_chain(files)

    # --- write: same entry order and compression as the template
    with zipfile.ZipFile(out_xlsx, "w") as zout:
        for info in infos:
            if info.filename in files:
                zout.writestr(info, files[info.filename], compress_type=info.compress_type)
    return out_xlsx
