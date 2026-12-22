"""MCP Platform Integration Bridge.

Browser-аас MCP серверийн өгөгдлийг авч платформд импорт хийх гүүр.
MCP token нь зөвхөн browser fetch()-аар ажилладаг тул:
  1. Browser script MCP серверээс өгөгдлийг fetch хийнэ
  2. Энэ API-руу POST хийж платформд оруулна
  3. Платформ шинжилгээ хийж, үр дүнг буцаана
  4. Browser script үр дүнг MCP серверт upload хийнэ

Endpoints:
  POST /api/mcp/import-data     — MCP bank-core өгөгдлийг бөөнөөр оруулах
  POST /api/mcp/import-request  — Нэг худалдан авалтын хүсэлтийг оруулах
  GET  /api/mcp/data            — Оруулсан MCP өгөгдлийг харах
  POST /api/mcp/analyze/{pr_id} — Хүсэлтийг шинжилж шийдвэрийн хуудас үүсгэх
  GET  /api/mcp/results         — Шинжилгээний үр дүн
"""
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from . import claude, config, db

router = APIRouter(prefix="/api/mcp")

DATA_FILE = config.DATA_DIR / "mcp_challenge9.json"


def _load_mcp_data() -> dict:
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"purchase_requests": [], "vendors": [], "quotes": [], "fx_rates": [],
                "authority_matrix": [], "past_decisions": [], "documents": [], "knowledge": []}


def _save_mcp_data(data: dict):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


class MCPImport(BaseModel):
    model_config = ConfigDict(extra="allow")
    purchase_requests: list[dict] = []
    vendors: list[dict] = []
    quotes: list[dict] = []
    fx_rates: list[dict] = []
    authority_matrix: list[dict] = []
    past_decisions: list[dict] = []
    documents: list[dict] = []
    knowledge: list[dict] = []


@router.post("/import-data")
def import_data(body: MCPImport):
    data = _load_mcp_data()
    if body.purchase_requests:
        data["purchase_requests"] = body.purchase_requests
    if body.vendors:
        data["vendors"] = body.vendors
    if body.quotes:
        data["quotes"] = body.quotes
    if body.fx_rates:
        data["fx_rates"] = body.fx_rates
    if body.authority_matrix:
        data["authority_matrix"] = body.authority_matrix
    if body.past_decisions:
        data["past_decisions"] = body.past_decisions
    if body.documents:
        data["documents"] = body.documents
    if body.knowledge:
        data["knowledge"] = body.knowledge
    _save_mcp_data(data)
    return {
        "ok": True,
        "counts": {k: len(v) for k, v in data.items()},
        "message": "MCP өгөгдөл амжилттай импорт хийгдлээ"
    }


@router.get("/data")
def get_data():
    data = _load_mcp_data()
    return {"ok": True, "counts": {k: len(v) for k, v in data.items()}, "data": data}


@router.get("/purchase-requests")
def list_purchase_requests():
    data = _load_mcp_data()
    return data.get("purchase_requests", [])


@router.get("/purchase-requests/{pr_id}")
def get_purchase_request(pr_id: str):
    data = _load_mcp_data()
    for pr in data.get("purchase_requests", []):
        if pr.get("request_id") == pr_id or pr.get("id") == pr_id:
            quotes = [q for q in data.get("quotes", []) if q.get("request_id") == pr_id]
            vendors = []
            for q in quotes:
                vid = q.get("vendor_id")
                for v in data.get("vendors", []):
                    if v.get("vendor_id") == vid and v not in vendors:
                        vendors.append(v)
            authority = data.get("authority_matrix", [])
            past = data.get("past_decisions", [])
            return {"request": pr, "quotes": quotes, "vendors": vendors,
                    "authority_matrix": authority, "past_decisions": past}
    raise HTTPException(404, f"Хүсэлт олдсонгүй: {pr_id}")


@router.post("/analyze/{pr_id}")
def analyze_request(pr_id: str):
    data = _load_mcp_data()
    pr = None
    for r in data.get("purchase_requests", []):
        if r.get("request_id") == pr_id or r.get("id") == pr_id:
            pr = r
            break
    if not pr:
        raise HTTPException(404, f"Хүсэлт олдсонгүй: {pr_id}")

    quotes = [q for q in data.get("quotes", []) if q.get("request_id") == pr_id]
    vendors = {v.get("vendor_id"): v for v in data.get("vendors", [])}
    authority = data.get("authority_matrix", [])
    past = data.get("past_decisions", [])
    fx = data.get("fx_rates", [])
    knowledge = data.get("knowledge", [])

    prompt = _build_analysis_prompt(pr, quotes, vendors, authority, past, fx, knowledge)

    try:
        client = claude.client()
    except Exception:
        return {"ok": False, "error": "Claude API түлхүүр тохируулаагүй. Админ самбараас оруулна уу."}

    try:
        resp = client.messages.create(
            model=config.TENDER_MODEL,
            max_tokens=8192,
            system=ANALYSIS_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
        text = next((b.text for b in resp.content if b.type == "text"), "").strip()
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()
        result = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            result = json.loads(text[start:end])
        else:
            return {"ok": False, "error": "Claude хариу JSON биш байна", "raw": text[:2000]}
    except Exception as e:
        return {"ok": False, "error": str(e)}

    results_dir = config.DATA_DIR / "mcp_results"
    results_dir.mkdir(parents=True, exist_ok=True)
    result_file = results_dir / f"{pr_id}.json"
    result_file.write_text(json.dumps({"request": pr, "quotes": quotes, "analysis": result,
                                        "analyzed_at": datetime.now().isoformat()},
                                       ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {"ok": True, "request_id": pr_id, "analysis": result}


@router.get("/results")
def list_results():
    results_dir = config.DATA_DIR / "mcp_results"
    if not results_dir.exists():
        return []
    out = []
    for p in sorted(results_dir.glob("*.json"), reverse=True):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


@router.get("/results/{pr_id}")
def get_result(pr_id: str):
    p = config.DATA_DIR / "mcp_results" / f"{pr_id}.json"
    if not p.exists():
        raise HTTPException(404, "Шинжилгээний үр дүн олдсонгүй")
    return json.loads(p.read_text(encoding="utf-8"))


ANALYSIS_SYSTEM = """Та М Банкны худалдан авалтын шинжээч AI агент юм.
Худалдан авалтын хүсэлтийг бүх талаас нь шинжилж, шийдвэрийн хуудас бөглөнө.

Дараах зүйлсийг шалгана:
1. Үнийн саналуудыг харьцуулах (үнэ, нөхцөл, хугацаа, чанар)
2. Нийлүүлэгчийн мэдээллийг шалгах (бүртгэл, туршлага, blacklist)
3. Батлах эрхийн матрицтай тулгах
4. Өмнөх ижил шийдвэрүүдтэй харьцуулах
5. Журам, бодлогын шаардлагыг шалгах
6. Валютын ханшийг тооцох (шаардлагатай бол)

Монгол хэлээр, тодорхой, бодитой хариулна.
Зөвхөн хүссэн JSON форматаар хариулна."""


def _build_analysis_prompt(pr, quotes, vendors, authority, past, fx, knowledge):
    parts = [f"## ХУДАЛДАН АВАЛТЫН ХҮСЭЛТ\n{json.dumps(pr, ensure_ascii=False, indent=2, default=str)}"]

    if quotes:
        parts.append(f"\n## ҮНИЙН САНАЛУУД ({len(quotes)} ширхэг)")
        for i, q in enumerate(quotes, 1):
            vendor_info = vendors.get(q.get("vendor_id"), {})
            parts.append(f"\n### Санал #{i}: {q.get('vendor_name', q.get('vendor_id', 'Тодорхойгүй'))}")
            parts.append(json.dumps(q, ensure_ascii=False, indent=2, default=str))
            if vendor_info:
                parts.append(f"Нийлүүлэгчийн мэдээлэл: {json.dumps(vendor_info, ensure_ascii=False, default=str)}")

    if authority:
        parts.append(f"\n## БАТЛАХ ЭРХИЙН МАТРИЦ\n{json.dumps(authority, ensure_ascii=False, indent=2, default=str)}")

    if past:
        parts.append(f"\n## ӨМНӨХ ИЖИЛ ШИЙДВЭРҮҮД ({len(past)} ширхэг)")
        for d in past[:5]:
            parts.append(json.dumps(d, ensure_ascii=False, default=str))

    if fx:
        parts.append(f"\n## ВАЛЮТЫН ХАНШ ({len(fx)} мөр, сүүлийн 5)")
        for r in fx[-5:]:
            parts.append(json.dumps(r, ensure_ascii=False, default=str))

    if knowledge:
        parts.append(f"\n## ЖУРАМ, БОДЛОГО ({len(knowledge)} хэсэг)")
        for k in knowledge[:3]:
            parts.append(f"- {k.get('title', '')}: {str(k.get('content', ''))[:500]}")

    parts.append("""
## ДААЛГАВАР
Дээрх мэдээллийг ашиглан дараах JSON форматаар шийдвэрийн хуудас бөглөнө:

{
  "request_id": "<хүсэлтийн дугаар>",
  "request_summary": "<хүсэлтийн товч тайлбар>",
  "procurement_method": "direct|comparison|special|tender",
  "procurement_method_reason": "<арга сонгосон шалтгаан>",
  "total_amount": <нийт дүн MNT>,
  "currency": "MNT",
  "recommended_vendor": "<санал болгох нийлүүлэгч>",
  "recommendation_reason": "<сонголтын үндэслэл>",
  "quote_comparison": [
    {
      "vendor_name": "<нэр>",
      "total_price": <үнэ>,
      "currency": "<валют>",
      "price_mnt": <MNT дүн>,
      "delivery_days": <хоног>,
      "warranty": "<баталгаа>",
      "technical_score": <0-100>,
      "price_score": <0-100>,
      "overall_score": <0-100>,
      "strengths": ["<давуу тал>"],
      "weaknesses": ["<сул тал>"],
      "compliant": true|false,
      "disqualification_reason": "<шалтгаан, байвал>"
    }
  ],
  "authority_check": {
    "required_level": "<шаардагдах түвшин>",
    "approver": "<батлагч>",
    "within_limit": true|false
  },
  "risk_assessment": {
    "level": "low|medium|high",
    "factors": ["<эрсдэлийн хүчин зүйл>"]
  },
  "policy_compliance": {
    "compliant": true|false,
    "violations": ["<зөрчил>"],
    "warnings": ["<анхааруулга>"]
  },
  "past_decision_reference": {
    "similar_found": true|false,
    "references": ["<ижил шийдвэрийн лавлагаа>"]
  },
  "decision": "approve|reject|need_info",
  "decision_reason": "<шийдвэрийн үндэслэл>",
  "conditions": ["<нөхцөл, байвал>"],
  "missing_fields": ["<дутуу талбар>"],
  "action_items": ["<хийх зүйл>"]
}""")
    return "\n".join(parts)
