"""Archive approved special-conditions decisions, and search them (Part C, deck proposal 5).

archive_root/
  index.csv                         one row per decision (UTF-8 with BOM for Excel)
  ХА-2026-001_Ай_Ти_Зон_ХХК/
    <filled sheet>.xlsx, quote, evidence, agent_run.json, index.json

index.json keeps the item lines (for "you bought this before at X₮"), the e-approval
trail (who, what, when) and a SHA-256 of every file. Archived files are made read-only:
an approved sheet is not edited, and verify() shows whether anything changed since.
The same documents are archived once: a rerun of an archived case gets its old number.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import stat
from datetime import date

from .models import Decision, to_dict

CSV_COLUMNS = ["number", "date", "supplier", "amount_incl_vat", "method", "condition",
               "unit", "status", "approved_by", "evidence_valid_until", "folder"]


def slug(text: str) -> str:
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip()
    return re.sub(r"[\s-]+", "_", text)[:40] or "supplier"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def case_key(files: list[str]) -> str:
    """Fingerprint of the source documents (quote + evidence + form), order-free."""
    digests = sorted(sha256(p) for p in files if p and os.path.isfile(p))
    return hashlib.sha256("".join(digests).encode()).hexdigest()[:16]


def next_number(index_csv: str, year: int) -> str:
    seq = 0
    if os.path.exists(index_csv):
        with open(index_csv, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                m = re.fullmatch(rf"ХА-{year}-(\d+)", row.get("number", ""))
                if m:
                    seq = max(seq, int(m.group(1)))
    return f"ХА-{year}-{seq + 1:03d}"


def load_all(archive_root: str) -> list[dict]:
    """Every archived decision's index.json, newest first."""
    out = []
    if not os.path.isdir(archive_root):
        return out
    for name in os.listdir(archive_root):
        p = os.path.join(archive_root, name, "index.json")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    item = json.load(fh)
            except (OSError, ValueError):
                continue
            item["folder"] = os.path.join(archive_root, name)
            out.append(item)
    out.sort(key=lambda x: (x.get("date") or "", x.get("number") or ""), reverse=True)
    return out


def find_existing(archive_root: str, key: str) -> dict | None:
    return next((x for x in load_all(archive_root) if x.get("case_key") == key), None)


def _read_only(path: str) -> None:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    except OSError:
        pass


def archive(decision: Decision, files: list[str], run: dict, archive_root: str,
            source_files: list[str] | None = None) -> str:
    """Copy all case files into a numbered folder, write index.json, append index.csv.

    source_files = the documents that define the case (quote, evidence, form); when an
    archived decision has the very same documents, its folder is returned and nothing new
    is numbered."""
    os.makedirs(archive_root, exist_ok=True)
    key = case_key(source_files if source_files is not None else files)
    existing = find_existing(archive_root, key)
    if existing:
        return existing["folder"]

    index_csv = os.path.join(archive_root, "index.csv")
    number = next_number(index_csv, decision.decision_date.year)
    folder = os.path.join(archive_root, f"{number}_{slug(decision.quote.supplier)}")
    os.makedirs(folder, exist_ok=True)

    copied = []
    for path in files:
        if path and os.path.isfile(path):
            shutil.copy2(path, folder)
            copied.append(os.path.basename(path))

    with open(os.path.join(folder, "agent_run.json"), "w", encoding="utf-8") as fh:
        json.dump(run, fh, ensure_ascii=False, indent=2)

    cond = decision.condition
    valid_until = [e.valid_until for e in decision.evidence if e.valid_until]
    approved_by = [s for s in decision.approvals if s.get("decision") == "Батласан"]
    index = {
        "number": number,
        "case_key": key,
        "date": decision.decision_date.isoformat(),
        "supplier": decision.quote.supplier,
        "supplier_aliases": decision.quote.supplier_aliases,
        "amount_incl_vat": decision.amount_incl_vat,
        "method": "Тусгай нөхцөл",
        "condition": {"no": cond.condition_no, "name": cond.condition_name, "confidence": cond.confidence},
        "unit": decision.request.unit,
        "purpose": decision.request.purpose,
        "lines": [{"name": l.name, "qty": l.qty, "unit": l.unit, "unit_price": l.unit_price, "total": l.total}
                  for l in decision.quote.lines],
        "discount_pct": decision.quote.discount_pct,
        "approvers": [to_dict(a) for a in decision.approvers],
        "approvals": list(decision.approvals),
        "judgement": decision.judgement,
        "status": "Батлагдсан",
        "evidence": [{"kind": e.kind, "issuer": e.issuer, "beneficiary": e.beneficiary,
                      "valid_until": e.valid_until.isoformat() if e.valid_until else None,
                      "file": os.path.basename(e.source_file)} for e in decision.evidence],
        "evidence_valid_until": min(valid_until).isoformat() if valid_until else None,
        "files": copied + ["agent_run.json"],
        "sha256": {n: sha256(os.path.join(folder, n)) for n in copied + ["agent_run.json"]},
    }
    with open(os.path.join(folder, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=2)
    for n in copied + ["agent_run.json", "index.json"]:
        _read_only(os.path.join(folder, n))

    new_file = not os.path.exists(index_csv)
    with open(index_csv, "a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        if new_file:
            writer.writeheader()
        writer.writerow({
            "number": number, "date": index["date"], "supplier": index["supplier"],
            "amount_incl_vat": f"{decision.amount_incl_vat:.2f}", "method": index["method"],
            "condition": f"{cond.condition_no}. {cond.condition_name}", "unit": index["unit"],
            "status": index["status"],
            "approved_by": "; ".join(f"{s['role']} {s.get('at', '')}" for s in approved_by),
            "evidence_valid_until": index["evidence_valid_until"] or "",
            "folder": os.path.basename(folder),
        })
    return folder


def verify(item: dict) -> list[str]:
    """Names of archived files whose content changed since archiving (empty = intact)."""
    changed = []
    for name, digest in (item.get("sha256") or {}).items():
        p = os.path.join(item["folder"], name)
        if not os.path.isfile(p) or sha256(p) != digest:
            changed.append(name)
    return changed


# ---------------------------------------------------------------- search

def _norm(text: str) -> str:
    text = str(text or "").lower()
    text = re.sub(r"\b(ххк|хк|llc|ltd|inc|pte)\b\.?", " ", text)
    return " ".join(re.findall(r"\w+", text))


def search(archive_root: str, q: str = "", date_from: str = "", date_to: str = "",
           amount_min: float | None = None, amount_max: float | None = None) -> list[dict]:
    """Archived decisions matching every given filter. q matches number, supplier (and its
    aliases), unit, purpose, condition and item names, case and legal form ignored."""
    words = _norm(q).split()
    out = []
    for item in load_all(archive_root):
        hay = _norm(" ".join([item.get("number", ""), item.get("supplier", ""),
                              " ".join(item.get("supplier_aliases") or []), item.get("unit", ""),
                              item.get("purpose", ""), (item.get("condition") or {}).get("name", ""),
                              " ".join(l["name"] for l in item.get("lines") or [])]))
        if any(w not in hay for w in words):
            continue
        d = item.get("date") or ""
        if (date_from and d < date_from) or (date_to and d > date_to):
            continue
        amt = float(item.get("amount_incl_vat") or 0)
        if (amount_min is not None and amt < amount_min) or (amount_max is not None and amt > amount_max):
            continue
        out.append(item)
    return out


def _item_key(name: str) -> str:
    """Product identity for price history: model words, not descriptions."""
    words = [w for w in _norm(name).split() if len(w) > 1]
    return " ".join(words[:5])


def price_history(archive_root: str, lines, factor_now: float = 1.0, before: date | None = None,
                  exclude_key: str = "") -> list[dict]:
    """Earlier approved prices for the same items: [{line, name, now, then, change_pct,
    number, date, supplier}], prices VAT-incl. after each quote's discount. An item matches
    on its first model words, so 'Canon imageFORCE C3130' finds itself from any supplier;
    the supplier field shows whom it came from."""
    past = [x for x in load_all(archive_root) if not exclude_key or x.get("case_key") != exclude_key]
    hits = []
    for line in lines:
        key = _item_key(line.name)
        if not key:
            continue
        best = None
        for item in past:
            if before and item.get("date") and item["date"] > before.isoformat():
                continue
            for old in item.get("lines") or []:
                if _item_key(old["name"]) == key and old.get("unit_price"):
                    if best is None or item["date"] > best[0]["date"]:
                        best = (item, old)
        if best:
            item, old = best
            then = float(old["unit_price"]) * (1 - float(item.get("discount_pct") or 0) / 100)
            now = round(float(line.unit_price) * factor_now, 2)
            hits.append({"line": line.no, "name": line.name, "now": now, "then": round(then, 2),
                         "change_pct": round((now / then - 1) * 100, 1) if then else None,
                         "number": item["number"], "date": item["date"], "supplier": item["supplier"]})
    return hits
