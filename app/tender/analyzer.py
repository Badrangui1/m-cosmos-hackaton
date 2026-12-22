"""Claude API ашиглан харьцуулалтын шаардлага vs баримт бичгийг харьцуулах"""
import os
import json
import anthropic

from .. import claude


def get_client() -> anthropic.Anthropic:
    # Нэгдсэн платформ: Харьцуулалт → Тохиргоо хэсэгт хадгалсан ганц түлхүүр (app/claude.py).
    # Анхных нь өөр төслийн ~/duudlaga/... .env-ээс уншдаг байсан. Тохируулаагүй бол claude.NotConfigured.
    return claude.client()


SYSTEM = """Та М Банкны худалдан авалтын харьцуулалтын мэргэжилтэн юм.
Нийлүүлэгчийн ирүүлсэн баримт бичгийг харьцуулалтын шаардлагатай тулгаж,
тус бүрийн шаардлагыг хэр хангаж байгааг үнэлнэ.
Шаардлага бүрийн ард [Жин: X%] гэсэн тэмдэглэл байна — энэ нь тухайн шаардлагын
ач холбогдлын хувь юм. score-г тооцохдоо баримт бичгийн агуулгад тулгуурлана.
Монгол хэлээр, тодорхой, бодитой хариулна.
Зөвхөн хүссэн JSON форматаар хариулна. Өөр текст нэмэхгүй."""


def _build_prompt(requirements: str, supplier: str, docs: dict[str, str], edits: dict[int, str] | None = None) -> str:
    # Баримт бичгийн текст (token хязгаар: ~50K тэмдэгт)
    doc_parts = []
    total = 0
    for fname, content in docs.items():
        chunk = f"\n\n--- {fname} ---\n{content}"
        if total + len(chunk) > 50_000:
            doc_parts.append(f"\n\n--- {fname} --- [Хэт урт, хасагдсан]")
            break
        doc_parts.append(chunk)
        total += len(chunk)

    if edits:
        doc_parts.append("\n\n--- НЭМЭЛТ ЗАСВАР (хэрэглэгч оруулсан) ---")
        for req_id, text in edits.items():
            doc_parts.append(f"\nШаардлага #{req_id}: {text}")

    docs_text = "".join(doc_parts) if doc_parts else "[Баримт бичиг ирүүлээгүй]"

    return f"""## ХАРЬЦУУЛАЛТЫН ШААРДЛАГА:
{requirements}

## НИЙЛҮҮЛЭГЧ: {supplier}
## БАРИМТ БИЧГҮҮД:
{docs_text}

## ДААЛГАВАР:
Дээрх шаардлагуудыг тус бүрт нь задалж, нийлүүлэгчийн ирүүлсэн баримт бичгийн дагуу
хэр хангаж байгааг үнэлнэ.

Дараах JSON форматаар хариул (өөр текст бүү нэм):
{{
  "supplier_name": "{supplier}",
  "overall_score": <0-100 нийт хувь>,
  "price_total": <нийт гэрээний үнийн дүн ₮-өөр, тоогоор, олдоогүй бол null>,
  "requirements": [
    {{
      "id": <дугаар>,
      "text": "<шаардлагын текст>",
      "status": "fully_met" | "partially_met" | "not_met",
      "score": <0-100>,
      "evidence": "<баримт бичгийн нотлох зүйл, байгаа бол>",
      "issues": "<дутуу буюу асуудалтай зүйл, байгаа бол>",
      "can_edit": true
    }}
  ],
  "critical_issues": ["<чухал асуудал>"],
  "summary": "<2 өгүүлбэрт нийт үнэлгээ>"
}}"""


def apply_weights(result: dict, weights: list[int]) -> dict:
    """Шаардлагын жингүүдийг ашиглан overall_score-г дахин тооцоолно."""
    reqs = result.get("requirements", [])
    if not reqs or not weights:
        return result

    total_weight = sum(weights[i] for i in range(min(len(reqs), len(weights))))
    if total_weight == 0:
        return result

    weighted = sum(
        reqs[i]["score"] * weights[i]
        for i in range(min(len(reqs), len(weights)))
    )
    result["overall_score"] = round(weighted / total_weight)
    return result


def analyze(requirements: str, supplier: str, docs: dict[str, str], edits: dict[int, str] | None = None) -> dict:
    """Нийлүүлэгчийн баримт бичгийг харьцуулалтын шаардлагатай тулгаж үнэл."""
    client = get_client()
    prompt = _build_prompt(requirements, supplier, docs, edits)

    resp = client.messages.create(
        model=os.getenv("TENDER_MODEL", "claude-opus-4-6"),
        max_tokens=4096,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )

    # Эхний text блок: шинэ загварууд (жишээ нь claude-opus-5-5) үргэлж бодож, thinking блок түрүүлж ирдэг
    text = next((b.text for b in resp.content if b.type == "text"), "").strip()

    # Markdown code block-ийг арилгах
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0].strip()
    elif "```" in text:
        text = text.split("```")[1].split("```")[0].strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # JSON засах оролдлого
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(text[start:end])
        raise
