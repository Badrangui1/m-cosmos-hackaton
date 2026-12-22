"""Generate 10 mock "Тусгай нөхцөл" (special-conditions / sole-source) test cases.

Each case folder mirrors the real sample in
  M Hackaton Procurement/Тусгай нөхцөл даалгавар/
  - <...> даалгавар.xlsx       task sheet (copy of the real template, header cells changed)
  - <...> sanal.pdf|.xlsx      supplier quote (name contains "sanal" so the agent finds it)
  - <...>.pdf                  evidence letter(s)
  - expected.json              what a correct agent should conclude (per журам 3.6 etc.)

All companies, brands, people and documents are fictional.
PDFs are printed with headless Edge from HTML, so the text is extractable with pypdf.

Run:  py mock_cases\\make_mocks.py      (from the COSMOS folder)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import date
from html import escape

import openpyxl
from openpyxl.styles import Alignment, Border, Font, Side

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "agent"))
from cosmos_sc.sheet import SheetXml  # noqa: E402  (XML-level edit keeps checkboxes/shapes)

TEMPLATE = os.path.join(ROOT, "M Hackaton Procurement", "Тусгай нөхцөл даалгавар", "261207 Tусгай ХА даалгавар.xlsx")
OUT = os.path.join(ROOT, "mock_cases", "Тусгай нөхцөл")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
TODAY = date(2026, 12, 14)


def m(x: float) -> str:
    return f"{x:,.2f} ₮"


# ------------------------------------------------------------------ PDF via Edge

def html_to_pdf(html: str, pdf_path: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "doc.html")
        with open(src, "w", encoding="utf-8") as f:
            f.write(html)
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        f"--user-data-dir={os.path.join(tmp, 'prof')}",
                        f"--print-to-pdf={pdf_path}", "file:///" + src.replace("\\", "/")],
                       check=True, capture_output=True, timeout=120)


CSS = """
<style>
 @page { size: A4; margin: 16mm 14mm; }
 body { font-family: Arial, sans-serif; font-size: 10.5pt; color: #111; }
 h1 { font-size: 15pt; text-align: center; margin: 14px 0; }
 h2 { font-size: 12pt; }
 table.q { border-collapse: collapse; width: 100%; font-size: 9pt; }
 table.q td, table.q th { border: 1px solid #444; padding: 3px 4px; vertical-align: middle; }
 .r { text-align: right; } .small { font-size: 9pt; color: #333; }
 .head { font-weight: bold; font-size: 13pt; } p { margin: 6px 0; line-height: 1.35; }
 .sched p { margin: 2px 0; } .page { page-break-before: always; }
</style>"""


# ------------------------------------------------------------------ quote (PDF)

def quote_pdf(c: dict, path: str) -> None:
    q = c["quote"]
    rows = []
    for i, ln in enumerate(q["lines"], 1):
        total = ln.get("total", ln["qty"] * ln["price"])
        name = escape(ln["name"])
        if ln.get("spec"):   # multi-line cell: deliberately harder layout for the parser
            name += "".join(f"<br>- {escape(s)}" for s in ln["spec"])
        nowrap = "" if ln.get("spec") else " style='white-space:nowrap'"
        rows.append(f"<tr><td>{i}</td><td{nowrap}>{name}</td><td>{escape(ln['warranty'])}</td>"
                    f"<td>{escape(ln.get('delivery', 'Бэлэн'))}</td><td class=r>{ln['qty']:g}</td>"
                    f"<td class=r>{m(ln['price'])}</td><td class=r>{m(total)}</td></tr>")
    subtotal = q.get("subtotal_printed", sum(l.get("total", l["qty"] * l["price"]) for l in q["lines"]))
    totals = [f"<p>Нийт төлбөр /НӨАТ орсон/ {m(subtotal)}</p>"]
    if q.get("discount_pct"):
        disc = round(subtotal * q["discount_pct"] / 100, 2)
        totals.append(f"<p>Хөнгөлөлт {q['discount_pct']:g}% {m(disc)}</p>")
        totals.append(f"<p>Нийт төлбөр /НӨАТ орсон/ {m(subtotal - disc)}</p>")
    pay = f"<p>Төлбөрийн нөхцөл: {escape(q['payment'])}</p>" if q.get("payment") else ""
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">{CSS}</head><body>
<div class=head>{escape(q['supplier'].upper())}</div>
<div class=small>{escape(q['supplier'])}, {escape(q['address'])}</div>
<div class=small>УТАС: {escape(q['phone'])}; WWW.{escape(q['web'].upper())}</div>
<h1>ҮНИЙН САНАЛ</h1>
<p>ХЭНД: М Банк ХК Дугаар: {escape(q['number'])}</p>
<p>ХАЯГ: Огноо: {q['date'].strftime(q.get('date_fmt', '%m/%d/%Y'))}</p>
<table class=q><tr><th>Д/д</th><th>Барааны нэр</th><th>Баталгаат хугацаа</th><th>Нийлүүлэх хугацаа</th>
<th>Тоо</th><th>Нэгж үнэ /НӨАТ орсон/</th><th>Эцсийн үнэ /НӨАТ орсон/</th></tr>
{''.join(rows)}</table>
{''.join(totals)}
<p>ХҮЧИНТЭЙ ХУГАЦАА: {escape(q['validity'])}</p>
{pay}
<p>БАТАЛГААЖУУЛСАН: {escape(q['signer'])} {escape(q['signer_title'])}</p>
<p class=small>Борлуулагч: {escape(q['signer'])}<br>И-мэйл: sales@{escape(q['web'])}</p>
</body></html>"""
    html_to_pdf(html, path)


# ------------------------------------------------------------------ quote (XLSX)

def quote_xlsx(c: dict, path: str) -> None:
    q = c["quote"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Үнийн санал"
    thin = Side(style="thin")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws["A1"] = "ҮНИЙН САНАЛ"
    ws["A1"].font = Font(bold=True, size=14)
    info = [("Оролцогчийн нэр", q["supplier"]), ("Огноо", q["date"]), ("Хүлээн авагч", "М Банк ХК"),
            ("Холбоо барих", f"{q['signer']}, {q['phone']}"), ("И-мэйл", f"sales@{q['web']}")]
    r = 3
    for label, val in info:
        ws.cell(r, 1, label).font = Font(bold=True)
        cell = ws.cell(r, 3, val)
        if isinstance(val, date):
            cell.number_format = "yyyy-mm-dd"
        r += 1
    r += 1
    head = ["№", "Бараа, үйлчилгээний нэр", "Техникийн тодорхойлолт", "Хэмжих нэгж", "Тоо",
            "Нэгж үнэ (НӨАТ орсон)", "Нийт үнэ (НӨАТ орсон)", "Баталгаат хугацаа", "Нийлүүлэх хугацаа"]
    for j, h in enumerate(head, 1):
        cell = ws.cell(r, j, h)
        cell.font, cell.border = Font(bold=True), box
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for i, ln in enumerate(q["lines"], 1):
        r += 1
        vals = [i, ln["name"], "\n".join(ln.get("spec", [])), ln.get("unit", "ш"), ln["qty"], ln["price"],
                ln.get("total", ln["qty"] * ln["price"]), ln["warranty"], ln.get("delivery", "Бэлэн")]
        for j, v in enumerate(vals, 1):
            cell = ws.cell(r, j, v)
            cell.border = box
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if j in (6, 7):
                cell.number_format = "#,##0.00"
    r += 1
    ws.cell(r, 6, "Нийт дүн").font = Font(bold=True)
    ws.cell(r, 7, f"=SUM(G{r - len(q['lines'])}:G{r - 1})").number_format = "#,##0.00"
    r += 2
    terms = [("Төлбөрийн нөхцөл", q.get("payment")), ("Нийлүүлэх хугацаа", q.get("delivery_terms")),
             ("Баталгаат хугацаа", q.get("warranty_terms")), ("Хүчинтэй хугацаа", q["validity"])]
    for label, val in terms:
        if val:
            ws.cell(r, 1, label).font = Font(bold=True)
            ws.cell(r, 3, val)
            r += 1
    for col, w in zip("ABCDEFGHI", (6, 38, 44, 10, 7, 18, 18, 14, 16)):
        ws.column_dimensions[col].width = w
    wb.save(path)


# ------------------------------------------------------------------ evidence

def distributor_letter(e: dict, path: str) -> None:
    sched = "".join(f"<p>{escape(s)}</p>" for s in e["schedule"])
    if e["exclusive"]:
        appoint = (f"We certify that {e['beneficiary']} (“Distributor”) is currently our sole and exclusive "
                   f"distributor of the {e['brand']} brand products listed in the Schedule to this letter "
                   f"(“Products”) in the Territory pursuant to a distributorship agreement between {e['brand']} and Distributor. "
                   f"No other party is authorised to import or resell the Products in the Territory.")
    else:
        appoint = (f"We certify that {e['beneficiary']} (“Reseller”) is currently one of our authorised resellers "
                   f"for the {e['brand']} brand products listed in the Schedule to this letter (“Products”) in the "
                   f"Territory pursuant to a reseller agreement between {e['brand']} and Reseller. Products may also be "
                   f"supplied in the Territory by other authorised resellers.")
    parent = (f" is a wholly owned subsidiary of {e['parent']} and" if e.get("parent") else "")
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">{CSS}</head><body>
<p style="margin-top:40px">{e['issued'].day} {e['issued'].strftime('%B %Y')}</p>
<h2>Letter of Certification</h2>
<p>1. {e['issuer']} (“{e['brand']}”){parent} is responsible for the sale of {e['brand']} brand products in {e['territory']} (“Territory”) directly or through its authorised partners.</p>
<p>2. {appoint}</p>
<p>3. Products purchased other than from our authorised channels are not covered by the {e['brand']} warranty.</p>
<p>4. This Letter of Certification is issued to facilitate the submission of sales proposals and is valid until {e['valid_until'].day} {e['valid_until'].strftime('%B %Y')} or the termination of the agreement, whichever is the earlier.</p>
<p style="margin-top:30px">Yours sincerely</p>
<p>{escape(e['signer'])}<br>{escape(e['signer_title'])}<br>{e['issuer']}</p>
<div class="page sched"><h2>SCHEDULE</h2>{sched}</div>
</body></html>"""
    html_to_pdf(html, path)


def plain_doc(title: str, body_html: str, path: str) -> None:
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">{CSS}</head><body>
<h1>{escape(title)}</h1>{body_html}</body></html>"""
    html_to_pdf(html, path)


# ------------------------------------------------------------------ task sheet

def task_xlsx(c: dict, path: str) -> None:
    t = c["task"]
    with zipfile.ZipFile(TEMPLATE) as zin:
        files = {i.filename: zin.read(i.filename) for i in zin.infolist()}
        order = [i.filename for i in zin.infolist()]
    sh = SheetXml(files["xl/worksheets/sheet1.xml"].decode("utf-8"))
    sh.set("D5", t["unit"])
    sh.set("D6", t["purpose"])
    sh.set("D36", t.get("budget"))
    if t.get("budget_flag"):
        sh.set("G36", t["budget_flag"])
    sh.set("K43", t["budget_reviewer"])
    sh.set("K44", t["procurement_reviewer"])
    sh.set("K45", f"Бэлгэсэн ажилтан: {t['preparer']}")
    files["xl/worksheets/sheet1.xml"] = sh.xml.encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zout:
        for name in order:
            zout.writestr(name, files[name])


# ------------------------------------------------------------------ the 10 cases

REVIEWERS = {"budget_reviewer": "Ч. Дагвасүмбэрэл", "procurement_reviewer": "Н. Цолмонгэрэл"}

CASES = [
    # 01 ---------------------------------------------------------------- happy path, high value
    dict(
        folder="01_server_exclusive_distributor",
        summary="Vantor сервер 2 ш, үйлдвэрлэгчийн ОНЦГОЙ дистрибьютерийн албан бичигтэй. Цэвэр (happy path) кейс, Харьцуулалтын дүнтэй.",
        task=dict(unit="Мэдээллийн технологи", purpose="Vantor server 2 серверийг авах", budget=180_000_000,
                  preparer="Т. Билгүүн, Системийн инженер", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Эм Дата ХХК", web="mdata.mn", phone="(976)-77001122",
                   address="Сөүлийн гудамж-21, Сүхбаатар дүүрэг, Улаанбаатар", number="MD-2026-1187",
                   date=date(2026, 12, 8), validity="30 Хоног", payment="Нийлүүлж, суурилуулсны дараа 100%",
                   signer="Д. Энхжин", signer_title="Борлуулалтын менежер", discount_pct=4,
                   lines=[
                       dict(name="Vantor PowerNode R750 server /2x Xeon Gold, 512GB RAM/", warranty="36 сар",
                            qty=2, price=76_500_000),
                       dict(name="Rack суурилуулалт, тохиргоо", warranty="3 сар", qty=2, price=1_850_000),
                       dict(name="Vantor OpenManage Enterprise license", warranty="12 сар", qty=2, price=2_400_000),
                   ]),
        evidence=[dict(kind="distributor", file="Vantor_certification_MDATA.pdf", brand="Vantor",
                       issuer="Vantor Systems Singapore Pte. Ltd.", parent="Vantor Systems Inc.",
                       beneficiary="MDATA LLC", territory="Mongolia", exclusive=True,
                       issued=date(2026, 2, 10), valid_until=date(2027, 2, 9),
                       signer="Daniel Koh", signer_title="Regional Director",
                       schedule=["Rack Server", "Tower Server", "Storage Array", "Server Management Software",
                                 "Networking Switch"])],
        expected=dict(condition_no=2, confidence="high", method_by_amount="Харьцуулалт",
                      notes=["Сервер = 9.3.1 тоног төхөөрөмж, license = 9.3.5 → бичгээр гэрээ",
                             "Төсөвт багтана (≈155.7 сая ≤ 180 сая)", "Үнийн санал хүчинтэй (2027.01.07 хүртэл)"])),

    # 02 ---------------------------------------------------------------- xlsx quote, non-exclusive, advance
    dict(
        folder="02_firewall_nonexclusive_advance_xlsx",
        summary="Sentrix firewall лицензийн сунгалт. Үнийн санал XLSX. Албан бичиг онцгой биш (бусад партнер ч нийлүүлж болно). 50% урьдчилгаа.",
        task=dict(unit="Мэдээллийн технологи", purpose="Sentrix firewall 2 төхөөрөмжийн лицензийг сунгах", budget=45_000_000,
                  preparer="Г. Мөнхзул, Сүлжээний инженер", **REVIEWERS),
        quote=dict(fmt="xlsx", supplier="Нетсол ХХК", web="netsol.mn", phone="(976)-70119900",
                   date=date(2026, 12, 2), validity="21 хоног", payment="50% урьдчилгаа, үлдэгдлийг лиценз идэвхжсэний дараа",
                   delivery_terms="Төлбөр хийгдсэнээс хойш 5 хоног", warranty_terms="Лицензийн хугацаанд",
                   signer="Б. Анар", lines=[
                       dict(name="Sentrix FG-600F UTP bundle subscription 1 жил", spec=["IPS, AV, Web filtering, Sandbox", "24x7 support"],
                            unit="лиценз", qty=2, price=16_800_000, warranty="12 сар", delivery="5 хоног"),
                       dict(name="Sentrix FortiAnalyzer cloud subscription", spec=["Log retention 1 year"],
                            unit="лиценз", qty=1, price=4_950_000, warranty="12 сар", delivery="5 хоног"),
                   ]),
        evidence=[dict(kind="distributor", file="Sentrix_partner_letter_NETSOL.pdf", brand="Sentrix",
                       issuer="Sentrix Networks Pte. Ltd.", parent="Sentrix Networks Inc.",
                       beneficiary="NETSOL LLC", territory="Mongolia", exclusive=False,
                       issued=date(2026, 5, 4), valid_until=date(2027, 5, 3),
                       signer="Priya Raman", signer_title="Channel Manager, APAC",
                       schedule=["Next-Generation Firewall", "Security Subscription Services",
                                 "Network Security Software", "Secure SD-WAN"])],
        expected=dict(condition_no=2, confidence="medium", method_by_amount="Харьцуулалт",
                      notes=["Онцгой эрх биш → бусад партнер байхгүйг нотлох эсвэл Харьцуулалт",
                             "Урьдчилгаа → 9.3.6 заавал гэрээ", "XLSX санал: нийлүүлэгчийн латин нэр (NETSOL LLC) alias-гүй тул нэр тулгалт алдаа гаргаж болзошгүй"])),

    # 03 ---------------------------------------------------------------- expired letter
    dict(
        folder="03_scanner_expired_letter",
        summary="Scanova баримт сканнер 6 ш. Дистрибьютерийн албан бичгийн хугацаа 2026.06.30-нд дууссан.",
        task=dict(unit="Харилцагчийн үйлчилгээний газар", purpose="Scanova scanner 6 сканнерийг салбаруудад авах",
                  budget=15_000_000, preparer="О. Сарангэрэл, Салбарын менежер", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Докутек ХХК", web="docutek.mn", phone="(976)-75553311",
                   address="Энхтайваны өргөн чөлөө-54, Баянзүрх дүүрэг, Улаанбаатар", number="DT-4412",
                   date=date(2026, 12, 10), validity="14 Хоног", payment="Нийлүүлснээс хойш 14 хоногт",
                   signer="Л. Ганбат", signer_title="Худалдааны менежер",
                   lines=[
                       dict(name="Scanova DS-780 document scanner", warranty="24 сар", qty=6, price=1_960_000),
                       dict(name="Сканнерийн суурилуулалт, драйвер тохиргоо", warranty="1 сар", qty=6, price=95_000),
                   ]),
        evidence=[dict(kind="distributor", file="Scanova_distributor_letter_DOCUTEK.pdf", brand="Scanova",
                       issuer="Scanova Asia Pte. Ltd.", parent="Scanova Corporation",
                       beneficiary="DOCUTEK LLC", territory="Mongolia", exclusive=True,
                       issued=date(2025, 7, 1), valid_until=date(2026, 6, 30),
                       signer="Kenji Mori", signer_title="Managing Director",
                       schedule=["Document Scanner", "Cheque Scanner", "Scanner Software", "Scanner Consumables"])],
        expected=dict(condition_no=2, confidence="low", fallback_method="Харьцуулалт", method_by_amount="Харьцуулалт",
                      notes=["Албан бичиг 2026.06.30-нд дууссан → шинэчилсэн албан бичиг авах эсвэл Харьцуулалт"])),

    # 04 ---------------------------------------------------------------- wrong beneficiary + master contract
    dict(
        folder="04_toner_name_mismatch_master_contract",
        summary="Rikon хор 30 ш. Албан бичигт өөр компани (DIGITAL OFFICE LLC) нэрлэгдсэн. Хорны ангилалд Принт Солюшн ХХК-тай мастер гэрээ бий (9.4.3).",
        task=dict(unit="Оффис менежмент", purpose="Rikon тонер 20 хар 10 өнгөт хорыг авах", budget=None,
                  preparer="Б. Номин, Захиргааны ажилтан", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Оффис Тек ХХК", web="officetek.mn", phone="(976)-99117788",
                   address="Их тойруу-12, Чингэлтэй дүүрэг, Улаанбаатар", number="OT/26/309",
                   date=date(2026, 12, 11), date_fmt="%Y.%m.%d", validity="10 Хоног", payment="Нэхэмжлэл ирснээс хойш 7 хоногт",
                   signer="Ц. Оюунаа", signer_title="Борлуулагч",
                   lines=[
                       dict(name="Rikon MP C3004 toner хар (black)", warranty="6 сар", qty=20, price=245_000),
                       dict(name="Rikon MP C3004 toner өнгөт (cyan/magenta/yellow)", warranty="6 сар", qty=10, price=385_000),
                   ]),
        evidence=[dict(kind="distributor", file="Rikon_certification_DigitalOffice.pdf", brand="Rikon",
                       issuer="Rikon Asia Pacific Pte. Ltd.", parent="Rikon Company Ltd.",
                       beneficiary="DIGITAL OFFICE LLC", territory="Mongolia", exclusive=True,
                       issued=date(2026, 3, 15), valid_until=date(2027, 3, 14),
                       signer="Hiroshi Tanaka", signer_title="General Manager",
                       schedule=["Multifunction Printer", "Toner Cartridge Consumables", "Production Printer"])],
        expected=dict(condition_no=2, confidence="low", fallback_method="Харьцуулалт", method_by_amount="Харьцуулалт",
                      notes=["Албан бичгийн DIGITAL OFFICE LLC ≠ Оффис Тек ХХК",
                             "Мастер гэрээ MC-2026-03 (Принт Солюшн ХХК) → 9.4.3 flag",
                             "НИЙТ ТӨСӨВТ ДҮН хоосон, budget.json-д хорны мөр байхгүй → ask"])),

    # 05 ---------------------------------------------------------------- wrong territory + stale quote
    dict(
        folder="05_mfp_wrong_territory_stale_quote",
        summary="Kyoden өнгөт MFP 2 ш (Маркетинг). Албан бичиг Казахстан, Киргизэд хамаарна. Үнийн санал 10/20-нд гарсан, 14 хоног → хугацаа дууссан.",
        task=dict(unit="Маркетингийн газар", purpose="Kyoden printer 2 өнгөтийг авах", budget=25_000_000,
                  preparer="Э. Хулан, Брэнд менежер", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Принтек ХХК", web="printek.mn", phone="(976)-72227070",
                   address="Олимпын гудамж-8, Сүхбаатар дүүрэг, Улаанбаатар", number="PR-00921",
                   date=date(2026, 10, 20), validity="14 Хоног", payment="Нийлүүлсний дараа 100%",
                   signer="А. Тэмүүлэн", signer_title="Борлуулалтын ахлах",
                   lines=[
                       dict(name="Kyoden TASKalfa 3554ci color multifunction copier", warranty="12 сар", qty=2, price=10_450_000,
                            spec=["A3 color, 35 ppm", "Duplex, DP-7140 feeder", "Delivery, installation included"]),
                       dict(name="Хувилагчийн суурь тавиур", warranty="1 сар", qty=2, price=180_000),
                   ]),
        evidence=[dict(kind="distributor", file="Kyoden_letter_PRINTEK.pdf", brand="Kyoden",
                       issuer="Kyoden Document Solutions Pte. Ltd.", parent="Kyoden Corporation",
                       beneficiary="PRINTEK LLC", territory="Kazakhstan and Kyrgyzstan", exclusive=True,
                       issued=date(2026, 1, 20), valid_until=date(2027, 1, 19),
                       signer="Aidos Serikbayev", signer_title="Country Manager, Central Asia",
                       schedule=["Multifunction Copier", "Laser Printer", "Toner Consumables"])],
        expected=dict(condition_no=2, confidence="low", fallback_method="Харьцуулалт", method_by_amount="Харьцуулалт",
                      notes=["Нутаг дэвсгэр Монгол биш",
                             "PDF-ийн 1-р мөр олон мөрт техникийн тодорхойлолттой (parser-ийн бат бөх байдлын тест)","Үнийн санал 2026.11.03-нд дууссан → 8.4 шинэчилсэн санал"])),

    # 06 ---------------------------------------------------------------- small amount + math error
    dict(
        folder="06_card_printer_math_error_small",
        summary="Zentra карт хэвлэгч 1 ш + тууз (Шууд худалдан авалтын дүн). Үнийн саналд арифметик алдаа, төлбөрийн нөхцөл байхгүй.",
        task=dict(unit="Карт төв", purpose="Zentra card printer 1 карт хэвлэгч авах", budget=3_500_000,
                  preparer="С. Дөлгөөн, Картын мэргэжилтэн", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Кардпро ХХК", web="cardpro.mn", phone="(976)-88004455",
                   address="Үндсэн хуулийн гудамж-17, Баянгол дүүрэг, Улаанбаатар", number="CP-0057",
                   date=date(2026, 12, 9), validity="7 Хоног", payment=None,
                   signer="Н. Батзаяа", signer_title="Захирал",
                   lines=[
                       dict(name="Zentra ZC350 dual-sided card printer", warranty="24 сар", qty=1, price=1_480_000),
                       dict(name="Zentra YMCKO color ribbon", warranty="1 сар", qty=3, price=420_000, total=1_350_000),
                       dict(name="PVC карт 30mil (500 ш/хайрцаг)", warranty="1 сар", qty=2, price=95_000),
                   ],
                   subtotal_printed=3_040_000),
        evidence=[dict(kind="distributor", file="Zentra_exclusive_CARDPRO.pdf", brand="Zentra",
                       issuer="Zentra Technologies Pte. Ltd.", parent="Zentra Technologies Corporation",
                       beneficiary="CARDPRO LLC", territory="Mongolia", exclusive=True,
                       issued=date(2026, 6, 1), valid_until=date(2027, 5, 31),
                       signer="Mark Ellison", signer_title="VP Sales, Asia",
                       schedule=["Card Printer", "Card Printer Ribbons and Consumables", "Card Printer Software"])],
        expected=dict(condition_no=2, confidence="high", method_by_amount="Шууд",
                      notes=["Мөр 2: 3 × 420,000 = 1,260,000 (саналд 1,350,000)",
                             "Нийт: хэвлэсэн мөрүүдийн нийлбэр 3,020,000, зөв дүн 2,930,000, саналд хэвлэсэн 3,040,000",
                             "Төлбөрийн нөхцөл байхгүй → ask (9.3.6)",
                             "≤5 сая тул Шууд аргаар авах боломжтой — тусгай нөхцөл заавал биш"])),

    # 07 ---------------------------------------------------------------- condition 1, emergency, unbudgeted
    dict(
        folder="07_ups_emergency_unbudgeted_xlsx",
        summary="Серверийн өрөөний UPS гэнэт эвдэрсэн. Нөхцөл 1 (хэвийн үйл ажиллагаа алдагдах). Яаралтай албан бичигтэй, төсөвгүй. Үнийн санал XLSX.",
        task=dict(unit="Мэдээллийн технологи", purpose="Яаралтай: серверийн өрөөний UPS 1 төхөөрөмжийг гэнэтийн эвдрэлийн улмаас солих",
                  budget=None, budget_flag="☑ Төсөвгүй", preparer="Ж. Тэмүүжин, Дата төвийн инженер", **REVIEWERS),
        quote=dict(fmt="xlsx", supplier="Пауэр Систем ХХК", web="powersystem.mn", phone="(976)-70157015",
                   date=date(2026, 12, 12), validity="7 хоног", payment="Нийлүүлж, ашиглалтад орсны дараа 100%",
                   delivery_terms="48 цаг", warranty_terms="24 сар",
                   signer="Р. Алтангэрэл", lines=[
                       dict(name="Online UPS 80kVA 3-phase", spec=["Double conversion", "Efficiency 96%", "Hot-swap modules"],
                            unit="ш", qty=1, price=48_600_000, warranty="24 сар", delivery="48 цаг"),
                       dict(name="UPS battery cabinet 40x 12V 100Ah", spec=["Runtime 20 min @ 60kW"],
                            unit="иж", qty=1, price=13_900_000, warranty="24 сар", delivery="48 цаг"),
                       dict(name="Яаралтай суурилуулалт, хуучин UPS буулгах", spec=["Шөнийн ээлжээр"],
                            unit="үйлчилгээ", qty=1, price=2_400_000, warranty="3 сар", delivery="48 цаг"),
                   ]),
        evidence=[dict(kind="memo", file="Yaraltai_albanbichig_UPS.pdf",
                       title="ЯАРАЛТАЙ АЛБАН БИЧИГ",
                       body=f"""<p>Огноо: 2026.12.12 &nbsp;&nbsp; Дугаар: МТГ-26/418</p>
<p>Хэнд: Гүйцэтгэх захирал, Худалдан авалтын нэгж</p>
<p>Хэнээс: Мэдээллийн технологийн газар</p>
<p>2026 оны 12 дугаар сарын 11-ний 03:40 цагт үндсэн дата төвийн 80kVA UPS-ийн инвертер модуль гэнэт эвдэрч,
серверийн өрөө bypass горимд (батарейгүй) ажиллаж байна. Цахилгааны тасалдал гарвал core banking, карт процессинг,
интернэт банк зогсох эрсдэлтэй.</p>
<p>Үйлдвэрлэгчийн засварын инженерийн дүгнэлтээр инвертер модуль засварлах боломжгүй, сэлбэг 10-12 долоо хоногт ирнэ.
Иймд журмын 3.6-ийн 1-р нөхцөлийн дагуу 48 цагт нийлүүлэх боломжтой нийлүүлэгчээс яаралтай худалдан авахыг хүсье.</p>
<p>Эрсдэлийн үнэлгээ: 1 цагийн зогсолт ≈ 1,200 сая ₮-ийн гүйлгээ саатна.</p>
<p>Хавсралт: Засварын инженерийн дүгнэлт (2026.12.11)</p>
<p>Мэдээллийн технологийн газрын захирал &nbsp; Д. Ганзориг</p>""")],
        expected=dict(condition_no=1, confidence="medium", method_by_amount="Харьцуулалт",
                      notes=["Төсөвгүй → 4.3 ТУЗ, яаралтай бол 7.2 ГЗ-ын урьдчилсан зөвшөөрөл",
                             "Яаралтай албан бичгийг read_evidence 'emergency_memo' гэж таних ёстой"])),

    # 08 ---------------------------------------------------------------- condition 3, original supplier spare parts
    dict(
        folder="08_atm_spare_parts_original_supplier",
        summary="ATM-ийн сэлбэг, засвар. Нөхцөл 3 (анхны нийлүүлэгч). Нотолгоо нь 2023 оны анхны нийлүүлэлтийн гэрээний хуулбар.",
        task=dict(unit="Карт, төлбөр тооцооны газар", purpose="ATM 4 ширхэгийн сэлбэг засвар хийлгэх, эд анги солих",
                  budget=16_000_000, preparer="М. Ариунбол, ATM хариуцсан ажилтан", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Секьюр Банкинг ХХК", web="securebanking.mn", phone="(976)-75051234",
                   address="Чингисийн өргөн чөлөө-24, Хан-Уул дүүрэг, Улаанбаатар", number="SB-Q-2026-077",
                   date=date(2026, 12, 4), validity="30 Хоног", payment="Засвар дууссаны дараа акт үйлдэж 100%",
                   signer="Х. Мөнх-Эрдэнэ", signer_title="Үйлчилгээний менежер",
                   lines=[
                       dict(name="Cash dispenser pick module (сэлбэг) ATM-X6", warranty="6 сар", qty=4, price=1_920_000),
                       dict(name="Card reader motorized (сэлбэг) ATM-X6", warranty="6 сар", qty=4, price=860_000),
                       dict(name="Receipt printer thermal head (эд анги)", warranty="6 сар", qty=4, price=310_000),
                       dict(name="Засвар үйлчилгээ, тохиргоо (инженерийн цаг)", warranty="3 сар", qty=16, price=85_000),
                   ]),
        evidence=[dict(kind="memo", file="Anhny_geree_ATM_2023.pdf", title="НИЙЛҮҮЛЭЛТИЙН ГЭРЭЭ № МБ-ХА-2023/112 (хуулбар)",
                       body="""<p>Гэрээ байгуулсан огноо: 2023.04.18</p>
<p>Захиалагч: М Банк ХК. Нийлүүлэгч: Секьюр Банкинг ХХК (Secure Banking LLC).</p>
<p>1.1 Нийлүүлэгч нь ATM-X6 загварын 12 ширхэг ATM төхөөрөмжийг нийлүүлж, суурилуулна.</p>
<p>4.3 Нийлүүлэгч нь төхөөрөмжийн ашиглалтын хугацаанд (7 жил) үйлдвэрлэгчийн жинхэнэ сэлбэг, эд ангийг
нийлүүлэх, засвар үйлчилгээ үзүүлэх үүрэгтэй. Гуравдагч этгээдийн сэлбэг хэрэглэсэн тохиолдолд үйлдвэрлэгчийн
баталгаа хүчингүй болно.</p>
<p>4.4 Нийлүүлэгч нь Монгол Улс дахь ATM-X6 загварын цорын ганц эрх бүхий засвар үйлчилгээний төв мөн.</p>
<p>9.1 Гэрээ 2030.04.17 хүртэл хүчинтэй.</p>
<p>Захиалагчийг төлөөлж: Гүйцэтгэх захирал &nbsp; Нийлүүлэгчийг төлөөлж: Захирал Б. Энхтөр</p>""")],
        expected=dict(condition_no=3, confidence="medium", method_by_amount="Харьцуулалт",
                      notes=["Сэлбэг/засвар + анхны гэрээ → нөхцөл 3",
                             "read_evidence гэрээний хуулбарыг 'original_contract' гэж таних ёстой (Монгол текст)"])),

    # 09 ---------------------------------------------------------------- condition 4, contract extension, > 300M
    dict(
        folder="09_corebanking_extension_tender_size_xlsx",
        summary="Core banking системийн дэмжлэгийн гэрээг нэмэлт гэрээгээр 12 сар сунгах. Нөхцөл 4 (анхны гэрээлэгч). 418 сая ₮ → Тендерийн дүн, Гүйцэтгэх захирал батлах. 30% урьдчилгаа.",
        task=dict(unit="Мэдээллийн технологи", purpose="Core banking системийн дэмжлэгийн гэрээг нэмэлт гэрээгээр 12 сараар сунгах",
                  budget=450_000_000, preparer="П. Золбоо, Системийн архитектор", **REVIEWERS),
        quote=dict(fmt="xlsx", supplier="Финкор Технологи ХХК", web="fincore.mn", phone="(976)-77117711",
                   date=date(2026, 12, 1), validity="45 хоног", payment="30% урьдчилгаа, үлдэгдлийг улирал бүр тэнцүү",
                   delivery_terms="2027.01.01 - 2027.12.31", warranty_terms="SLA 99.9%",
                   signer="Ө. Нандин", lines=[
                       dict(name="FinCore CBS annual support & maintenance", spec=["L2/L3 support 24x7", "Patches, regulatory updates"],
                            unit="жил", qty=1, price=286_000_000, warranty="12 сар", delivery="2027.01.01"),
                       dict(name="FinCore CBS license extension (core + 6 modules)", spec=["Unlimited accounts"],
                            unit="жил", qty=1, price=98_500_000, warranty="12 сар", delivery="2027.01.01"),
                       dict(name="Change request pool (man-days)", spec=["Шаардлагаар ашиглах"],
                            unit="хүн/өдөр", qty=60, price=560_000, warranty="3 сар", delivery="2027 он"),
                   ]),
        evidence=[dict(kind="memo", file="Undsen_geree_FinCore_2024.pdf", title="ҮЙЛЧИЛГЭЭНИЙ ГЭРЭЭ № МБ-МТ-2024/009 (ишлэл)",
                       body="""<p>Гэрээ байгуулсан огноо: 2024.01.05. Хугацаа: 2024.01.01 - 2026.12.31.</p>
<p>Талууд: М Банк ХК (Захиалагч), Финкор Технологи ХХК (Гүйцэтгэгч).</p>
<p>2.1 Гүйцэтгэгч нь FinCore CBS системийн нэвтрүүлэлт, лиценз, засвар үйлчилгээг хариуцна. Эх код, лицензийн
эрх нь Гүйцэтгэгчид хадгалагдана.</p>
<p>11.2 Талууд харилцан тохиролцож гэрээг нэмэлт гэрээгээр нэг удаад 12 сар хүртэл хугацаагаар сунгаж болно.</p>
<p>11.3 Сунгалтын үнэ нь өмнөх жилийн үнээс 8%-иас ихгүй өснө.</p>
<p>Хавсралт: 2026 оны дэмжлэгийн төлбөр 352,000,000 ₮ (НӨАТ орсон).</p>""")],
        expected=dict(condition_no=4, confidence="medium", method_by_amount="Тендер",
                      notes=["418.1 сая > 300 сая (Тендерийн дүн) → Гүйцэтгэх захирал батлах; ТУЗ зөвхөн 1 тэрбумаас дээш (4.5)",
                             "Өсөлт: 418.1 / 352 = +18.8% > 11.3-т заасан 8% → flag хийх ёстой",
                             "Урьдчилгаа → 9.3.6; программ хангамж → 9.3.5"])),

    # 10 ---------------------------------------------------------------- condition 5, project owner
    dict(
        folder="10_esg_software_project_owner",
        summary="Ногоон зээлийн төслийн ESG мониторингийн программ. Нөхцөл 5: төслийн санхүүжүүлэгч нийлүүлэгчийг албан бичгээр заасан.",
        task=dict(unit="Төслийн удирдлагын нэгж", purpose="Ногоон зээлийн төслийн ESG monitoring software 1 лиценз авах",
                  budget=30_000_000, preparer="Ш. Уянга, Төслийн зохицуулагч", **REVIEWERS),
        quote=dict(fmt="pdf", supplier="Гринтек Мониторинг ХХК", web="greentech.mn", phone="(976)-99001188",
                   address="Бага тойруу-44, Сүхбаатар дүүрэг, Улаанбаатар", number="GT-2026/58",
                   date=date(2026, 12, 7), validity="60 Хоног", payment="Лиценз идэвхжсэний дараа 100%",
                   signer="Ё. Эрдэнэбилэг", signer_title="Гүйцэтгэх захирал", discount_pct=7,
                   lines=[
                       dict(name="GreenLens ESG monitoring software license", warranty="12 сар", qty=1, price=19_800_000,
                            spec=["Portfolio carbon accounting", "IFC PS 1-8 checklist", "Unlimited users"]),
                       dict(name="Нэвтрүүлэлт, сургалт (5 өдөр)", warranty="3 сар", qty=1, price=4_200_000),
                       dict(name="Өгөгдөл шилжүүлэлт", warranty="3 сар", qty=1, price=3_500_000),
                   ]),
        evidence=[dict(kind="memo", file="Project_owner_letter_GFF.pdf", title="Letter of Requirement",
                       body="""<p>Date: 3 November 2026 &nbsp;&nbsp; Ref: GFF/MN/2026-114</p>
<p>To: M Bank JSC, Project Management Unit</p>
<p>Re: Green SME Lending Facility — ESG monitoring tool</p>
<p>Under Section 6.4 of the Facility Agreement between Green Finance Fund (the Project Owner) and M Bank JSC,
the Borrower shall monitor environmental and social performance of sub-loans using the tool accredited by the
Project Owner. The Project Owner hereby requires that M Bank JSC procure the GreenLens ESG monitoring software from
GreenTech Monitoring LLC, the sole accredited provider in Mongolia, so that portfolio reports are compatible with the
Fund's reporting system.</p>
<p>This requirement is valid for the duration of the Facility (until 31 December 2029).</p>
<p>Sincerely,<br>Laura Bennett<br>Head of Portfolio, Green Finance Fund</p>""")],
        expected=dict(condition_no=5, confidence="high", method_by_amount="Харьцуулалт",
                      notes=["Төслийн захиалагчийн албан бичиг → нөхцөл 5",
                             "read_evidence 'project_owner_letter' гэж таних ёстой; beneficiary GreenTech Monitoring LLC",
                             "Программ хангамж → 9.3.5",
                             "PDF-ийн 1-р мөр олон мөрт техникийн тодорхойлолттой (parser-ийн бат бөх байдлын тест)"])),
]


def build_case(c: dict) -> list[str]:
    d = os.path.join(OUT, c["folder"])
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(d)
    made = []
    p = os.path.join(d, "Tусгай ХА даалгавар.xlsx")
    task_xlsx(c, p); made.append(p)
    q = c["quote"]
    base = f"Uniin sanal {q['supplier'].replace(' ХХК', '')}"
    if q["fmt"] == "pdf":
        p = os.path.join(d, base + ".pdf"); quote_pdf(c, p)
    else:
        p = os.path.join(d, base + ".xlsx"); quote_xlsx(c, p)
    made.append(p)
    for e in c["evidence"]:
        p = os.path.join(d, e["file"])
        if e["kind"] == "distributor":
            distributor_letter(e, p)
        else:
            plain_doc(e["title"], e["body"], p)
        made.append(p)
    exp = dict(case=c["folder"], summary=c["summary"], today=TODAY.isoformat(), **c["expected"])
    with open(os.path.join(d, "expected.json"), "w", encoding="utf-8") as f:
        json.dump(exp, f, ensure_ascii=False, indent=2)
    return made


if __name__ == "__main__":
    only = sys.argv[1:]
    for c in CASES:
        if only and not any(c["folder"].startswith(o) for o in only):
            continue
        files = build_case(c)
        print(c["folder"], "->", len(files), "files")
