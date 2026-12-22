"""Батлах урсгал: хэн, ямар шатанд, юу хийж болох вэ."""
from fastapi import HTTPException
from . import kinds, rules, special

LABELS = {"draft": "Ноорог", "manager": "Шууд удирдлага", "proc1": "ХА хянах", "finance": "Санхүү",
          "proc2": "ХА дахин хянах", "approver": "Удирдлагын батлалт", "done": "Батлагдсан",
          "returned": "Засварт буцсан", "cancelled": "Цуцлагдсан"}
EDITABLE = ("draft", "returned")

def load(con, rid, lock=False):
    r = con.execute("SELECT * FROM requests WHERE id=%s" + (" FOR UPDATE" if lock else ""), (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "Хүсэлт олдсонгүй")
    items = con.execute("SELECT line,name,spec,unit,qty,price FROM request_items WHERE request_id=%s ORDER BY line", (rid,)).fetchall()
    return r, items

def can_view(con, r, u):
    if u["id"] in (r["requester_id"], r["manager_id"]):
        return True
    if r["kind"] in kinds.ADMIN_KINDS and "admin" not in u["roles"] and r["stage"] != "draft" and can_act(con, r, u):
        return True                       # харьцуулалт: бусад эрхтэнд зөвхөн батлах ээлж нь ирэхэд харагдана
    # Нэгдсэн платформд approver эрх Тусгай нөхцөлд зориулагдсан тул бүх хүсэлтийг зөвхөн proc, fin, admin харна
    see_all = {"admin"} if r["kind"] in kinds.ADMIN_KINDS else {"proc", "fin", "admin"}
    if r["stage"] != "draft" and set(u["roles"]) & see_all:
        return True
    return bool(con.execute("""SELECT 1 FROM request_approvers WHERE request_id=%s AND user_id=%s
        UNION SELECT 1 FROM actions WHERE request_id=%s AND user_id=%s""", (r["id"], u["id"], r["id"], u["id"])).fetchone())

def current_approver(con, rid):
    return con.execute("""SELECT step,user_id FROM request_approvers WHERE request_id=%s AND approved_at IS NULL
                          ORDER BY step LIMIT 1""", (rid,)).fetchone()

def can_act(con, r, u):
    s, me = r["stage"], u["id"]
    if s in EDITABLE:
        return me == r["requester_id"]
    if s in ("done", "cancelled") or me == r["requester_id"]:   # өөрийн хүсэлтийг батлахгүй
        return False
    if s == "manager":
        return me == r["manager_id"]
    if s in ("proc1", "proc2"):
        return "proc" in u["roles"] and me != r["manager_id"]
    if s == "finance":
        did_proc = con.execute("SELECT 1 FROM actions WHERE request_id=%s AND user_id=%s AND stage IN ('proc1','proc2')",
                               (r["id"], me)).fetchone()
        return "fin" in u["roles"] and me != r["manager_id"] and not did_proc
    if s == "approver":
        a = current_approver(con, r["id"])
        did_review = con.execute("SELECT 1 FROM actions WHERE request_id=%s AND user_id=%s AND stage IN ('proc1','proc2','finance')",
                                 (r["id"], me)).fetchone()
        return bool(a and a["user_id"] == me and not did_review)
    return False

def record(con, r, u, action, note, items, alerts):
    from psycopg.types.json import Jsonb
    con.execute("""INSERT INTO actions (request_id,user_id,stage,action,note,total,alerts)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                (r["id"], u["id"], r["stage"], action, note, rules.total(items), Jsonb(alerts)))

def set_stage(con, rid, stage, **extra):
    cols = "".join(f", {k}=%({k})s" for k in extra)          # түлхүүрүүд нь кодоос л ирнэ
    con.execute(f"UPDATE requests SET stage=%(stage)s, version=version+1, updated_at=now(){cols} WHERE id=%(id)s",
                {"stage": stage, "id": rid, **extra})

def submit(con, rid, u):
    r, items = load(con, rid, lock=True)
    if r["stage"] not in EDITABLE or r["requester_id"] != u["id"]:
        raise HTTPException(403, "Энэ хүсэлтийг илгээх боломжгүй")
    if not u["manager_id"]:
        raise HTTPException(400, "Таны шууд удирдлага бүртгэгдээгүй байна. Админд хандана уу.")
    alerts = rules.check(con, r, items)
    # Ашиг сонирхлын (private) анхааруулгыг хүсэлт үүсгэгчид мэдэгдэхгүй: ХА мэргэжилтэн харж зогсооно
    red = [a["title"] for a in alerts if a["level"] == "red" and not a.get("private")]
    if red:
        raise HTTPException(400, "Илгээхээс өмнө шийднэ үү: " + "; ".join(red))
    sug = rules.suggestion(con, r, items)
    kind = r["kind"] or sug["kind"]
    condition = None
    if kind == "special":
        condition = r["condition_no"] or special.assess(con, r, items)["detected"]
    con.execute("DELETE FROM request_approvers WHERE request_id=%s", (rid,))
    record(con, r, u, "submit", "", items, alerts)
    set_stage(con, rid, "manager", manager_id=u["manager_id"], budget_line=None, budget_amount=None, kind=kind,
              kind_suggested=sug["kind"], condition_no=condition,
              justification=r["justification"] or rules.justification(con, r, items))

def decide(con, rid, u, d):
    r, items = load(con, rid, lock=True)
    if not can_view(con, r, u):   # харах эрхгүй хүнд хүсэлт байгаа эсэхийг 409/403-аар ч илрүүлэхгүй (GET-тэй ижил 404)
        raise HTTPException(404, "Хүсэлт олдсонгүй")
    stage, note = r["stage"], d.note.strip()
    if r["version"] != d.version:
        raise HTTPException(409, "Хүсэлт өөрчлөгдсөн байна. Хуудсаа шинэчилнэ үү.")
    if not can_act(con, r, u):
        raise HTTPException(403, "Энэ шатанд шийдвэр гаргах эрхгүй")
    if d.action != "approve" and not note:
        raise HTTPException(400, "Буцаах, цуцлахад шалтгаанаа бичнэ")
    if stage in EDITABLE:
        if d.action != "cancel":
            raise HTTPException(400, "Энэ үйлдэл боломжгүй")
        record(con, r, u, "cancel", note, items, [])
        return _finish(con, rid, "cancelled", [], keep=stage != "draft")   # илгээж байгаагүй ноорог санд орохгүй
    alerts = rules.check(con, r, items)
    if d.action != "approve":
        record(con, r, u, d.action, note, items, alerts)
        return set_stage(con, rid, "returned") if d.action == "return" else _finish(con, rid, "cancelled", alerts)

    if stage != "manager" and any(a["level"] == "red" for a in alerts):
        raise HTTPException(400, "Улаан анхааруулгатай тул батлах боломжгүй")
    if stage == "proc1" and any(a["level"] == "amber" for a in alerts) and not note:
        raise HTTPException(400, "Шар анхааруулгад тайлбар бичнэ")
    extra, nxt = {}, {"manager": "proc1", "proc1": "finance", "finance": "proc2", "proc2": "approver"}.get(stage)
    if stage == "finance":
        if not d.budget_line.strip() or d.budget_amount is None:
            raise HTTPException(400, "Төсвийн зүйл, дүнг оруулна")
        if d.budget_amount < rules.total(items):
            raise HTTPException(400, "Төсөв хүрэлцэхгүй байна")
        extra = {"budget_line": d.budget_line.strip(), "budget_amount": d.budget_amount}
    if stage == "proc2":
        rows = con.execute("""SELECT step, approver_id FROM approval_matrix
            WHERE department_id=%s AND %s > min_amount ORDER BY step""", (r["department_id"], rules.total(items))).fetchall()
        if not rows:
            raise HTTPException(400, "Энэ нэгжид эрх шилжүүлэх матриц тохируулаагүй байна")
        if any(x["approver_id"] == r["requester_id"] for x in rows):
            raise HTTPException(400, "Матрицын батлагч нь хүсэлт үүсгэгч өөрөө байна")
        for x in rows:
            con.execute("INSERT INTO request_approvers (request_id,step,user_id) VALUES (%s,%s,%s)",
                        (rid, x["step"], x["approver_id"]))
    if stage == "proc1" and r["kind"] == "special" and any(x["title"].startswith("Нөхцөл хэсэгчлэн") for x in alerts):
        # COSMOS-ийн ЦЭГ 2: ХА мэргэжилтний бичсэн үнэлгээ шийдвэрийн хуудасны ТАЙЛБАР-т орно
        mark = " ХА мэргэжилтний үнэлгээ: "
        extra["justification"] = r["justification"].split(mark)[0] + mark + note
    record(con, r, u, "approve", note, items, alerts)
    if stage == "approver":
        con.execute("UPDATE request_approvers SET approved_at=now() WHERE request_id=%s AND step=%s",
                    (rid, current_approver(con, rid)["step"]))
        nxt = "approver" if current_approver(con, rid) else "done"
    if nxt == "done":
        return _finish(con, rid, "done", alerts)
    set_stage(con, rid, nxt, **extra)

def _finish(con, rid, stage, alerts, keep=True):
    """Түгжиж (schema.sql-ийн trigger), шийдвэрийн санд бүрэн хуулбарыг нь хадгална."""
    set_stage(con, rid, stage)
    if keep:
        from . import bank                                  # bank нь workflow-г ашигладаг
        bank.save(con, rid, alerts)

def next_actors(con, rid):
    r, _ = load(con, rid)
    s = r["stage"]
    if s == "manager":
        ids = [r["manager_id"]]
    elif s in ("proc1", "proc2", "finance"):
        role = "fin" if s == "finance" else "proc"
        ids = [x["user_id"] for x in con.execute("SELECT user_id FROM user_roles WHERE role=%s", (role,))]
    elif s == "approver":
        ids = [current_approver(con, rid)["user_id"]]
    else:
        ids = [r["requester_id"]]
    rows = con.execute("SELECT email FROM users WHERE id = ANY(%s) AND email IS NOT NULL", (ids,))
    return r, [x["email"] for x in rows]
