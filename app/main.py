import hashlib
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from psycopg.types.json import Jsonb

from . import auth, bank, claude, config, dashboards, db, export, kinds, mcp_bridge, rules, sc, setup, special, workflow
from .notify import notify
from .tender import router as tender

@asynccontextmanager
async def lifespan(app):
    if config.DATABASE_URL:
        db.init()
        _auto_setup()
    elif db.url():
        try:
            db.init()
        except Exception as e:
            print("Өгөгдлийн сантай холбогдож чадсангүй:", e)
    claude.ensure_file()
    yield
    db.close()

def _auto_setup():
    """DATABASE_URL байвал schema + demo хэрэглэгчийг автомат үүсгэнэ."""
    try:
        with db.conn() as con:
            tables = [r[0] for r in con.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname=current_schema()")]
            if "users" in tables:
                return
        import psycopg
        con = psycopg.connect(config.DATABASE_URL, autocommit=True)
        con.execute(db.SCHEMA.read_text(encoding="utf-8"))
        con.close()
        db.close()
        db.init()
        from . import manage
        pw = "cosmos2026"
        with db.conn() as con:
            manage.demo(con, pw)
        print(f"Auto-setup: schema + demo хэрэглэгчид үүсгэлээ (pw: {pw})")
    except Exception as e:
        print(f"Auto-setup алдаа (хэвийн ажиллаж магадгүй): {e}")

app = FastAPI(title="Худалдан авалтын нэгдсэн платформ", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["https://mcp.aizone.mn", "http://localhost:8000", "https://badrangui1.github.io", "https://cosmos-procurement-jp8v.onrender.com"],
                   allow_methods=["*"], allow_headers=["*"])

STRICT_CSP = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
# Харьцуулалт (Alpine.js CDN, inline код) болон COSMOS (inline код) хуудсууд анхных хэвээр орж ирсэн тул
# зөвхөн тэр хоёр хуудсанд CSP-г сулруулна. Дараагийн алхам: Alpine-ийг дотооддоо байрлуулж, кодыг файл руу гаргах.
LEGACY_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net; "
              "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
              "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
LEGACY_PAGES = ("/tender/", "/sc/")

@app.middleware("http")
async def security(request: Request, call_next):
    # CSRF: өөрчлөлт хийх хүсэлт бүр өөрийн хуудаснаас ирсэн header-тэй байна
    if request.method not in ("GET", "HEAD") and not request.url.path.startswith("/api/mcp/") and request.headers.get("x-requested-with") != "shha":
        return JSONResponse({"detail": "Хориотой хүсэлт"}, 403)
    res = await call_next(request)
    legacy = request.url.path in LEGACY_PAGES or request.url.path in ("/tender/index.html", "/sc/index.html")
    res.headers["Content-Security-Policy"] = LEGACY_CSP if legacy else STRICT_CSP
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api/"):
        res.headers["Cache-Control"] = "no-store"
        # Шинэ хуудас ?v=-тэй дуудна. Үгүй бол хөтөч хадгалсан хуучин скриптээ ажиллуулж байна: кэшийг нь цэвэрлүүлнэ
        if request.url.path == "/api/portal/me" and "v" not in request.query_params:
            res.headers["Clear-Site-Data"] = '"cache"'
    else:       # хөтөч хуучин хуудас, скриптийг шинэтэй хольж харуулахгүй: хэрэглэх бүртээ өөрчлөгдсөн эсэхийг асууна
        res.headers.setdefault("Cache-Control", "no-cache")
    return res

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Login(Strict):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)

Unit = Literal["ш", "ком", "багц", "хайрцаг", "боодол", "хос", "м", "м²", "м³", "кг", "тн", "л", "цаг", "хоног", "сар", "жил"]

class Item(Strict):
    name: str = Field(min_length=1, max_length=200)
    spec: str = Field("", max_length=500)
    unit: Unit = "ш"
    qty: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)

class Offer(Strict):
    """Харьцуулалтын нэг нийлүүлэгчийн санал. score: харьцуулалтад техникийн, нээлттэйд хорооны нийт оноо."""
    supplier: str = Field(min_length=1, max_length=200)
    price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    days: Optional[int] = Field(None, ge=0, le=3650)
    score: Optional[Decimal] = Field(None, ge=0, le=100, decimal_places=2)
    ok: bool = True
    note: str = Field("", max_length=500)

class Form(Strict):
    """Ноорог: нийлүүлэгч, төлбөрийн нөхцөл хоосон байж болно, дутуу зүйлийг журмын шалгалт илгээхээс өмнө зогсооно."""
    kind: Optional[Literal["direct", "comparison", "special", "tender"]] = None      # None = систем таамаглана
    kind_reason: str = Field("", max_length=500)
    condition_no: Optional[int] = Field(None, ge=1, le=5)
    justification: str = Field("", max_length=3000)
    offers: list[Offer] = Field([], max_length=30)
    portal: bool = False
    purpose: str = Field(min_length=1, max_length=500)
    supplier: str = Field("", max_length=200)
    supplier_reg: str = Field("", max_length=30)
    quote_no: str = Field("", max_length=60)
    valid_until: Optional[date] = None
    quote_total: Optional[Decimal] = Field(None, ge=0, max_digits=14, decimal_places=2)
    pay_terms: str = Field("", max_length=200)
    delivery: Optional[date] = None
    warranty: str = Field("", pattern=r"^([1-9][0-9]{0,2} (хоног|сар|жил))?$")
    items: list[Item] = Field(min_length=1, max_length=100)

class Decision(Strict):
    action: Literal["approve", "return", "cancel"]
    version: int
    note: str = Field("", max_length=1000)
    budget_line: str = Field("", max_length=100)
    budget_amount: Optional[Decimal] = Field(None, gt=0, max_digits=14, decimal_places=2)

FIELDS = ["purpose", "supplier", "supplier_reg", "quote_no", "valid_until", "quote_total", "pay_terms", "delivery", "warranty",
          "kind", "kind_reason", "condition_no", "justification", "offers", "portal"]
User = Depends(auth.current_user)

def _admin_only(body, u):
    if body.kind in kinds.ADMIN_KINDS and "admin" not in u["roles"]:
        raise HTTPException(403, "Харьцуулалтыг зөвхөн админ хийнэ")

def form_values(body):
    # delivery нь санд текст баганад YYYY-MM-DD хэлбэрээр хадгалагдана
    return body.model_dump(include=set(FIELDS)) | {"delivery": body.delivery.isoformat() if body.delivery else "",
                                                   "offers": Jsonb([o.model_dump(mode="json") for o in body.offers])}

@app.post("/api/login")
def login(body: Login, response: Response):
    token = auth.login(body.username, body.password)
    response.set_cookie("session", token, httponly=True, secure=config.COOKIE_SECURE, samesite="strict",
                        max_age=config.SESSION_HOURS * 3600)
    return {"ok": True}

@app.post("/api/logout")
def logout(request: Request, response: Response):
    auth.logout(request.cookies.get("session", ""))
    response.delete_cookie("session")
    return {"ok": True}

@app.get("/api/me")
def me(u=User):
    return {**u, "labels": workflow.LABELS}

@app.get("/api/requests")
def list_requests(u=User):
    with db.conn() as con:
        rows = con.execute("""SELECT r.*, d.name AS department,
              (SELECT COALESCE(SUM(qty*price),0) FROM request_items i WHERE i.request_id=r.id) AS total
            FROM requests r JOIN departments d ON d.id=r.department_id ORDER BY r.id DESC LIMIT 500""").fetchall()
        out = []
        for r in rows:
            if workflow.can_view(con, r, u):
                out.append({k: r[k] for k in ("id", "no", "department", "purpose", "supplier", "stage", "total", "kind")}
                           | {"mine": workflow.can_act(con, r, u), "kind_label": kinds.LABELS.get(r["kind"], "Тодорхойлоогүй")})
    return out

def _visible(con, rid, u):
    r, items = workflow.load(con, rid)
    if not workflow.can_view(con, r, u):
        raise HTTPException(404, "Хүсэлт олдсонгүй")
    return r, items

@app.get("/api/requests/{rid}")
def get_request(rid: int, u=User):
    with db.conn() as con:
        r, items = _visible(con, rid, u)
        act = workflow.can_act(con, r, u)
        names = con.execute("""SELECT d.name AS department, q.full_name AS requester FROM departments d, users q
                               WHERE d.id=%s AND q.id=%s""", (r["department_id"], r["requester_id"])).fetchone()
        # Ашиг сонирхлын (private) анхааруулгыг зөвхөн хяналтын эрхтэй хүмүүст харуулна
        reviewer = u["id"] != r["requester_id"] and ("proc" in u["roles"] or r["stage"] not in ("manager", "draft"))
        stored = bank.status(con, rid)
        if stored:      # дууссан: шийдвэр гарах үеийн шалгалт (сангийн хуулбар), дахин тооцохгүй
            alerts = con.execute("SELECT snapshot->'checks' AS c FROM decisions WHERE request_id=%s", (rid,)).fetchone()["c"]
        else:
            alerts = rules.check(con, r, items) if r["stage"] != "cancelled" else []
        kind = rules.effective_kind(con, r, items)
        return r | names | {
            "items": items, "total": rules.total(items), "can_act": act,
            "alerts": [a for a in alerts if reviewer or not a.get("private")],
            "ai": special.assess(con, r, items)["ai"] | {"save": None} if kind == "special" and act and not stored else None, "ai_review": None,
            "effective_kind": kind, "kind_label": kinds.LABELS[kind], "suggestion": rules.suggestion(con, r, items),
            "condition_label": kinds.CONDITIONS.get(r["condition_no"]), "offers": kinds.score_offers(kind, r["offers"]),
            "draft_justification": rules.justification(con, r, items) if not r["justification"] else "", "decision": stored,
            "approvers": con.execute("""SELECT x.step,x.approved_at,q.full_name FROM request_approvers x
                JOIN users q ON q.id=x.user_id WHERE x.request_id=%s ORDER BY x.step""", (rid,)).fetchall(),
            "files": con.execute("""SELECT id,kind,filename FROM attachments WHERE request_id=%s AND is_current
                                    ORDER BY kind""", (rid,)).fetchall(),
            "history": con.execute("""SELECT a.at, a.stage, a.action, a.note, a.total, x.full_name AS who
                 FROM actions a JOIN users x ON x.id=a.user_id WHERE a.request_id=%s ORDER BY a.id""", (rid,)).fetchall(),
        }

def _save_items(con, rid, items):
    con.execute("DELETE FROM request_items WHERE request_id=%s", (rid,))
    for n, i in enumerate(items, 1):
        con.execute("INSERT INTO request_items (request_id,line,name,spec,unit,qty,price) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (rid, n, i.name, i.spec, i.unit, i.qty, i.price))

@app.post("/api/requests", status_code=201)
def create(body: Form, u=User):
    if not u["department_id"]:
        raise HTTPException(400, "Таны нэгж бүртгэгдээгүй байна")
    _admin_only(body, u)
    with db.conn() as con:
        n = con.execute("SELECT nextval('request_no_seq') AS n").fetchone()["n"]
        data = form_values(body)
        rid = con.execute(f"""INSERT INTO requests (no, requester_id, department_id, {",".join(FIELDS)})
            VALUES (%(no)s, %(u)s, %(d)s, {",".join(f"%({f})s" for f in FIELDS)}) RETURNING id""",
            data | {"no": f"ХАХ-{date.today().year}-{n:05d}", "u": u["id"], "d": u["department_id"]}).fetchone()["id"]
        _save_items(con, rid, body.items)
    return {"id": rid}

@app.put("/api/requests/{rid}")
def update(rid: int, body: Form, u=User):
    _admin_only(body, u)
    with db.conn() as con:
        r, _ = workflow.load(con, rid, lock=True)
        if r["requester_id"] != u["id"] or r["stage"] not in workflow.EDITABLE:
            raise HTTPException(403, "Засах боломжгүй")
        con.execute(f"""UPDATE requests SET {",".join(f"{f}=%({f})s" for f in FIELDS)}, version=version+1,
                        updated_at=now() WHERE id=%(id)s""", form_values(body) | {"id": rid})
        _save_items(con, rid, body.items)
    return {"id": rid}

MAGIC = ((b"%PDF-", "application/pdf"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))

@app.post("/api/requests/{rid}/files/{kind}", status_code=201)
def upload(rid: int, kind: Literal["quote", "invoice", "evidence", "offer", "committee", "report"], file: UploadFile, u=User):
    data = file.file.read(config.MAX_UPLOAD + 1)
    if len(data) > config.MAX_UPLOAD:
        raise HTTPException(413, "Файл хэт том байна")
    ctype = next((t for sig, t in MAGIC if data.startswith(sig)), None)
    if not ctype and kind in ("quote", "offer") and data.startswith(b"PK\x03\x04") and (file.filename or "").lower().endswith(".xlsx"):
        ctype = special.XLSX          # үнийн санал Excel-ээр ирж болно
    if not ctype:
        raise HTTPException(400, "PDF, PNG, JPEG файл хавсаргана (үнийн санал Excel .xlsx байж болно)")
    with db.conn() as con:
        r, _ = workflow.load(con, rid, lock=True)
        if r["requester_id"] != u["id"] or r["stage"] not in workflow.EDITABLE:
            raise HTTPException(403, "Файл хавсаргах боломжгүй")
        if kind not in kinds.MULTI:
            con.execute("UPDATE attachments SET is_current=FALSE WHERE request_id=%s AND kind=%s", (rid, kind))
        con.execute("""INSERT INTO attachments (request_id,kind,filename,content_type,sha256,data,uploaded_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""", (rid, kind, Path(file.filename or kind).name[:200], ctype,
                                               hashlib.sha256(data).hexdigest(), data, u["id"]))
    return {"ok": True}

@app.delete("/api/requests/{rid}/files/{fid}")
def remove_file(rid: int, fid: int, u=User):
    """Хавсралтыг хүсэлтээс хасна (мөр нь түүхэнд үлдэнэ)."""
    with db.conn() as con:
        r, _ = workflow.load(con, rid, lock=True)
        if r["requester_id"] != u["id"] or r["stage"] not in workflow.EDITABLE:
            raise HTTPException(403, "Файл хасах боломжгүй")
        con.execute("UPDATE attachments SET is_current=FALSE WHERE id=%s AND request_id=%s", (fid, rid))
    return {"ok": True}

def _download(data, name, ctype):
    return Response(data, media_type=ctype,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

@app.get("/api/files/{fid}")
def download(fid: int, u=User):
    with db.conn() as con:
        f = con.execute("SELECT * FROM attachments WHERE id=%s", (fid,)).fetchone()
        if not f:
            raise HTTPException(404, "Файл олдсонгүй")
        _visible(con, f["request_id"], u)
    return _download(bytes(f["data"]), f["filename"], f["content_type"])

@app.get("/api/requests/{rid}/sheet.xlsx")
def sheet(rid: int, u=User):
    with db.conn() as con:
        r, _ = _visible(con, rid, u)
        saved = con.execute("SELECT sheet FROM decisions WHERE request_id=%s", (rid,)).fetchone()
        no, data = (r["no"], bytes(saved["sheet"])) if saved else export.sheet(con, rid)     # дууссан бол сангийн хуулбар
    return _download(data, f"{no}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@app.post("/api/requests/{rid}/submit")
def submit(rid: int, bg: BackgroundTasks, u=User):
    with db.conn() as con:
        workflow.submit(con, rid, u)
    bg.add_task(notify, rid)
    return {"ok": True}

@app.post("/api/requests/{rid}/decision")
def decision(rid: int, body: Decision, bg: BackgroundTasks, u=User):
    with db.conn() as con:
        workflow.decide(con, rid, u, body)
    bg.add_task(notify, rid)
    return {"ok": True}

@app.post("/api/requests/{rid}/ai")
def ai_second_look(rid: int, u=User):
    """Тусгай нөхцөл: дүрэм шийдээгүй асуултыг Claude-аар баримтаас хайлгана. Хүсэлт үүсгэгч (засах үед) эсвэл ээлжийн ХА."""
    with db.conn() as con:
        r, items = _visible(con, rid, u)
        if not workflow.can_act(con, r, u) or r["stage"] not in (*workflow.EDITABLE, "proc1", "proc2"):
            raise HTTPException(403, "Энэ шатанд AI шалгалт ажиллуулах эрхгүй")
        if rules.effective_kind(con, r, items) != "special":
            raise HTTPException(400, "AI хоёр дахь шалгалт зөвхөн тусгай нөхцөлд хийгдэнэ")
        try:
            return {"questions": special.run_ai(con, r, items)}
        except Exception as e:
            if type(e).__name__ != "AIUnavailable":
                raise
            raise HTTPException(503, f"AI шалгалт ажилласангүй: {e} Дүрмийн дүгнэлт хэвээр.")

app.include_router(setup.router)
app.include_router(bank.router)          # /api/decisions   Шийдвэрийн сан
app.include_router(tender.router)        # /api/tender/...  (admin)
app.include_router(sc.router)            # /api/sc/...      (Тусгай нөхцөл / COSMOS)
app.include_router(dashboards.router)    # /api/portal, /api/dash, /api/admin
app.include_router(claude.router)        # /api/admin/claude — Claude API-ийн ганц түлхүүр (admin)
app.include_router(mcp_bridge.router)    # /api/mcp/...     MCP Platform Integration

@app.get("/direct/")
@app.get("/direct/index.html")
def old_direct():
    return RedirectResponse("/")        # хуучин холбоос: хөтөч #r-12 хэсгийг хэвээр дамжуулна

@app.get("/")
def home(request: Request):
    if setup.is_local(request):
        users = setup.user_count()
        if users is None or (users == 0 and config.AUTH_MODE == "local"):
            return RedirectResponse("/setup.html")
    return FileResponse(Path(__file__).parent / "static" / "index.html")

app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
