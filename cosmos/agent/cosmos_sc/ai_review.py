"""AI second look at the parts the rules could not settle (hybrid run).

The rules run first. select_questions() then picks only what the rules were unsure
about and that reading the documents can answer:

  match           a requested item the rules found no quote line for
  same_company    the letter names a company the rules could not tie to the supplier
  manufacturer    unclear whether the letter's issuer is the manufacturer
  schedule        a quoted product the rules could not place (or only loosely) in the
                  letter's product list
  exclusivity     condition 2 with a non-exclusive letter: does the letter say the
                  supplier is the only one, or that others exist?

Policy questions (extra lines the unit did not order, expired dates, budget, approval
rights) are never sent: a person decides those. All questions go in ONE request
with only the documents they need, so a clean case makes no API call at all.

apply_answers() turns the answers into facts for the rules (an alias, a confirmed
item match, a schedule category, the exclusive flag) and the agent re-runs the rules.
The AI never sets the condition or the confidence itself. Any fact that would make
the case stronger must quote the document word for word, and the quote is checked
against the document text before it is used.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from .models import Evidence, Quote, Request
from . import rules

MODEL = os.environ.get("COSMOS_AI_MODEL", "claude-opus-5-5")
DOC_CHARS = 6000          # per document sent to the model

SYSTEM = (
    "You review flagged parts of a bank procurement case (special-conditions purchase, "
    "M Bank, Mongolia). Answer every question only from the documents in the message. "
    "For each question return: id; verdict yes / no / unclear; line (the quote line "
    "number when the question asks for one, else 0); quote (text copied exactly, "
    "character for character, from one of the documents that supports the verdict; "
    "empty if there is none); note (one short sentence in Mongolian). If the documents "
    "do not say it, answer unclear. Do not guess and do not use outside knowledge."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["yes", "no", "unclear"]},
                    "line": {"type": "integer"},
                    "quote": {"type": "string"},
                    "note": {"type": "string"},
                },
                "required": ["id", "verdict", "line", "quote", "note"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["answers"],
    "additionalProperties": False,
}


@dataclass
class Question:
    id: str
    kind: str                 # match | same_company | manufacturer | schedule | exclusivity
    text: str                 # the question as sent
    docs: list[str]           # document ids the answer must come from
    target: dict = field(default_factory=dict)


@dataclass
class Review:
    questions: list[Question]
    answers: dict             # id -> answer dict
    changes: list[str]        # facts handed to the rules
    notes: list[str]          # answers that add a gap for a person (no / unclear / rejected)
    usage: dict = field(default_factory=dict)


class AIUnavailable(Exception):
    """No SDK, no credentials, turned off, refused or the call failed."""


# ---------------------------------------------------------------- documents

def _norm(text: str) -> str:
    text = (text or "").lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return " ".join(text.split())


def evidence_text(ev: Evidence) -> str:
    try:
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(ev.source_file).pages)
    except Exception:  # noqa: BLE001 — unreadable file: fall back to what the parser kept
        return "\n".join([ev.issuer, ev.beneficiary, ev.territory, *ev.product_categories, *ev.key_quotes])


def quote_text(request: Request, quote: Quote) -> str:
    rows = [f"Захиалгын зориулалт: {request.purpose}",
            f"Захиалсан зүйлс: {'; '.join(request.requested_items)}",
            f"Нийлүүлэгч: {quote.supplier} ({', '.join(quote.supplier_aliases)})",
            "Үнийн саналын мөрүүд:"]
    for l in quote.lines:
        spec = " ".join(l.spec.split())
        rows.append(f"  {l.no}. {l.name} | {spec} | {l.qty:g} {l.unit}")
    return "\n".join(rows)


# ---------------------------------------------------------------- 1. select

def select_questions(request: Request, quote: Quote, evidence: list[Evidence], cond) -> list[Question]:
    qs: list[Question] = []

    def add(kind, text, docs, **target):
        qs.append(Question(f"q{len(qs) + 1}", kind, text, docs, target))

    matches, _ = rules.match_items(request, quote)
    for item in request.requested_items:
        if item not in matches:
            add("match", f"The unit asked for \"{item}\". Which quote line number delivers it? "
                         f"Answer yes with that line, or no if no line does.", ["Q"], item=item)

    for i, ev in enumerate(evidence):
        if ev.kind not in ("distributor_letter", "exclusivity"):
            continue
        doc = f"E{i + 1}"
        if ev.beneficiary and not rules._same_company(ev.beneficiary, quote):
            add("same_company", f"Is \"{ev.beneficiary}\" named in {doc} the same company as the "
                                f"supplier \"{quote.supplier}\" that sent the quote?", [doc, "Q"],
                ev=i, name=ev.beneficiary)
        if not ev.issuer_is_manufacturer:
            add("manufacturer", f"Does {doc} show that its issuer \"{ev.issuer}\" is the manufacturer "
                                f"of the brand, or the manufacturer's own company?", [doc], ev=i)
        for line, category, level, is_main in rules.schedule_status(ev, request, quote):
            if level in ("missing", "likely") and (is_main or level == "likely"):
                add("schedule", f"Is quote line {line.no} \"{line.name}\" covered by the product "
                                f"schedule of {doc}? If yes, quote the schedule category.", [doc, "Q"],
                    ev=i, line=line.name)
        if cond is not None and cond.condition_no == 2 and not ev.exclusive:
            add("exclusivity", f"Does {doc} say that {ev.beneficiary or 'the supplier'} is the only "
                               f"(exclusive or sole) authorised supplier in the territory, or that only a "
                               f"limited, named set of suppliers is authorised? Answer yes if so, no if it "
                               f"says other suppliers may also sell the products.", [doc], ev=i)
    return qs


def build_prompt(questions: list[Question], request: Request, quote: Quote, evidence: list[Evidence]) -> tuple[str, dict]:
    """User message and the full text of every document sent (for quote checking)."""
    needed = {d for q in questions for d in q.docs}
    docs = {}
    if "Q" in needed:
        docs["Q"] = quote_text(request, quote)
    for i, ev in enumerate(evidence):
        if f"E{i + 1}" in needed:
            docs[f"E{i + 1}"] = evidence_text(ev)[:DOC_CHARS]
    parts = [f'<document id="{k}">\n{v}\n</document>' for k, v in docs.items()]
    parts.append("Questions:\n" + "\n".join(f"{q.id}: {q.text}" for q in questions))
    return "\n\n".join(parts), docs


# ---------------------------------------------------------------- 2. ask

def ai_enabled() -> bool:
    return os.environ.get("COSMOS_AI", "1") != "0"


# ---- where the answers can come from, in this order:
#   1. an answer file in the queue (written by a reviewer, e.g. Claude in a Claude Code session)
#   2. the Anthropic API (ANTHROPIC_API_KEY or `ant auth login`)
#   3. the Claude Code command line (`claude -p`), if it is signed in
# If none answers, the question is written to the queue and the rules' result stands.

# A host application (the procurement platform) can supply its own client and say where its key is set.
CLIENT_FACTORY = None                                   # () -> anthropic client; None: the SDK finds the key itself
KEY_HINT = "ant auth login, эсвэл ANTHROPIC_API_KEY"

QUEUE_DIR = os.environ.get("COSMOS_AI_QUEUE") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out", "ai_queue")


def queue_key(system: str, prompt: str) -> str:
    """Same documents and questions -> same key, whatever the case folder."""
    import hashlib
    return hashlib.sha256((system + "\n\n" + prompt).encode("utf-8")).hexdigest()[:16]


def _queued_answer(key: str):
    path = os.path.join(QUEUE_DIR, f"{key}.answer.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig") as fh:   # -sig: files saved by Notepad / PowerShell carry a BOM
        data = json.load(fh)
    by = data.get("by") or "queue"
    return data["answers"], {"model": f"{by} (ai_queue/{key})", "input_tokens": 0, "output_tokens": 0}


def _enqueue(key: str, system: str, prompt: str) -> str:
    """Write the question for a reviewer; returns the file path."""
    from datetime import datetime
    os.makedirs(QUEUE_DIR, exist_ok=True)
    path = os.path.join(QUEUE_DIR, f"{key}.question.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"key": key, "created": datetime.now().isoformat(timespec="seconds"),
                   "schema": SCHEMA, "system": system, "prompt": prompt,
                   "answer_file": f"{key}.answer.json"}, fh, ensure_ascii=False, indent=2)
    return path


def find_claude_cli() -> str | None:
    """`claude` on PATH, COSMOS_CLAUDE_CLI, or the newest copy shipped with the Claude desktop app."""
    import glob
    import shutil
    exe = os.environ.get("COSMOS_CLAUDE_CLI") or shutil.which("claude")
    if exe:
        return exe
    appdata = os.environ.get("APPDATA", "")
    found = glob.glob(os.path.join(appdata, "Claude", "claude-code", "*", "*", "claude.exe"))
    return max(found, key=os.path.getmtime) if found else None


def call_claude_cli(system: str, prompt: str) -> tuple[list[dict], dict]:
    """Ask through the Claude Code command line (print mode, no tools, one turn)."""
    import subprocess
    exe = find_claude_cli()
    if not exe:
        raise AIUnavailable("Claude Code CLI олдсонгүй.")
    message = (f"{system}\n\nReturn only a JSON object matching this schema, nothing else:\n"
               f"{json.dumps(SCHEMA)}\n\n{prompt}")
    try:
        proc = subprocess.run([exe, "-p", "--output-format", "json", "--max-turns", "1"],
                              input=message, capture_output=True, text=True, encoding="utf-8", timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AIUnavailable(f"Claude Code CLI ажиллахгүй байна ({type(exc).__name__}).") from exc
    try:
        out = json.loads(proc.stdout)
    except ValueError as exc:
        raise AIUnavailable("Claude Code CLI-ийн хариу JSON биш.") from exc
    if out.get("is_error"):
        reason = out.get("api_error") or out.get("result") or "алдаа"
        if reason == "no_credential" or "login" in str(out.get("result", "")).lower():
            raise AIUnavailable("Claude Code CLI нэвтрээгүй (claude.exe → /login).")
        raise AIUnavailable(f"Claude Code CLI: {reason}")
    text = out.get("result") or ""
    start, end = text.find("{"), text.rfind("}")
    try:
        answers = json.loads(text[start:end + 1])["answers"]
    except (ValueError, KeyError) as exc:
        raise AIUnavailable("Claude Code CLI-ийн хариуг уншиж чадсангүй.") from exc
    usage = (out.get("usage") or {})
    return answers, {"model": "claude-code-cli", "input_tokens": usage.get("input_tokens", 0),
                     "output_tokens": usage.get("output_tokens", 0)}


def ask_model(system: str, prompt: str) -> tuple[list[dict], dict]:
    """Queue answer -> API -> Claude Code CLI -> queue the question. Raises AIUnavailable."""
    if not ai_enabled():
        raise AIUnavailable("COSMOS_AI=0: AI шалгалт унтраалттай.")
    key = queue_key(system, prompt)
    cached = _queued_answer(key)
    if cached:
        return cached
    reasons = []
    for backend in (call_claude, call_claude_cli):
        try:
            return backend(system, prompt)
        except AIUnavailable as exc:
            reasons.append(str(exc))
    _enqueue(key, system, prompt)
    raise AIUnavailable(f"{reasons[0]} Асуултыг ai_queue/{key} руу хүлээлгэв — хариулт ирвэл дараагийн "
                        f"ажиллагаа ашиглана.")


def call_claude(system: str, prompt: str) -> tuple[list[dict], dict]:
    """One request with a JSON-schema answer. Returns (answers, usage)."""
    if not ai_enabled():
        raise AIUnavailable("COSMOS_AI=0: AI шалгалт унтраалттай.")
    try:
        import anthropic
    except ImportError as exc:
        raise AIUnavailable("anthropic сан суугаагүй (py -m pip install anthropic).") from exc

    no_key = f"API түлхүүр алга эсвэл буруу ({KEY_HINT})."
    try:
        client = CLIENT_FACTORY() if CLIENT_FACTORY else anthropic.Anthropic()
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=8000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError as exc:
        raise AIUnavailable(no_key) from exc
    except TypeError as exc:  # the SDK found no credentials at all
        if "authentication" not in str(exc).lower():
            raise
        raise AIUnavailable(no_key) from exc
    except anthropic.RateLimitError as exc:
        raise AIUnavailable("API хязгаарт хүрсэн, дараа дахин оролдоно уу.") from exc
    except anthropic.APIStatusError as exc:
        raise AIUnavailable(f"API алдаа {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise AIUnavailable("API-тай холбогдож чадсангүй.") from exc

    if resp.stop_reason == "refusal":
        raise AIUnavailable("Загвар хариулахаас татгалзсан.")
    if resp.stop_reason == "max_tokens":
        raise AIUnavailable("Хариулт таслагдсан (max_tokens).")
    text = next((b.text for b in resp.content if b.type == "text"), "")
    usage = {"model": resp.model, "input_tokens": resp.usage.input_tokens,
             "output_tokens": resp.usage.output_tokens}
    try:
        return json.loads(text)["answers"], usage
    except (ValueError, KeyError) as exc:
        raise AIUnavailable("AI хариулт JSON биш байна.") from exc


# ---------------------------------------------------------------- 3. merge

def _verified(answer: dict, docs: dict, doc_ids: list[str]) -> bool:
    q = _norm(answer.get("quote", ""))
    return len(q) >= 8 and any(q in _norm(docs.get(d, "")) for d in doc_ids)


def apply_answers(questions: list[Question], answers: list[dict], docs: dict,
                  request: Request, quote: Quote, evidence: list[Evidence]) -> tuple[dict, list[str], list[str]]:
    """Write the usable answers into request / quote / evidence. Returns (by_id, changes, notes)."""
    by_id = {a.get("id"): a for a in answers}
    changes, notes = [], []
    line_nos = {l.no for l in quote.lines}

    for q in questions:
        a = by_id.get(q.id)
        if not a:
            notes.append(f"AI {q.id}-д хариулсангүй: {q.text}")
            continue
        verdict, said = a.get("verdict"), (a.get("note") or "").strip()
        ok_quote = _verified(a, docs, q.docs)
        cite = f" «{a['quote'].strip()}»" if a.get("quote") and ok_quote else ""

        if q.kind == "match":
            if verdict == "yes" and a.get("line") in line_nos:
                request.confirmed_matches[q.target["item"]] = a["line"]
                changes.append(f"\"{q.target['item']}\" = үнийн саналын {a['line']}-р мөр. {said}")
            else:
                notes.append(f"AI: \"{q.target['item']}\" үнийн саналд олдсонгүй. {said}")

        elif q.kind == "same_company":
            if verdict == "yes":
                quote.supplier_aliases.append(q.target["name"])
                changes.append(f"{q.target['name']} = {quote.supplier}. {said}")
            else:
                notes.append(f"AI: {q.target['name']} нь {quote.supplier} мөн эсэх тодорхойгүй. {said}")

        elif q.kind == "manufacturer":
            if verdict == "yes" and ok_quote:
                evidence[q.target["ev"]].issuer_is_manufacturer = True
                changes.append(f"Илгээгч үйлдвэрлэгч мөн.{cite}")
            else:
                notes.append(f"AI: илгээгч үйлдвэрлэгч эсэхийг баталгаажуулсангүй. {said}")

        elif q.kind == "schedule":
            category = _category_from(a.get("quote", ""), evidence[q.target["ev"]])
            if verdict == "yes" and ok_quote and category:
                evidence[q.target["ev"]].confirmed_products[q.target["line"]] = category
                changes.append(f"{q.target['line']} → \"{category}\".")
            else:
                notes.append(f"AI: {q.target['line']} албан бичгийн жагсаалтад багтах эсэх тодорхойгүй. {said}")

        elif q.kind == "exclusivity":
            ev = evidence[q.target["ev"]]
            if verdict == "yes" and ok_quote:
                ev.exclusive = True
                ev.key_quotes.append(a["quote"].strip())
                changes.append(f"Албан бичигт цорын ганц/хязгаарлагдмал гэж заасан.{cite}")
            elif verdict == "no" and ok_quote:
                notes.append(f"AI: албан бичигт бусад эрх бүхий борлуулагч байж болно гэж шууд заасан{cite}. "
                             "Харьцуулалт хийх боломжтой (3.6).")
            else:
                notes.append(f"AI: онцгой эрх эсвэл борлуулагчийн тоо хязгаарлагдмал гэдгийг "
                             f"албан бичгээс олсонгүй. {said}")

        if verdict == "yes" and q.kind in ("manufacturer", "schedule", "exclusivity") and not ok_quote:
            notes.append(f"AI {q.id}: эх баримтад олдохгүй ишлэл өгсөн тул ашиглаагүй.")

    return by_id, changes, notes


def _category_from(quoted: str, ev: Evidence) -> str:
    """The schedule category the quote points to (must be one of the parsed categories)."""
    qn = _norm(quoted)
    return next((c for c in ev.product_categories if _norm(c) and (_norm(c) in qn or qn in _norm(c))), "")


def review(request: Request, quote: Quote, evidence: list[Evidence], cond, call=ask_model) -> Review | None:
    """Run the AI pass. None when the rules left nothing for it. Raises AIUnavailable."""
    questions = select_questions(request, quote, evidence, cond)
    if not questions:
        return None
    prompt, docs = build_prompt(questions, request, quote, evidence)
    answers, usage = call(SYSTEM, prompt)
    by_id, changes, notes = apply_answers(questions, answers, docs, request, quote, evidence)
    return Review(questions, by_id, changes, notes, usage)


def summary(r: Review) -> str:
    kinds = {}
    for q in r.questions:
        kinds[q.kind] = kinds.get(q.kind, 0) + 1
    asked = ", ".join(f"{k} {n}" for k, n in kinds.items())
    tok = ""
    if r.usage and r.usage.get("input_tokens"):
        tok = f"; {r.usage.get('input_tokens', 0)}+{r.usage.get('output_tokens', 0)} токен"
    elif r.usage and r.usage.get("model"):
        tok = f"; хариулсан: {r.usage['model'].split(' (')[0]}"
    return f"{len(r.questions)} асуулт ({asked}): {len(r.changes)} баталгаажсан, {len(r.notes)} хүнд үлдсэн{tok}"
