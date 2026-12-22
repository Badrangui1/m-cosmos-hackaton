"""Template Excel-д дүн бөглөж тайлан гаргах"""
import re
from io import BytesIO
from pathlib import Path
from datetime import date

import openpyxl

TEMPLATE = Path(__file__).parent / "template.xlsx"

# Supplier A/B/C → (score_col, comment_col)
_SUPPLIER_COLS = [("G", "H"), ("I", "J"), ("K", "L")]

# Technical criteria rows and their max points from template
_TECH_ROWS = [(30, 20), (31, 20), (32, None), (33, None)]

# Timeline criteria rows and their max points
_TIME_ROWS = [(39, 5), (40, 5)]


def _categorize(reqs: list[dict]) -> tuple[list, list, list]:
    """Шаардлагуудыг Техник / Хугацаа / Бусад гэж ангилна."""
    tech, delivery, warranty = [], [], []
    for r in reqs:
        t = r.get("text", "").lower()
        if "баталгаат" in t:
            warranty.append(r)
        elif any(w in t for w in ["хугацаа", "14 хоног", "гүйцэтгэх хугацаа", "нийлүүлэх хугацаа"]):
            delivery.append(r)
        else:
            tech.append(r)
    return tech, delivery, warranty


def generate(job: dict) -> bytes:
    """
    job['companies'] бүрийн шинжилгээний үр дүнг template.xlsx-д бөглөж,
    бэлэн Excel-ийг bytes болгон буцаана.
    """
    wb = openpyxl.load_workbook(TEMPLATE)
    ws = wb["Харьцуулалт"]

    companies = job.get("companies", [])

    # ── 1. Огноо ─────────────────────────────────────────────────────────────
    ws["D9"] = date.today().strftime("%d-%m-%Y")

    # ── 2. Нийлүүлэгчийн нэр ─────────────────────────────────────────────────
    name_cells = ["E12", "H12", "J12"]
    for i, c in enumerate(companies[:3]):
        ws[name_cells[i]] = c["name"]

    # ── 3. Шалгуур тус бүрийн оноо, тайлбар ──────────────────────────────────
    for ci, company in enumerate(companies[:3]):
        result = company.get("result") or {}
        reqs   = result.get("requirements", [])
        sc, cc = _SUPPLIER_COLS[ci]

        tech_reqs, delivery_reqs, warranty_reqs = _categorize(reqs)

        # Техникийн шалгуур (мөр 30–33)
        for ri, (row, max_pts) in enumerate(_TECH_ROWS):
            if ri >= len(tech_reqs):
                break
            req = tech_reqs[ri]
            tmpl_max = ws[f"F{row}"].value
            if isinstance(tmpl_max, (int, float)) and tmpl_max > 0:
                pts = round(req["score"] / 100 * tmpl_max, 1)
            elif max_pts:
                pts = round(req["score"] / 100 * max_pts, 1)
            else:
                pts = None
            if pts is not None:
                ws[f"{sc}{row}"] = pts
            note = req.get("evidence") or req.get("issues") or ""
            ws[f"{cc}{row}"] = note[:250]

        # Хугацааны шалгуур (мөр 39–40)
        time_reqs = delivery_reqs[:1] + warranty_reqs[:1]
        for ri, (row, max_pts) in enumerate(_TIME_ROWS):
            if ri >= len(time_reqs):
                break
            req = time_reqs[ri]
            tmpl_max = ws[f"F{row}"].value
            if isinstance(tmpl_max, (int, float)) and tmpl_max > 0:
                pts = round(req["score"] / 100 * tmpl_max, 1)
            else:
                pts = round(req["score"] / 100 * max_pts, 1)
            ws[f"{sc}{row}"] = pts
            note = req.get("evidence") or req.get("issues") or ""
            ws[f"{cc}{row}"] = note[:250]

        # Үнийн санал (мөр 22)
        price = result.get("price_total")
        if price:
            price_cells = {0: "G22", 1: "I22", 2: "K22"}
            ws[price_cells[ci]] = price

    # ── 4. Дүгнэлт ───────────────────────────────────────────────────────────
    scored = [
        (c["result"]["overall_score"], c["name"])
        for c in companies
        if c.get("result") and not c["result"].get("_error")
    ]
    if scored:
        winner_score, winner_name = max(scored, key=lambda x: x[0])
        ws["D17"] = (
            f"Нэгтгэсэн үнэлгээгээр хамгийн дээд оноо авсан "
            f"Нийлүүлэгч {winner_name} ({winner_score} оноо) тус харьцуулалтаар шалгарлаа."
        )
        # Шалгарсан дүн
        price = None
        for c in companies:
            if c["name"] == winner_name and c.get("result"):
                price = c["result"].get("price_total")
        if price:
            ws["E47"] = price

    # ── 5. Төсөв болон огноо ─────────────────────────────────────────────────
    budget = job.get("budget", "")
    if budget:
        try:
            ws["E46"] = int(budget)
        except ValueError:
            ws["E46"] = budget

    date_start = job.get("date_start", "")
    date_end   = job.get("date_end", "")
    if date_start or date_end:
        ws["D39"] = f"{date_start} – {date_end}" if (date_start and date_end) else (date_start or date_end)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()
