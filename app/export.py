"""Шийдвэрийн хуудсыг Excel болгож гаргана. Тусгай нөхцөл: банкны албан ёсны загвар (app/special.py)."""
from io import BytesIO
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from . import kinds, rules, special, workflow

thin = Side(style="thin", color="888888")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
HEAD = PatternFill("solid", fgColor="F2F2F2")
ROLE = {"submit": "Бэлтгэсэн", "manager": "Шууд удирдлага", "proc1": "Худалдан авалт",
        "finance": "Санхүү (төсөв хянасан)", "proc2": "Худалдан авалт (дахин хянасан)", "approver": "Баталсан"}

TITLE = {"direct": ("ШУУД ХУДАЛДАН АВАЛТЫН ШИЙДВЭР", "DIRECT PROCUREMENT DECISION"),
         "comparison": ("ХАРЬЦУУЛАЛТЫН АРГААР ХУДАЛДАН АВАХ ШИЙДВЭР", "COMPARISON PROCUREMENT DECISION"),
         "tender": ("НЭЭЛТТЭЙ ХАРЬЦУУЛАЛТААР ХУДАЛДАН АВАХ ШИЙДВЭР", "OPEN COMPARISON PROCUREMENT DECISION")}

def signatures(con, rid):
    """Сүүлийн илгээлтээс хойших илгээсэн, баталсан үйлдлүүд (өмнөх батлалт хүчингүй)."""
    acts = con.execute("""SELECT a.*, u.full_name FROM actions a JOIN users u ON u.id=a.user_id
                          WHERE a.request_id=%s ORDER BY a.id""", (rid,)).fetchall()
    start = max((i for i, a in enumerate(acts) if a["action"] == "submit"), default=len(acts))
    return [a for a in acts[start:] if a["action"] in ("submit", "approve")]

# Загварын гарын үсгийн мөр: (мөр, албан тушаал)
SIGN = {"submit": ("Бэлтгэсэн", "Захиалагч нэгжийн ажилтан"), "manager": ("Зөвшөөрсөн", "Шууд удирдлага"),
        "proc1": ("ХА хянасан", "Худалдан авалтын мэргэжилтэн"), "proc2": ("ХА хянасан", "Худалдан авалтын мэргэжилтэн (дахин)"),
        "finance": ("Төсөв хянасан", "Санхүү")}

def special_sheet(con, r, items):
    signers, stamps, n = [], [], 0
    for a in signatures(con, r["id"]):
        key = "submit" if a["action"] == "submit" else a["stage"]
        if key == "approver":
            n += 1
        row, role = SIGN.get(key) or ("Баталсан", f"Батлагч {n}")
        signers.append((row, role, a["full_name"]))
        stamps.append({"role": role, "decision": "Илгээсэн" if key == "submit" else "Цахимаар баталсан",
                       "at": a["at"].astimezone().strftime("%Y-%m-%d %H:%M"), "comment": a["note"]})
    alerts = rules.check(con, r, items) if r["stage"] not in ("done", "cancelled") else []
    pick = lambda level: [a["title"] for a in alerts if a["level"] == level and not a.get("private")]
    draft = [] if r["stage"] == "done" else [f"Төлөв: {workflow.LABELS[r['stage']]}", *pick("red")]
    if not r["justification"]:
        r = r | {"justification": rules.justification(con, r, items)}
    return special.sheet(con, r, items, signers, stamps, draft, pick("amber"))

def sheet(con, rid):
    r, items = workflow.load(con, rid)
    kind = rules.effective_kind(con, r, items)
    if kind == "special":
        return r["no"], special_sheet(con, r, items)
    dept = con.execute("SELECT name FROM departments WHERE id=%s", (r["department_id"],)).fetchone()["name"]
    wb = Workbook(); ws = wb.active; ws.title = "Шийдвэр"
    for col, w in zip("ABCDEF", (6, 40, 30, 12, 18, 18)):
        ws.column_dimensions[col].width = w

    def row(values, head=False, box=True):
        n = ws.max_row + 1
        for c, v in enumerate(values, 1):
            cell = ws.cell(n, c)
            if isinstance(v, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", v)
                cell.data_type = "s"                 # "=..." текстийг формула болгохгүй
            else:
                cell.value = v
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            if box:
                cell.border = BOX
            if head:
                cell.font, cell.fill = Font(bold=True), HEAD
        return n

    ws["B1"] = TITLE[kind][0]; ws["B1"].font = Font(bold=True, size=14)
    ws["B2"] = TITLE[kind][1]
    if r["stage"] != "done":
        ws["E1"] = "НООРОГ: " + workflow.LABELS[r["stage"]]; ws["E1"].font = Font(bold=True, color="C00000")
    for k, v in (("Дугаар", r["no"]), ("Захиалагч нэгж", dept), ("Захиалгын зориулалт", r["purpose"]),
                 ("Нийлүүлэгч", r["supplier"]), ("Регистр", r["supplier_reg"]), ("Үнийн саналын дугаар", r["quote_no"])):
        row(["", k, v], box=False)
    row([""], box=False)
    row(["№", "Бараа, үйлчилгээ", "Техникийн тодорхойлолт", "Тоо", "Нэгж үнэ", "Нийт үнэ"], head=True)
    first = ws.max_row + 1
    for i in items:
        n = row([i["line"], i["name"], i["spec"], float(i["qty"]), float(i["price"]), None])
        ws.cell(n, 6, f"=D{n}*E{n}")
    last = ws.max_row
    n = row(["", "ХУДАЛДАН АВАЛТЫН ДҮН (НӨАТ орсон)", "", "", "", None], head=True)
    ws.cell(n, 6, f"=SUM(F{first}:F{last})")
    for n in range(first, ws.max_row + 1):
        for c in (5, 6):
            ws.cell(n, c).number_format = "#,##0.00"
    if kind in ("comparison", "tender"):
        row([""], box=False)
        row(["№", "Нийлүүлэгчийн санал", "Шаардлага, тайлбар", "Хугацаа (хоног)", "Үнэ", "Нийт оноо"], head=True)
        for k, o in enumerate(kinds.score_offers(kind, r["offers"]), 1):
            mark = " (ШАЛГАРСАН)" if o["supplier"].lower() == r["supplier"].lower() else ""
            n = row([k, o["supplier"] + mark, ("Хангасан. " if o.get("ok", True) else "Хангаагүй. ") + o.get("note", ""),
                     o.get("days"), float(o["price"]), o["total_score"]])
            ws.cell(n, 5).number_format = "#,##0.00"
    row([""], box=False)
    row(["", "Тайлбар, үндэслэл", r["justification"] or rules.justification(con, r, items)])
    for k, v in (("Төлбөрийн нөхцөл", r["pay_terms"]), ("Нийлүүлэх огноо", r["delivery"]),
                 ("Баталгаат хугацаа", r["warranty"]), ("Төсвийн зүйл", r["budget_line"] or ""),
                 ("Төсөвт дүн", float(r["budget_amount"]) if r["budget_amount"] is not None else "")):
        row(["", k, v])
    row([""], box=False)
    row(["", "Баталгаажуулалт", "Нэр", "Үйлдэл", "Огноо", "Тайлбар"], head=True)
    # Зөвхөн сүүлийн илгээлтээс хойших батлалт хүчинтэй
    for a in signatures(con, rid):
        key = "submit" if a["action"] == "submit" else a["stage"]
        row(["", ROLE.get(key, key), a["full_name"], "Цахимаар баталсан" if a["action"] == "approve" else "Илгээсэн",
             a["at"].astimezone().strftime("%Y-%m-%d %H:%M"), a["note"]])
    ws.page_setup.orientation = "landscape"; ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0
    out = BytesIO(); wb.save(out)
    return r["no"], out.getvalue()
