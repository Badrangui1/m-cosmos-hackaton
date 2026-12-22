"""Тусгай нөхцөлийн агент (COSMOS) — нэгдсэн платформын API: /api/sc/...

Анхны cosmos/agent/server.py нь нэвтрэлтгүй stdlib HTTP сервер байсан. Энд түүний функцуудыг
(Session, run_in_thread, store_upload, archive_items, history_items ...) өөрчлөхгүйгээр дуудаж,
дээр нь нэгдсэн нэвтрэлт, эрх, үүргийн хуваарилалтыг нэмнэ:

  * Хэрэг нээх, файл оруулах, ажиллуулах: нэгжтэй нэвтэрсэн хэрэглэгч (хэргийг эхлүүлсэн хүн л засна)
  * ШАЛГАХ ЦЭГ 1 (Бэлтгэсэн ажилтан): зөвхөн ажиллагааг эхлүүлсэн хүн
  * ШАЛГАХ ЦЭГ 2 (ХА мэргэжилтэн): proc эрхтэй, эхлүүлсэн хүнээс өөр хүн
  * Цахим батлалт: санхүүгийн мөр → fin, бусад мөр → approver; эхлүүлсэн болон ЦЭГ 2-ыг шийдсэн хүн батлахгүй
  * Архив, шийдвэрийн сан: proc, fin, approver, admin
  * AI шалгалт: «Харьцуулалт → Тохиргоо» хэсгийн ганц Claude API түлхүүр (app/claude.py); Claude Code CLI-г ашиглахгүй
Хариулт бүрт хэн, хэзээ гэдгийг ажиллагааны үйл явдалд тэмдэглэнэ.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from . import auth, claude, config, roles

router = APIRouter(prefix="/api/sc")
User = Depends(auth.current_user)
REVIEW = ("proc", "fin", "approver", "admin")

_mod = None
META: dict[str, dict] = {}          # run_id -> {"starter", "case", "cp2_by", "answers": [...]}
_meta_lock = threading.Lock()


def cosmos():
    """cosmos/agent/server.py-г 'cosmos_server' нэрээр нэг удаа ачаална."""
    global _mod
    if _mod is None:
        path = config.COSMOS_DIR / "server.py"
        if not path.exists():
            raise HTTPException(503, f"COSMOS агент олдсонгүй: {config.COSMOS_DIR}")
        spec = importlib.util.spec_from_file_location("cosmos_server", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["cosmos_server"] = mod
        spec.loader.exec_module(mod)
        _use_platform_key()
        _mod = mod
    return _mod


def _use_platform_key():
    """COSMOS-ийн AI шалгалт платформын ганц Claude API түлхүүрийг ашиглана (app/claude.py).

    Анхных нь: ai_queue-ийн хариу → SDK-ийн өөрийн түлхүүр (ANTHROPIC_API_KEY, `ant auth login`) → Claude Code CLI
    (компьютерт нэвтэрсэн хүний хувийн бүртгэл) → асуултыг ai_queue руу бичнэ.
    Платформд: зөвхөн «Харьцуулалт → Тохиргоо» хэсгийн түлхүүр. Тохируулаагүй бол AI-г алгасаж, дүрмийн дүгнэлт
    хэвээр үлдэнэ. Claude Code CLI-г хэзээ ч ашиглахгүй."""
    from cosmos_sc import ai_review
    if getattr(ai_review, "_platform_key", False):
        return
    original = ai_review.ask_model

    def client():
        try:
            return claude.client()
        except claude.NotConfigured as exc:
            raise ai_review.AIUnavailable(claude.MISSING) from exc

    def no_cli(system, prompt):
        raise ai_review.AIUnavailable("Платформд Claude Code CLI ашиглахгүй.")

    def ask_model(system, prompt):
        if ai_review.ai_enabled() and not claude.configured():
            raise ai_review.AIUnavailable(claude.MISSING)
        return original(system, prompt)

    ai_review.CLIENT_FACTORY = client
    ai_review.KEY_HINT = "Харьцуулалт → Тохиргоо"
    ai_review.call_claude_cli = no_cli
    ai_review.ask_model = ask_model
    ai_review._platform_key = True


def _owner_file(case_id: str) -> str:
    return os.path.join(cosmos().CASES, case_id, "owner.json")


def _case_owner(case_id: str):
    try:
        with open(_owner_file(case_id), encoding="utf-8") as fh:
            return json.load(fh).get("user_id")
    except (OSError, ValueError):
        return None


def _own_case(case_id: str, u) -> str:
    c = cosmos()
    case_id = c.safe_name(case_id)
    if not os.path.isdir(os.path.join(c.CASES, case_id)):
        raise HTTPException(404, "Хэрэг олдсонгүй")
    if _case_owner(case_id) != u["id"]:
        raise HTTPException(403, "Энэ хэргийг өөр хүн нээсэн")
    return case_id


def _need_department(u):
    if not u["department_id"]:
        raise HTTPException(400, "Таны нэгж бүртгэгдээгүй байна")


# ---------------------------------------------------------------- read-only

@router.get("/health")
def health(u=User):
    c = cosmos()
    return {"ok": True, "busy": c.RUN_LOCK.locked(), "today": c.today().isoformat(),
            "demo_date": bool(os.environ.get("COSMOS_TODAY"))}


@router.get("/config")
def cfg(u=User):
    cosmos()                      # эхлээд ачаална: cosmos_sc нь агентын хавтсаас sys.path-д ордог
    from cosmos_sc import inputs
    r = inputs._load_mock("reviewers.json")
    return {"units": r.get("units", []), "budget_reviewer": r.get("budget_reviewer", ""),
            "procurement_reviewer": r.get("procurement_reviewer", ""),
            "me": {"name": u["full_name"], "department": u["department"], "roles": list(u["roles"])}}


@router.get("/archive")
def archive(request: Request, u=Depends(roles.require(*REVIEW))):
    return {"items": cosmos().archive_items({k: [v] for k, v in request.query_params.items()})}


@router.get("/history")
def history(request: Request, u=Depends(roles.require(*REVIEW))):
    return {"items": cosmos().history_items({k: [v] for k, v in request.query_params.items()})}


@router.get("/runs/current")
def current_run(u=User):
    """Хүлээгдэж буй ажиллагаа (батлагч, ХА мэргэжилтэн өөрийн ээлжийг олох)."""
    c = cosmos()
    s = c.CURRENT
    if s is None:
        return {"id": None}
    rid = next((k for k, v in c.RUNS.items() if v is s), None)
    return {"id": rid, "state": s.state, "pending": _pending_event(s), "yours": _may_answer(rid, s, u)[0]}


@router.get("/runs/{run_id}")
def run_events(run_id: str, since: int = 0, u=User):
    c = cosmos()
    s = c.RUNS.get(run_id)
    if not s:
        raise HTTPException(404, "Ажиллагаа олдсонгүй.")
    meta = META.get(run_id, {})
    if meta.get("starter") != u["id"] and not roles.has(u, *REVIEW):
        raise HTTPException(403, "Энэ ажиллагааг харах эрхгүй")
    with s.lock:
        events = s.events[since:]
    return {"state": s.state, "events": events, "next": since + len(events)}


@router.get("/file")
def file(path: str, view: str = "", u=User):
    c = cosmos()
    full = os.path.abspath(os.path.join(c.HERE, path))
    if not full.startswith(c.OUT + os.sep) or not os.path.isfile(full):
        raise HTTPException(404, "Файл олдсонгүй.")
    rel = os.path.relpath(full, c.OUT).split(os.sep)
    if rel[0] == "cases" and len(rel) > 2:
        ok = _case_owner(rel[1]) == u["id"] or roles.has(u, *REVIEW)
    elif len(rel) == 1:
        # out/ дээрх бөглөсөн хуудас, agent_run.json: агент сүүлийн ажиллагааныхаар дарж бичдэг тул
        # зөвхөн хамгийн сүүлийн ажиллагааг эхлүүлсэн хүн (эсвэл хянагч) татна
        last = list(META.values())[-1] if META else {}
        ok = roles.has(u, *REVIEW) or last.get("starter") == u["id"]
    else:   # архив, шийдвэрийн сан
        ok = roles.has(u, *REVIEW)
    if not ok:
        raise HTTPException(403, "Энэ файлыг харах эрхгүй")
    with open(full, "rb") as fh:
        data = fh.read()
    name = os.path.basename(full)
    ext = os.path.splitext(name)[1].lower()
    ctype = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
             ".pdf": "application/pdf"}.get(ext, "application/json; charset=utf-8")
    mode = "inline" if (view and ext == ".pdf") else "attachment"
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": f"{mode}; filename=\"file{ext}\"; filename*=UTF-8''{quote(name)}"})


# ---------------------------------------------------------------- cases

@router.post("/cases")
def new_case(u=User):
    _need_department(u)
    c = cosmos()
    case_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    os.makedirs(os.path.join(c.CASES, case_id))
    with open(_owner_file(case_id), "w", encoding="utf-8") as fh:
        json.dump({"user_id": u["id"], "name": u["full_name"], "at": datetime.now().isoformat(timespec="seconds")},
                  fh, ensure_ascii=False)
    return {"id": case_id, "files": []}


@router.put("/cases/{case_id}/files/{filename}")
async def upload(case_id: str, filename: str, request: Request, role: str | None = None, u=User):
    case_id = _own_case(case_id, u)
    body = await request.body()
    if len(body) > config.MAX_UPLOAD:
        raise HTTPException(413, "Файл хэт том байна")
    c = cosmos()
    try:
        stored = c.store_upload(case_id, filename, body, role)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"added": stored, "files": c.list_case(os.path.join(c.CASES, case_id))}


@router.post("/cases/{case_id}/remove/{name}")
def remove(case_id: str, name: str, u=User):
    case_id = _own_case(case_id, u)
    c = cosmos()
    folder = os.path.join(c.CASES, case_id)
    target = c.safe_name(name)
    if target not in ("owner.json", "request.json"):
        path = os.path.join(folder, target)
        if os.path.isfile(path):
            os.remove(path)
    return {"files": c.list_case(folder)}


@router.post("/run")
async def run(request: Request, u=User):
    _need_department(u)
    c = cosmos()
    req = await request.json()
    case_id = _own_case(req.get("case") or "", u)
    folder = os.path.join(c.CASES, case_id)
    form, err = c.clean_request(req.get("request"))
    if err:
        raise HTTPException(400, err)
    form["preparer"] = form.get("preparer") or u["full_name"]
    with open(os.path.join(folder, "request.json"), "w", encoding="utf-8") as fh:
        json.dump(form, fh, ensure_ascii=False, indent=2)
    if not c.RUN_LOCK.acquire(blocking=False):
        raise HTTPException(409, "Өөр шалгалт явж байна. Дуусахыг хүлээгээд дахин оролдоно уу.")
    s = c.Session()
    c.RUNS[s.id] = s
    with _meta_lock:
        META[s.id] = {"starter": u["id"], "starter_name": u["full_name"], "case": case_id, "cp2_by": None, "answers": []}
    threading.Thread(target=c.run_in_thread, args=(s, folder, c.today()), daemon=True).start()
    return {"id": s.id}


# ---------------------------------------------------------------- checkpoints

def _pending_event(s):
    with s.lock:
        if not s.pending:
            return None
        pid = s.pending["id"]
        ev = next((e for e in reversed(s.events) if e.get("id") == pid and e.get("type") == "checkpoint"), None)
    return ev and {k: ev.get(k) for k in ("id", "kind", "title", "role", "name")}


def _may_answer(run_id, s, u) -> tuple[bool, str]:
    """(эрхтэй эсэх, татгалзсан шалтгаан)."""
    ev = _pending_event(s) if s else None
    meta = META.get(run_id or "", {})
    if not ev:
        return False, "Энэ шалгах цэг хаагдсан байна."
    me, starter = u["id"], meta.get("starter")
    title = ev.get("title") or ""
    if ev.get("kind") == "checkpoint" and "ЦЭГ 1" in title:
        return (me == starter, "ШАЛГАХ ЦЭГ 1-ийг хэргийг эхлүүлсэн ажилтан шийднэ.")
    if ev.get("kind") == "checkpoint":   # ЦЭГ 2 — ХА мэргэжилтэн
        if not roles.has(u, "proc"):
            return False, "ШАЛГАХ ЦЭГ 2-ыг худалдан авалтын мэргэжилтэн шийднэ."
        return (me != starter, "Өөрийн эхлүүлсэн хэргийг ХА мэргэжилтнээр хянаж болохгүй.")
    # цахим батлалт: төсөв хянагчийн мөр ("Санхүүгийн удирдлагын хэлтсийн захирал / санхүүгийн шинжээч") → fin;
    # бусад нь, үүнд "Санхүү хариуцсан захирал" (удирдлагын батлах эрх) → approver
    role = (ev.get("role") or "").lower()
    need = "fin" if ("санхүүгийн удирдлагын" in role or "санхүүгийн шинжээч" in role) else "approver"
    if not roles.has(u, need):
        return False, f"Энэ мөрийг {roles.LABELS[need]} эрхтэй хүн батална."
    if me in (starter, meta.get("cp2_by")):
        return False, "Хэрэг бэлтгэсэн эсвэл ХА-аар хянасан хүн батлах боломжгүй."
    return True, ""


@router.post("/runs/{run_id}/answer")
async def answer(run_id: str, request: Request, u=User):
    c = cosmos()
    s = c.RUNS.get(run_id)
    if not s:
        raise HTTPException(404, "Ажиллагаа олдсонгүй.")
    ok, why = _may_answer(run_id, s, u)
    if not ok:
        raise HTTPException(403, why)
    ev = _pending_event(s)
    req = await request.json()
    err = s.give(str(req.get("checkpoint") or ""), str(req.get("choice") or ""), req.get("justification"))
    if err:
        raise HTTPException(409, err)
    with _meta_lock:
        meta = META.setdefault(run_id, {"answers": []})
        if ev.get("kind") == "checkpoint" and "ЦЭГ 2" in (ev.get("title") or ""):
            meta["cp2_by"] = u["id"]
        meta["answers"].append({"checkpoint": ev["id"], "title": ev.get("title"), "user_id": u["id"],
                                "by": u["full_name"], "choice": req.get("choice"),
                                "at": datetime.now().isoformat(timespec="seconds")})
    s.push({"type": "answered_by", "id": ev["id"], "by": u["full_name"], "choice": req.get("choice"),
            "at": datetime.now().isoformat(timespec="seconds")})
    return {"ok": True}
