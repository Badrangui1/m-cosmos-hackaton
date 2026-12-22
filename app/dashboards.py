"""Самбаруудын API ба админы эрх удирдлага.

  GET  /api/portal/me             нэвтэрсэн хэрэглэгч, эрх, харж болох самбар/хуудсууд
  GET  /api/dash/admin            Админ · Харьцуулалтын шинжилгээ + платформын тойм + хэрэглэгчид   (admin)
  GET  /api/dash/direct           Шууд худалдан авалт (бүх хэрэглэгч; өгөгдөл эрхээр шүүгдэнэ)
  GET  /api/dash/sc               Тусгай нөхцөл / COSMOS                                     (proc, fin, approver, admin)
  PUT  /api/admin/users/{id}/roles   эрх олгох/хасах, role_audit-д бичнэ                      (admin)
  Claude API түлхүүр: /api/admin/claude (app/claude.py)
"""
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import auth, claude, config, db, roles, sc, workflow
from .tender import router as tender

router = APIRouter()
User = Depends(auth.current_user)
LIVE = ("manager", "proc1", "finance", "proc2", "approver")


def f(v):
    return float(v) if isinstance(v, Decimal) else (v or 0)


def top(counter: Counter, n=8):
    return [{"label": k, "value": v} for k, v in counter.most_common(n)]


# ---------------------------------------------------------------- portal

@router.get("/api/portal/me")
def me(u=User):
    with db.conn() as con:
        mgr = roles.is_manager(con, u)
    derived = (["requester"] if u["department_id"] else []) + (["manager"] if mgr else [])
    return {"id": u["id"], "full_name": u["full_name"], "department": u["department"], "roles": list(u["roles"]),
            "derived": derived, "labels": roles.LABELS, **roles.menu(u)}


# ---------------------------------------------------------------- tender (admin)

def tender_stats(jobs: list[dict]) -> dict:
    scores, crit, req_status, errors, suppliers = [], 0, Counter(), 0, defaultdict(lambda: {"n": 0, "sum": 0, "wins": 0})
    table = []
    for j in jobs:
        ok = [c for c in j.get("companies", []) if c.get("result") and not c["result"].get("_error")]
        errors += sum(1 for c in j.get("companies", []) if (c.get("result") or {}).get("_error"))
        winner = max(ok, key=lambda c: c["result"].get("overall_score") or 0, default=None)
        for c in ok:
            r = c["result"]
            s = r.get("overall_score") or 0
            scores.append(s)
            crit += len(r.get("critical_issues") or [])
            req_status.update(x.get("status") for x in r.get("requirements") or [])
            sp = suppliers[c["name"]]
            sp["n"] += 1
            sp["sum"] += s
            if c is winner:
                sp["wins"] += 1
        table.append({
            "id": j["id"], "created_at": j.get("created_at"), "created_by": j.get("created_by"), "status": j.get("status"),
            "companies": len(j.get("companies", [])), "budget": j.get("budget"),
            "requirements": (j.get("requirements") or "").strip().splitlines()[0][:120] if j.get("requirements") else "",
            "winner": winner["name"] if winner else None,
            "winner_score": winner["result"].get("overall_score") if winner else None,
            "winner_price": winner["result"].get("price_total") if winner else None,
        })
    latest = None
    if jobs:
        j = jobs[0]
        latest = {"id": j["id"], "created_at": j.get("created_at"), "companies": [
            {"name": c["name"], "score": (c.get("result") or {}).get("overall_score") or 0,
             "error": bool((c.get("result") or {}).get("_error")),
             "price": (c.get("result") or {}).get("price_total"),
             "met": Counter(x.get("status") for x in (c.get("result") or {}).get("requirements") or []),
             "issues": ((c.get("result") or {}).get("critical_issues") or [])[:3],
             "summary": (c.get("result") or {}).get("summary") or ""} for c in j.get("companies", [])]}
    board = sorted(({"name": k, "evaluated": v["n"], "avg": round(v["sum"] / v["n"], 1), "wins": v["wins"]}
                    for k, v in suppliers.items()), key=lambda x: (-x["wins"], -x["avg"]))
    return {
        "kpi": {"analyses": len(jobs), "suppliers": sum(len(j.get("companies", [])) for j in jobs),
                "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
                "critical": crit, "errors": errors},
        "req_status": {k: req_status.get(k, 0) for k in ("fully_met", "partially_met", "not_met")},
        "score_bins": [sum(1 for s in scores if lo <= s < hi) for lo, hi in ((0, 50), (50, 70), (70, 85), (85, 101))],
        "jobs": table[:50], "latest": latest, "board": board[:15],
    }


@router.get("/api/dash/admin")
def admin_dash(u=Depends(roles.require("admin"))):
    out = {"tender": tender_stats(tender.saved_jobs()), "matrix": roles.MATRIX, "role_labels": roles.LABELS}
    with db.conn() as con:
        out["direct"] = {r["stage"]: {"count": r["n"], "amount": f(r["amount"])} for r in con.execute(
            """SELECT r.stage, count(*) AS n, COALESCE(SUM(t.s),0) AS amount FROM requests r
               LEFT JOIN (SELECT request_id, SUM(qty*price) s FROM request_items GROUP BY request_id) t ON t.request_id=r.id
               GROUP BY r.stage""")}
        users = con.execute("""SELECT u.id, u.username, u.full_name, u.is_active, d.name AS department, m.full_name AS manager,
                 COALESCE((SELECT array_agg(role ORDER BY role) FROM user_roles x WHERE x.user_id=u.id), '{}') AS roles,
                 EXISTS (SELECT 1 FROM users s WHERE s.manager_id=u.id AND s.is_active) AS is_manager
               FROM users u LEFT JOIN departments d ON d.id=u.department_id LEFT JOIN users m ON m.id=u.manager_id
               ORDER BY u.is_active DESC, d.name NULLS LAST, u.full_name""").fetchall()
        out["users"] = [dict(x, roles=list(x["roles"])) for x in users]
        out["audit"] = [dict(a, at=a["at"].astimezone()) for a in con.execute(   # серверийн цагийн бүсээр
            """SELECT a.at, a.role, a.granted, b.full_name AS by, t.full_name AS target
               FROM role_audit a JOIN users b ON b.id=a.changed_by JOIN users t ON t.id=a.user_id
               ORDER BY a.id DESC LIMIT 20""").fetchall()]
        out["claude"] = claude.status(con)          # Тохиргоо: Claude API түлхүүр (бүтнээр нь буцаахгүй)
    try:
        out["sc"] = dict(Counter(h.get("status") for h in sc.cosmos().history_items({})))
    except Exception as e:   # COSMOS хавтас алга бол админ самбар ажилласаар байна
        out["sc"] = {"_error": str(e)[:200]}
    out["role_counts"] = {r: sum(1 for x in out["users"] if r in x["roles"] and x["is_active"]) for r in roles.ROLES}
    return out


class RoleSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roles: list[str]


@router.put("/api/admin/users/{uid}/roles")
def set_roles(uid: int, body: RoleSet, u=Depends(roles.require("admin"))):
    want = set(body.roles)
    if not want <= set(roles.ROLES):
        raise HTTPException(400, "Үл мэдэгдэх эрх")
    if uid == u["id"] and "admin" not in want:
        raise HTTPException(400, "Өөрийнхөө админ эрхийг хасах боломжгүй")
    with db.conn() as con:
        if not con.execute("SELECT 1 FROM users WHERE id=%s", (uid,)).fetchone():
            raise HTTPException(404, "Хэрэглэгч олдсонгүй")
        have = {r["role"] for r in con.execute("SELECT role FROM user_roles WHERE user_id=%s FOR UPDATE", (uid,))}
        for r in sorted(want - have):
            con.execute("INSERT INTO user_roles VALUES (%s,%s)", (uid, r))
            con.execute("INSERT INTO role_audit (changed_by,user_id,role,granted) VALUES (%s,%s,%s,TRUE)", (u["id"], uid, r))
        for r in sorted(have - want):
            con.execute("DELETE FROM user_roles WHERE user_id=%s AND role=%s", (uid, r))
            con.execute("INSERT INTO role_audit (changed_by,user_id,role,granted) VALUES (%s,%s,%s,FALSE)", (u["id"], uid, r))
    return {"roles": sorted(want)}


# ---------------------------------------------------------------- direct purchase

def _alert_key(title: str) -> str:
    """'Үнэ өмнөхөөс их өндөр: Цаас' → 'Үнэ өмнөхөөс их өндөр' — тоо, нэрийг хасаж бүлэглэнэ."""
    return re.split(r" \(|:", title, maxsplit=1)[0].strip()


@router.get("/api/dash/direct")
def direct_dash(u=User):
    everything = roles.has(u, "proc", "fin", "admin")
    now = datetime.now(timezone.utc)
    with db.conn() as con:
        rows = con.execute("""SELECT r.*, d.name AS department, q.full_name AS requester,
              (SELECT COALESCE(SUM(qty*price),0) FROM request_items i WHERE i.request_id=r.id) AS total
            FROM requests r JOIN departments d ON d.id=r.department_id JOIN users q ON q.id=r.requester_id
            WHERE r.kind IS NULL OR r.kind='direct' ORDER BY r.id DESC LIMIT 5000""").fetchall()
        # proc/fin/admin бүгдийг харна, гэхдээ бусдын ноорогийг үгүй (workflow.can_view-тэй ижил)
        if everything:
            rows = [r for r in rows if r["stage"] != "draft" or u["id"] in (r["requester_id"], r["manager_id"])]
        else:
            rows = [r for r in rows if workflow.can_view(con, r, u)]
        ids = [r["id"] for r in rows]
        mine = [r for r in rows if r["stage"] not in ("done", "cancelled") and workflow.can_act(con, r, u)]
        cycle = con.execute("""SELECT request_id, MAX(at) FILTER (WHERE action='submit') AS s, MAX(at) AS e
              FROM actions WHERE request_id = ANY(%s) GROUP BY request_id""", (ids,)).fetchall()
        alerts = con.execute("""SELECT DISTINCT ON (request_id) request_id, alerts FROM actions
              WHERE request_id = ANY(%s) AND stage='proc1' ORDER BY request_id, id DESC""", (ids,)).fetchall()
        returns = con.execute("""SELECT stage, count(*) AS n FROM actions WHERE request_id = ANY(%s) AND action='return'
              GROUP BY stage""", (ids,)).fetchall()

    live = [r for r in rows if r["stage"] != "cancelled"]
    done = {r["id"] for r in rows if r["stage"] == "done"}
    days = [(c["e"] - c["s"]).total_seconds() / 86400 for c in cycle if c["request_id"] in done and c["s"]]
    stage = Counter(r["stage"] for r in rows)
    amount = defaultdict(float)
    for r in rows:
        amount[r["stage"]] += f(r["total"])
    months = []
    first = date.today().replace(day=1)
    for k in range(11, -1, -1):
        y, m = divmod(first.year * 12 + first.month - 1 - k, 12)
        key = f"{y}-{m + 1:02d}"
        sel = [r for r in live if r["created_at"].strftime("%Y-%m") == key]
        months.append({"month": key, "count": len(sel), "amount": sum(f(r["total"]) for r in sel)})
    sup, dep = Counter(), Counter()
    for r in live:
        sup[r["supplier"]] += f(r["total"])
        dep[r["department"]] += 1
    al = Counter()
    for a in alerts:
        al.update({_alert_key(x["title"]) for x in (a["alerts"] or []) if x.get("level") in ("red", "amber")})
    red = sum(1 for a in alerts if any(x.get("level") == "red" for x in (a["alerts"] or [])))
    pending = sorted((r for r in rows if r["stage"] in LIVE), key=lambda r: r["updated_at"])

    def brief(r):
        return {"id": r["id"], "no": r["no"], "purpose": r["purpose"], "supplier": r["supplier"],
                "department": r["department"], "requester": r["requester"], "stage": r["stage"],
                "stage_label": workflow.LABELS[r["stage"]], "total": f(r["total"]),
                "age_days": round((now - r["updated_at"]).total_seconds() / 86400, 1),
                "valid_until": r["valid_until"].isoformat() if r["valid_until"] else None}

    return {
        "scope": "Бүх хүсэлт" if everything else "Таны үүсгэсэн, удирдсан, оролцсон хүсэлтүүд",
        "limit": config.AMOUNT_LIMIT,
        "kpi": {"total": len(rows), "amount": sum(f(r["total"]) for r in live), "done": len(done),
                "done_amount": amount["done"], "in_progress": sum(stage[s] for s in LIVE), "returned": stage["returned"],
                "mine": len(mine), "avg_days": round(sum(days) / len(days), 1) if days else None,
                "red_share": round(100 * red / len(alerts)) if alerts else None},
        "stages": [{"stage": s, "label": workflow.LABELS[s], "count": stage[s], "amount": amount[s]}
                   for s in ("draft", *LIVE, "returned", "done", "cancelled")],
        "months": months, "suppliers": top(sup), "departments": top(dep), "alerts": top(al, 10),
        "returns": [{"label": workflow.LABELS.get(x["stage"], x["stage"]), "value": x["n"]} for x in returns],
        "queue": [brief(r) for r in mine[:25]], "oldest": [brief(r) for r in pending[:10]],
        "recent": [brief(r) for r in rows[:15]],
    }


# ---------------------------------------------------------------- special conditions (COSMOS)

BANDS = ((5e6, "≤ 5 сая"), (20e6, "5–20 сая"), (50e6, "20–50 сая"), (100e6, "50–100 сая"),
         (300e6, "100–300 сая"), (1e9, "300 сая – 1 тэрбум"), (float("inf"), "> 1 тэрбум (ТУЗ)"))
STATUS = {"approved": "Батлагдсан", "returned": "Буцаасан", "switched": "Өөр арга руу", "blocked": "Хаалттай"}


def band(x):
    return next(label for lim, label in BANDS if (x or 0) <= lim)


def _reason(h):
    """Батлагдаагүй хэргийн шалтгаан: гарын үсэг зурагчийн тайлбар, байхгүй бол эхний шийдэх зүйлс."""
    if h.get("status") == "approved":
        return None
    rb = h.get("returned_by")
    comment = rb.get("comment") if isinstance(rb, dict) else None
    blockers = [b if isinstance(b, str) else (b.get("title") or "") for b in (h.get("blockers") or [])]
    return comment or ("; ".join(x for x in blockers[:2] if x) or None)


@router.get("/api/dash/sc")
def sc_dash(u=Depends(roles.require(*sc.REVIEW))):
    c = sc.cosmos()
    hist = c.history_items({})
    arch = c.archive_items({})
    today = c.today()
    status = Counter(h.get("status") for h in hist)
    cond, unit_n, unit_amt, bands, blockers = Counter(), Counter(), Counter(), Counter(), Counter()
    for h in hist:
        cond[(h.get("condition") or "Тогтоогдоогүй")] += 1
        unit_n[h.get("unit") or "—"] += 1
        bands[band(h.get("amount"))] += 1
        if h.get("status") == "approved":
            unit_amt[h.get("unit") or "—"] += h.get("amount") or 0
        else:
            blockers.update(b if isinstance(b, str) else (b.get("title") or str(b)) for b in (h.get("blockers") or []))
    expiring = []
    for a in arch:
        v = a.get("evidence_valid_until")
        try:
            left = (date.fromisoformat(v) - today).days if v else None
        except ValueError:
            left = None
        if left is not None and left <= 120:
            expiring.append({"number": a["number"], "supplier": a["supplier"], "valid_until": v, "days_left": left})
    signers = [len(a.get("approvals") or []) for a in arch]
    run = c.CURRENT
    return {
        "today": today.isoformat(), "demo_date": bool(os.environ.get("COSMOS_TODAY")),
        "kpi": {"cases": len(hist), "approved": status["approved"],
                "approved_amount": sum(h.get("amount") or 0 for h in hist if h.get("status") == "approved"),
                "returned": status["returned"], "switched": status["switched"], "blocked": status["blocked"],
                "approval_rate": round(100 * status["approved"] / len(hist)) if hist else None,
                "archived": len(arch), "tampered": sum(1 for a in arch if a.get("changed")),
                "avg_signers": round(sum(signers) / len(signers), 1) if signers else None},
        "status": [{"key": k, "label": v, "value": status[k]} for k, v in STATUS.items()],
        "conditions": top(cond, 6), "units": [{"label": k, "value": v, "amount": unit_amt[k]} for k, v in unit_n.most_common(8)],
        "bands": [{"label": lab, "value": bands[lab]} for _, lab in BANDS],
        "blockers": top(blockers, 8), "expiring": sorted(expiring, key=lambda x: x["days_left"]),
        "archive": [{k: a.get(k) for k in ("number", "date", "supplier", "unit", "amount_incl_vat", "condition", "judgement")}
                    | {"signers": len(a.get("approvals") or []), "changed": bool(a.get("changed"))} for a in arch],
        "recent": [{k: h.get(k) for k in ("date", "supplier", "unit", "amount", "condition", "confidence", "status",
                                          "archive_number")}
                   | {"status_label": STATUS.get(h.get("status"), h.get("status")), "reason": _reason(h)}
                   for h in sorted(hist, key=lambda h: h.get("date") or "", reverse=True)[:20]],
        "run": None if run is None else {"state": run.state, "pending": sc._pending_event(run)},
    }
