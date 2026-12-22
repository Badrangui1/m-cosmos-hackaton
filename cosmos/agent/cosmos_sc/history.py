"""Decision pool: every case the agent handled, whatever the outcome.

The archive (`archive.py`) keeps only approved cases, read-only, with their files. The pool
keeps one record per case (same documents = same case) for every outcome — approved,
returned, switched to another method, blocked — with what was decided, by whom and why.

A new case is compared with the pool (`similar`) and the precedents become one finding
(`precedent_finding`): a yellow card when a similar purchase was returned, switched or
approved under another condition, a note when it went through the same way, and a
suggested assessment for the specialist. Precedents never approve or block on their own:
they tell the people what was decided before.

Files: `out/history/<key>.json`, one per case. Each run of the same case adds an attempt.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime

STATUS_MN = {"approved": "Батлагдсан", "returned": "Буцаасан", "switched": "Шилжүүлсэн",
             "blocked": "Хүлээгдэж буй", "stopped": "Зогссон"}

STOP = {"ш", "ширхэг", "ба", "болон", "and", "the", "for", "with", "авах", "худалдан", "авалт",
        "хийх", "зориулалт", "зориулалтаар", "нэг", "хоёр", "1", "2", "ххк", "llc", "ltd", "pte",
        "co", "inc", "мөр", "цогц", "өнгөт", "хар"}
SUFFIX = re.compile(r"(ийн|ын|ийг|ыг|ууд|үүд|аас|ээс|оос|өөс|ад|эд|од|өд)$")


def status_of(outcome: str) -> str:
    o = outcome or ""
    if o.startswith("Батлагдсан"):
        return "approved"
    if o.startswith("Шилжүүлсэн"):
        return "switched"
    if o.startswith("Хүлээгдэж"):
        return "blocked"
    if o.startswith("Буцаасан"):
        return "returned"
    return "stopped"


def tokens(*texts) -> set[str]:
    """Normalised words for matching items: lower case, no punctuation, simple suffixes cut."""
    out = set()
    for t in texts:
        for w in re.findall(r"[0-9a-zа-яөүё]+", (t or "").lower()):
            w = SUFFIX.sub("", w) if len(w) > 5 else w
            if len(w) >= 2 and w not in STOP:
                out.add(w)
    return out


def _norm_company(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"\b(ххк|хк|llc|ltd|pte|co|inc|corp)\b\.?", "", n)
    return re.sub(r"[^0-9a-zа-яөүё]+", "", n)


def _iso(d):
    return d.isoformat() if isinstance(d, (date, datetime)) else (d or None)


def _dir(out_dir: str) -> str:
    return os.path.join(out_dir, "history")


# ---------------------------------------------------------------- save

def record_from(result: dict, ctx: dict, decision=None) -> dict:
    """The pool record for one finished run (agent._finish)."""
    request, quote, cond = ctx.get("request"), ctx.get("quote"), ctx.get("cond")
    evidence = ctx.get("evidence") or []
    s = result.get("summary", {})
    used = None
    if cond is not None and getattr(cond, "evidence_index", None) is not None and cond.evidence_index < len(evidence):
        used = evidence[cond.evidence_index]
    returned = next((a for a in reversed(result.get("approvals") or []) if a.get("decision") == "Буцаасан"), None)
    checkpoint = next((st for st in reversed(result.get("steps", []))
                       if st.get("tool", "").startswith("checkpoint_")), None)
    archive_folder = (result.get("outputs") or {}).get("archive")
    return {
        "key": ctx.get("case_key", ""),
        "date": result.get("today"),
        "status": status_of(s.get("outcome", "")),
        "outcome": s.get("outcome", ""),
        "unit": request.unit if request else "",
        "purpose": request.purpose if request else "",
        "requested_items": list(request.requested_items) if request else [],
        "supplier": quote.supplier if quote else "",
        "supplier_aliases": list(quote.supplier_aliases) if quote else [],
        "manufacturer": used.issuer if used else "",
        "items": [{"name": l.name, "qty": l.qty, "unit": l.unit, "unit_price": l.unit_price, "total": l.total}
                  for l in (quote.lines if quote else [])],
        "amount": quote.total if quote else None,
        "discount_pct": quote.discount_pct if quote else 0,
        "condition_no": cond.condition_no if cond else None,
        "condition": s.get("condition"),
        "confidence": cond.confidence if cond else None,
        "method": s.get("method"),
        "fallback": cond.fallback_method if cond else None,
        "blockers": list(s.get("blockers") or []),
        "checks": [c["title"] for c in (result.get("review") or {}).get("cards", []) if c.get("level") != "fix"],
        "judgement": s.get("judgement") or "",
        "returned_by": ({"role": returned.get("role"), "comment": returned.get("comment", "")} if returned
                        else {"role": checkpoint.get("input_summary"), "comment": checkpoint.get("output_summary")}
                        if checkpoint and status_of(s.get("outcome", "")) in ("returned", "switched") else None),
        "approvals": list(result.get("approvals") or []),
        "archive_number": os.path.basename(archive_folder).split("_")[0] if archive_folder else "",
        "evidence": [{"kind": e.kind, "issuer": e.issuer, "beneficiary": e.beneficiary,
                      "valid_until": _iso(e.valid_until), "exclusive": e.exclusive,
                      "file": os.path.basename(e.source_file or ""), "used": e is used} for e in evidence],
        "case": result.get("case", ""),
    }


def save(out_dir: str, record: dict) -> str:
    """Write or update the case's record. Same documents → same file, one more attempt."""
    if not record.get("key"):
        return ""
    folder = _dir(out_dir)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, record["key"][:16] + ".json")
    attempts = []
    first = datetime.now().isoformat(timespec="seconds")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                old = json.load(fh)
            attempts, first = old.get("attempts", []), old.get("first_at", first)
            # an approved case stays approved: a later rerun of the same documents does not undo it
            if old.get("status") == "approved" and record["status"] != "approved":
                attempts.append({"at": datetime.now().isoformat(timespec="seconds"), "outcome": record["outcome"],
                                 "status": record["status"]})
                old["attempts"] = attempts
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(old, fh, ensure_ascii=False, indent=2)
                return path
        except (OSError, ValueError):
            pass
    now = datetime.now().isoformat(timespec="seconds")
    attempts.append({"at": now, "outcome": record["outcome"], "status": record["status"]})
    record = {**record, "first_at": first, "last_at": now, "attempts": attempts}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, ensure_ascii=False, indent=2)
    return path


def load_all(out_dir: str) -> list[dict]:
    folder = _dir(out_dir)
    items = []
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name.endswith(".json"):
                try:
                    with open(os.path.join(folder, name), encoding="utf-8") as fh:
                        items.append(json.load(fh))
                except (OSError, ValueError):
                    continue
    items.sort(key=lambda x: x.get("last_at", ""), reverse=True)
    return items


def search(out_dir: str, q: str = "", status: str = "") -> list[dict]:
    words = tokens(q)
    out = []
    for it in load_all(out_dir):
        if status and it.get("status") != status:
            continue
        if words:
            hay = " ".join([it.get("supplier", ""), it.get("unit", ""), it.get("purpose", ""),
                            it.get("manufacturer", ""), it.get("archive_number", ""), it.get("outcome", ""),
                            *it.get("supplier_aliases", []), *(i["name"] for i in it.get("items", []))])
            have = tokens(hay) | {hay.lower()}
            if not all(any(w in h for h in have) for w in words):
                continue
        out.append(it)
    return out


# ---------------------------------------------------------------- similar

def similar(out_dir: str, request, quote, evidence, exclude_key: str = "", limit: int = 3) -> list[dict]:
    """Past cases like this one, best first, each with a score and the reasons it matched."""
    if quote is None:
        return []
    item_now = tokens(*(l.name for l in quote.lines), *(request.requested_items if request else []),
                      request.purpose if request else "")
    sup_now = {_norm_company(n) for n in [quote.supplier, *quote.supplier_aliases] if n}
    sup_now.discard("")
    maker_now = {_norm_company(e.issuer) for e in evidence or [] if e.issuer} - {""}
    hits = []
    for it in load_all(out_dir):
        if exclude_key and it.get("key") == exclude_key:
            continue
        item_then = tokens(*(i["name"] for i in it.get("items", [])), *it.get("requested_items", []),
                           it.get("purpose", ""))
        overlap = item_now & item_then
        jac = len(overlap) / len(item_now | item_then) if item_now and item_then else 0.0
        sup_then = {_norm_company(n) for n in [it.get("supplier", ""), *it.get("supplier_aliases", [])] if n} - {""}
        same_sup = bool(sup_now & sup_then)
        same_maker = bool(maker_now and _norm_company(it.get("manufacturer", "")) in maker_now)
        same_unit = bool(request and it.get("unit") and request.unit == it.get("unit"))
        amt, then = quote.total or 0, it.get("amount") or 0
        near = bool(amt and then and 0.5 <= amt / then <= 2)
        if not (same_sup or same_maker or jac >= 0.2):
            continue
        score = 0.45 * min(1.0, jac * 2) + 0.25 * same_sup + 0.15 * same_maker + 0.1 * same_unit + 0.05 * near
        if score < 0.35:
            continue
        why = []
        if overlap:
            why.append("ижил бараа: " + ", ".join(sorted(overlap)[:4]))
        if same_sup:
            why.append("ижил нийлүүлэгч")
        if same_maker:
            why.append("ижил үйлдвэрлэгч")
        if same_unit:
            why.append("ижил нэгж")
        hits.append({**it, "score": round(score, 2), "why": why})
    hits.sort(key=lambda x: x.get("last_at", ""), reverse=True)   # newest first among equal scores
    hits.sort(key=lambda x: -x["score"])
    return hits[:limit]


def _label(p: dict) -> str:
    ref = p.get("archive_number") or (p.get("key", "")[:8])
    return f"{ref}, {p.get('date')}, {p.get('supplier') or '?'}"


def precedent_finding(hits: list[dict], cond, today: date):
    """What the pool says about this case: one Finding (ok = consistent; ask = look at it).

    data: cases (shown rows), points (yellow reasons), suggestion (a past specialist's
    assessment to start from), evidence (past evidence still valid)."""
    from cosmos_sc.models import Finding
    if not hits:
        return Finding("precedent", "ok", "Өмнө ижил төстэй шийдвэр олдсонгүй.", "", {"cases": []})
    points, good = [], []
    now_no = cond.condition_no if cond else None
    for p in hits:
        st = p.get("status")
        why = p.get("returned_by") or {}
        reason = (why.get("comment") or "").strip()
        if st == "returned":
            points.append(f"{_label(p)} — {why.get('role') or 'хянагч'} буцаасан"
                          + (f": «{reason}»" if reason else "") + ". Шалтгаан одоо шийдэгдсэн эсэхийг шалгана уу.")
        elif st == "blocked":
            points.append(f"{_label(p)} — шийдэгдээгүй: {'; '.join(p.get('blockers', [])[:2])}.")
        elif st == "switched":
            points.append(f"{_label(p)} — {(p.get('outcome') or '').replace('Шилжүүлсэн: ', '')} руу шилжүүлсэн. "
                          f"Энэ удаа тусгай нөхцөлөөр явуулах үндэслэл өөрчлөгдсөн эсэхийг бичнэ үү.")
        elif st == "approved":
            if now_no and p.get("condition_no") and p["condition_no"] != now_no:
                points.append(f"{_label(p)} — {p['condition_no']}-р нөхцөлөөр батлагдсан, одоо {now_no}-р нөхцөл.")
            else:
                good.append(p)
    suggestion = next((p for p in hits if p.get("status") == "approved" and p.get("judgement")
                       and (not now_no or p.get("condition_no") == now_no)), None)
    valid_ev = []
    for p in hits:
        for e in p.get("evidence", []):
            vu = e.get("valid_until")
            if e.get("used") and vu and vu >= today.isoformat() and p.get("status") == "approved":
                valid_ev.append({**e, "case": _label(p)})
    data = {
        "cases": [{k: p.get(k) for k in ("key", "date", "status", "outcome", "supplier", "amount", "condition",
                                          "archive_number", "judgement", "score", "why", "returned_by", "unit")}
                  for p in hits],
        "points": points,
        "suggestion": ({"text": suggestion["judgement"], "from": _label(suggestion)} if suggestion else None),
        "evidence": valid_ev,
    }
    if points:
        return Finding("precedent", "ask", f"Өмнөх ижил төстэй {len(hits)} шийдвэрээс анхаарах {len(points)} зүйл: "
                       + " ".join(points), "", data)
    text = "; ".join(f"{_label(p)} ({p.get('condition') or STATUS_MN.get(p.get('status'), '')})" for p in good)
    return Finding("precedent", "ok", f"Өмнө ижил төстэй худалдан авалт ижил байдлаар батлагдсан: {text}.", "", data)
