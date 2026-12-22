"""Харьцуулалтын шинжилгээний API (анхны tender_system/app.py-аас).

Өөрчлөлт:
  * Бүх зам /api/tender/... доор, зөвхөн admin эрхтэй (анхных нь нэвтрэлтгүй байсан).
  * Дууссан шинжилгээг DATA_DIR/tender/<job_id>.json-д хадгална (баримтын текстгүй), админ самбар эндээс уншина.
    Анхных нь зөвхөн санах ойд байсан тул сервер унтрахад алга болдог байв.
  * Хадгалсан хуучин шинжилгээний Excel тайланг дахин татаж болно.
"""
import asyncio
import json
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse

from .. import claude, config, roles
from .analyzer import analyze, apply_weights
from .exporter import generate
from .extractor import extract_zip

router = APIRouter(prefix="/api/tender")
Admin = Depends(roles.require("admin"))

jobs: dict[str, dict] = {}          # явагдаж буй (баримтын тексттэй) ажлууд
JOB_ID = re.compile(r"^[0-9a-f-]{36}$")


def store_dir():
    d = config.DATA_DIR / "tender"
    d.mkdir(parents=True, exist_ok=True)
    return d


def summary(job_id: str, job: dict) -> dict:
    """Дискэнд хадгалах хэлбэр: баримтын текстгүй."""
    return {
        "id": job_id, "created_at": job["created_at"], "finished_at": job.get("finished_at"),
        "created_by": job["created_by"], "status": job["status"],
        "requirements": job["requirements"][:4000], "req_weights": job.get("req_weights", []),
        "budget": job.get("budget", ""), "date_start": job.get("date_start", ""), "date_end": job.get("date_end", ""),
        "companies": [{"name": c["name"], "status": c["status"], "result": c.get("result"),
                       "documents": sorted(c.get("documents", {}).keys())} for c in job["companies"]],
    }


def save(job_id: str, job: dict):
    path = store_dir() / f"{job_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(summary(job_id, job), ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def saved_jobs() -> list[dict]:
    """Хадгалсан бүх шинжилгээ, шинэ нь эхэндээ."""
    out = []
    for p in store_dir().glob("*.json"):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda j: j.get("created_at") or "", reverse=True)


def load_job(job_id: str) -> dict:
    if not JOB_ID.match(job_id):
        raise HTTPException(404, "Ажил олдсонгүй")
    if job_id in jobs:
        return jobs[job_id]
    p = store_dir() / f"{job_id}.json"
    if not p.exists():
        raise HTTPException(404, "Ажил олдсонгүй")
    return json.loads(p.read_text(encoding="utf-8-sig"))


async def _run_analysis(job_id: str) -> None:
    job = jobs[job_id]
    weights = job.get("req_weights", [])
    for i, company in enumerate(job["companies"]):
        company["status"] = "analyzing"
        try:
            result = await asyncio.to_thread(analyze, job["requirements"], company["name"], company["documents"])
            if weights:
                result = apply_weights(result, weights)
            company["result"] = result
            company["status"] = "done"
        except Exception as e:
            err = str(e)
            if isinstance(e, claude.NotConfigured):
                msg = claude.MISSING
            elif "credit balance is too low" in err:
                msg = "API кредит дууссан байна. Claude Console → Billing хэсэгт кредит нэмнэ үү."
            elif "authentication_error" in err or "invalid x-api-key" in err:
                msg = claude.INVALID
            elif "anthropic-workspace-id" in err:
                msg = claude.workspace_problem()
            elif "rate_limit" in err.lower():
                msg = "API хязгаар хэтэрлээ. Хэсэг хугацаанд хүлээгээд дахин оролдоно уу."
            else:
                msg = f"Шинжилгээ амжилтгүй: {err[:300]}"
            company["result"] = {"supplier_name": company["name"], "overall_score": 0, "requirements": [],
                                 "critical_issues": [msg], "summary": msg, "_error": True}
            company["status"] = "error"
        job["progress"] = i + 1
    job["status"] = "done"
    job["finished_at"] = datetime.now().isoformat(timespec="seconds")
    save(job_id, job)


@router.post("/analyze")
async def start_analysis(
    background_tasks: BackgroundTasks,
    requirements: str = Form(...),
    company_names: list[str] = Form(...),
    zip_files: list[UploadFile] = File(...),
    budget: str = Form(""),
    date_start: str = Form(""),
    date_end: str = Form(""),
    req_weights: str = Form("[]"),
    u=Admin,
):
    if not claude.configured():
        raise HTTPException(400, claude.MISSING)
    if len(company_names) != len(zip_files):
        raise HTTPException(400, "Байгууллагын тоо болон файлын тоо таарахгүй байна")
    companies = []
    for name, zf in zip(company_names, zip_files):
        raw = await zf.read(config.MAX_UPLOAD * 5 + 1)
        if len(raw) > config.MAX_UPLOAD * 5:
            raise HTTPException(413, f"{zf.filename}: ZIP файл хэт том байна")
        companies.append({"name": name.strip(), "documents": extract_zip(raw), "status": "pending", "result": None})
    try:
        weights = [int(w) for w in json.loads(req_weights)]
    except Exception:
        weights = []
    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "status": "running", "requirements": requirements, "req_weights": weights, "budget": budget,
        "date_start": date_start, "date_end": date_end, "companies": companies, "progress": 0,
        "total": len(companies), "created_at": datetime.now().isoformat(timespec="seconds"),
        "created_by": u["full_name"],
    }
    background_tasks.add_task(_run_analysis, job_id)
    return {"job_id": job_id}


@router.get("/progress/{job_id}")
async def get_progress(job_id: str, u=Admin):
    load_job(job_id)

    async def _stream():
        while True:
            job = jobs.get(job_id) or load_job(job_id)
            payload = {
                "status": job.get("status"), "progress": job.get("progress", len(job.get("companies", []))),
                "total": job.get("total", len(job.get("companies", []))),
                "companies": [{"name": c["name"], "status": c["status"], "result": c.get("result")}
                              for c in job.get("companies", [])],
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            if job.get("status") == "done":
                break
            await asyncio.sleep(1)

    return StreamingResponse(_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/reanalyze")
async def reanalyze(job_id: str = Form(...), company_name: str = Form(...), edited_sections: str = Form(...), u=Admin):
    if not claude.configured():
        raise HTTPException(400, claude.MISSING)
    if job_id not in jobs:
        raise HTTPException(404, "Ажил олдсонгүй (сервер дахин ассан бол баримтыг дахин оруулна уу)")
    job = jobs[job_id]
    company = next((c for c in job["companies"] if c["name"] == company_name), None)
    if not company:
        raise HTTPException(404, "Байгууллага олдсонгүй")
    edits: dict[int, str] = {int(k): v for k, v in json.loads(edited_sections).items()}
    company["status"] = "analyzing"
    result = await asyncio.to_thread(analyze, job["requirements"], company_name, company["documents"], edits)
    if job.get("req_weights"):
        result = apply_weights(result, job["req_weights"])
    company["result"] = result
    company["status"] = "done"
    if job.get("status") == "done":
        save(job_id, job)
    return result


@router.get("/export/{job_id}")
async def export_excel(job_id: str, u=Admin):
    job = load_job(job_id)
    if job.get("status") != "done":
        raise HTTPException(400, "Шинжилгээ дуусаагүй байна")
    xlsx_bytes = await asyncio.to_thread(generate, job)
    return Response(content=xlsx_bytes, headers={
        "Content-Disposition": f'attachment; filename="tender_report_{job_id[:8]}.xlsx"',
        "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})


@router.get("/jobs")
def list_jobs(u=Admin):
    return saved_jobs()
