"""Find where something is written in the case files, and what the journal says.

Used by issues.py so that each warning can show the exact sentence (PDF page) or
row (Excel) it is about, and the clause text, without the user reading every page.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

JOURNAL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                       "procedures", "02_hudaldan_avaltiin_uil_ajillagaanii_juram.md")
MAX_SNIPPET = 320


# ---------------------------------------------------------------- PDF

@lru_cache(maxsize=32)
def pdf_pages(path: str) -> tuple[str, ...]:
    try:
        from pypdf import PdfReader
        return tuple(" ".join((p.extract_text() or "").split()) for p in PdfReader(path).pages)
    except Exception:  # noqa: BLE001 — unreadable: nothing to point at
        return ()


def _sentences(text: str) -> list[str]:
    # split after . ; ! ? or before a numbered clause "2. "
    parts = re.split(r"(?<=[.;!?])\s+(?=[\"“(]?[A-ZА-ЯЁӨҮ0-9])|\s+(?=\d{1,2}\.\s+[A-ZА-ЯЁӨҮ])", text)
    return [p.strip() for p in parts if p.strip()]


def _window(sentence: str, start: int, end: int) -> str:
    if len(sentence) <= MAX_SNIPPET:
        return sentence
    a = max(0, start - (MAX_SNIPPET - (end - start)) // 2)
    b = min(len(sentence), a + MAX_SNIPPET)
    return ("…" if a else "") + sentence[a:b].strip() + ("…" if b < len(sentence) else "")


def find_in_pdf(path: str, patterns: list[str], exact: bool = False) -> dict | None:
    """First sentence matching any pattern (regex, case-insensitive), patterns tried in order.
    exact=True: the snippet is the match itself (e.g. one table row), not its sentence."""
    pages = pdf_pages(path)
    for pat in [p for p in patterns if p]:
        rx = re.compile(pat, re.I)
        for no, text in enumerate(pages, 1):
            if exact:
                m = rx.search(text)
                if m and len(m.group(0)) <= 2 * MAX_SNIPPET:
                    return {"file": _display(path), "path": path, "page": no, "where": f"{no}-р хуудас",
                            "text": m.group(0).strip(), "mark": m.group(0).strip()}
                continue
            for s in _sentences(text):
                m = rx.search(s)
                if m:
                    return {"file": _display(path), "path": path, "page": no,
                            "where": f"{no}-р хуудас", "text": _window(s, m.start(), m.end()),
                            "mark": m.group(0)}
    return None


def find_row(path: str, line_no: int, name: str) -> dict | None:
    """One quote line: the Excel row, or in a PDF the text from its number to its line total."""
    if not path or not os.path.isfile(path):
        return None
    if path.lower().endswith(".xlsx"):
        return find_in_xlsx(path, [lit(name), lit(name[:24])])
    money = r"[\d,]+(?:\.\d+)?\s*₮"
    loc = find_in_pdf(path, [rf"(?<![\d,.]){line_no}\s+{lit(name)}.*?{money}.*?{money}",
                             rf"(?<![\d,.]){line_no}\s+{lit(name[:24])}.*?{money}.*?{money}"], exact=True)
    if loc:
        loc["where"] += f", {line_no}-р мөр"
        loc["mark"] = name
    return loc or find_in_pdf(path, [lit(name), lit(name[:24])])


# ---------------------------------------------------------------- Excel

@lru_cache(maxsize=32)
def xlsx_rows(path: str) -> tuple:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        out = []
        try:
            for ws in wb.worksheets:
                for r, row in enumerate(ws.iter_rows(values_only=True), 1):
                    cells = [" ".join(str(v).split()) for v in row if v not in (None, "")]
                    if cells:
                        out.append((ws.title, r, cells))
        finally:
            wb.close()   # read-only mode keeps the file open (locked on Windows) until closed
        return tuple(out)
    except Exception:  # noqa: BLE001
        return ()


def find_in_xlsx(path: str, patterns: list[str]) -> dict | None:
    rows = xlsx_rows(path)
    for pat in [p for p in patterns if p]:
        rx = re.compile(pat, re.I)
        for sheet, r, cells in rows:
            text = " · ".join(cells)
            m = rx.search(text)
            if m:
                return {"file": _display(path), "path": path, "page": None,
                        "where": f"{r}-р мөр", "sheet": sheet, "text": _window(text, m.start(), m.end()),
                        "mark": m.group(0)}
    return None


def find(path: str, patterns: list[str]) -> dict | None:
    if not path or not os.path.isfile(path):
        return None
    if path.lower().endswith(".pdf"):
        return find_in_pdf(path, patterns)
    if path.lower().endswith(".xlsx"):
        return find_in_xlsx(path, patterns)
    return None


def file_ref(path: str, where: str = "") -> dict | None:
    """A pointer to a whole file when no sentence matched."""
    if not path:
        return None
    return {"file": _display(path), "path": path, "page": 1 if path.lower().endswith(".pdf") else None,
            "where": where, "text": "", "mark": ""}


def _display(path: str) -> str:
    return re.sub(r"^(task_|sanal_|evidence_)", "", os.path.basename(path))


def lit(text: str) -> str:
    """A literal value as a forgiving regex (spaces and punctuation may vary)."""
    words = re.findall(r"\w+", text or "")
    return r"\W*".join(re.escape(w) for w in words) if words else ""


# ---------------------------------------------------------------- journal

@lru_cache(maxsize=1)
def _journal() -> dict:
    try:
        with open(JOURNAL, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return {}
    clauses, current = {}, None
    for raw in lines:
        line = raw.strip()
        sub = re.match(r"^-\s*(\d+\.\d+\.\d+)\s+(.*)", line)   # "- 9.4.3 ..." bullet: its own clause too
        if sub:
            clauses[sub.group(1)] = [sub.group(2)]
        m = re.match(r"^(\d+\.\d+(?:\.\d+)?)\s+(.*)", line)
        if m:
            current = m.group(1)
            clauses[current] = [m.group(2)]
        elif line.startswith("#"):
            current = None
        elif current and line and not re.match(r"^\|[-| ]+\|$", line):
            clauses[current].append(line)
    return clauses


def _clean(text: str) -> str:
    text = re.sub(r"\*\(→[^)]*\)\*", "", text)
    return re.sub(r"\*+", "", text).strip()


def clause_text(clause: str, row: str = "") -> str:
    """Clause text from the journal. row: pick only the table row containing this word."""
    parts = _journal().get(clause.strip())
    if not parts:
        return ""
    head = _clean(parts[0])
    rest = [p for p in parts[1:]]
    table = [p for p in rest if p.startswith("|")]
    other = [_clean(p) for p in rest if not p.startswith("|")]
    if table and row:
        header = [c.strip() for c in table[0].strip("|").split("|")]
        for t in table[1:]:
            cells = [c.strip() for c in t.strip("|").split("|")]
            if cells and row.lower() in cells[0].lower():
                pairs = [f"{h}: {_clean(c)}" for h, c in zip(header[1:], cells[1:]) if c]
                return f"{head} {cells[0]} — " + "; ".join(pairs)
    text = " ".join([head] + other)
    return text if len(text) <= 420 else text[:419].rsplit(" ", 1)[0] + "…"
