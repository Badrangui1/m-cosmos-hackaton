"""Шийдвэрийн сан: дууссан (батлагдсан, цуцлагдсан) хүсэлт бүрийн бүрэн хуулбар.

Хүсэлт дуусах агшинд нэг transaction-д бичигдэнэ: маягт, бараа, саналууд, журмын шалгалт, батлалтын түүх, файлын SHA-256,
шийдвэрийн хуудас (xlsx). decisions хүснэгтийг засах, устгах боломжгүй; дууссан хүсэлт, бараа, хавсралт мөн түгжигдэнэ
(schema.sql-ийн trigger).
"""
import hashlib

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

from . import auth, db, export, kinds, roles, rules, sc, workflow

router = APIRouter()
OUTCOME = {"approved": "Батлагдсан", "cancelled": "Цуцлагдсан", "returned": "Буцаасан", "switched": "Өөр арга руу",
           "blocked": "Хаалттай"}


def save(con, rid, alerts):
    r, items = workflow.load(con, rid)
    files = con.execute("""SELECT id,kind,filename,sha256,is_current FROM attachments WHERE request_id=%s ORDER BY id""", (rid,)).fetchall()
    acts = con.execute("""SELECT a.at,a.stage,a.action,a.note,a.total,u.full_name AS who FROM actions a
        JOIN users u ON u.id=a.user_id WHERE a.request_id=%s ORDER BY a.id""", (rid,)).fetchall()
    kind = rules.effective_kind(con, r, items)
    snap = jsonable_encoder({"request": r, "items": items, "offers": kinds.score_offers(kind, r["offers"]),
                             "checks": alerts, "history": acts, "files": files})
    _, data = export.sheet(con, rid)
    con.execute("""INSERT INTO decisions (request_id,outcome,kind,total,snapshot,sheet,sheet_sha256)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (rid, "approved" if r["stage"] == "done" else "cancelled", kind, rules.total(items), Jsonb(snap), data,
                 hashlib.sha256(data).hexdigest()))


def status(con, rid):
    """Сангийн бичлэг ба бүрэн бүтэн байдал: хуудас, хавсралтын SHA-256-г дахин тооцож тулгана."""
    d = con.execute("SELECT * FROM decisions WHERE request_id=%s", (rid,)).fetchone()
    if not d:
        return None
    now = {f["id"]: hashlib.sha256(bytes(f["data"])).hexdigest() for f in
           con.execute("SELECT id,data FROM attachments WHERE request_id=%s", (rid,))}
    intact = (hashlib.sha256(bytes(d["sheet"])).hexdigest() == d["sheet_sha256"]
              and now == {f["id"]: f["sha256"] for f in d["snapshot"]["files"]})
    return {"decided_at": d["decided_at"], "outcome": d["outcome"], "sheet_sha256": d["sheet_sha256"], "intact": intact}


@router.get("/api/decisions")
def decisions(u=Depends(auth.current_user)):
    """Харах эрхтэй шийдвэрүүд; хянагчдад өмнөх COSMOS-ийн сан нэмж харагдана."""
    out = []
    with db.conn() as con:
        rows = con.execute("""SELECT d.decided_at,d.outcome,d.kind AS dkind,d.total,r.*,p.name AS department FROM decisions d
            JOIN requests r ON r.id=d.request_id JOIN departments p ON p.id=r.department_id
            ORDER BY d.id DESC LIMIT 1000""").fetchall()
        for r in rows:
            if workflow.can_view(con, r, u):
                out.append({"id": r["id"], "no": r["no"], "date": r["decided_at"].astimezone().date().isoformat(),
                            "kind": r["dkind"], "kind_label": kinds.LABELS[r["dkind"]], "outcome": r["outcome"],
                            "outcome_label": OUTCOME[r["outcome"]], "supplier": r["supplier"], "department": r["department"],
                            "purpose": r["purpose"], "total": float(r["total"]), "files": []})
    if roles.has(u, *sc.REVIEW):
        try:
            old = sc.cosmos().history_items({})
        except Exception:                        # COSMOS хавтас алга: платформын сан ажилласаар байна
            old = []
        for h in old:
            out.append({"id": None, "no": h.get("archive_number") or "", "date": h.get("date") or "", "kind": "special",
                        "kind_label": kinds.LABELS["special"], "outcome": h.get("status"),
                        "outcome_label": OUTCOME.get(h.get("status"), h.get("status")), "supplier": h.get("supplier") or "",
                        "department": h.get("unit") or "", "purpose": h.get("purpose") or "", "total": h.get("amount") or 0,
                        "files": h.get("files") or []})
    return sorted(out, key=lambda x: x["date"], reverse=True)
