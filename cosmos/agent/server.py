"""Local web interface for the special-conditions agent.

    py server.py            # then open http://127.0.0.1:8765

Stdlib + pypdf only. Upload the case files (task sheet, quote, evidence) in any
order: the server works out which is which. One button runs the same run_agent()
as run.py end to end and streams every step to the page. At each checkpoint the
run waits for the person in the page to choose (POST /api/runs/<id>/answer); a case
with red issues offers only "switch method" or "send back", never approval.
One run at a time.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from cosmos_sc import agent as agent_mod  # noqa: E402
from cosmos_sc.models import to_dict  # noqa: E402

UI = os.path.join(HERE, "ui", "index.html")
OUT = os.path.join(HERE, "out")
CASES = os.path.join(OUT, "cases")
PREFIX = {"task": "task_", "quote": "sanal_", "evidence": "evidence_"}
EVIDENCE_WORDS = ("certif", "distributor", "authoriz", "authoris", "dealer", "exclusive",
                  "албан бичиг", "гэрчилгээ", "эрх олгох", "гэрээ")

RUN_LOCK = threading.Lock()
RUNS: dict[str, "Session"] = {}
CURRENT: "Session | None" = None


# ---------------------------------------------------------------- run session

CHECKPOINT_TIMEOUT = 30 * 60   # seconds; no answer -> sent back, never approved


class Session:
    def __init__(self):
        self.id = uuid.uuid4().hex[:10]
        self.events: list[dict] = []
        self.state = "running"          # running | waiting | done | error
        self.result: dict | None = None
        self.error = ""
        self.lock = threading.Lock()
        self.pending: dict | None = None    # the open checkpoint: {"id", "allowed"}
        self.answer: dict | None = None
        self.answered = threading.Event()

    def push(self, event: dict):
        with self.lock:
            self.events.append(event)

    def ask(self, event: dict, allowed: list[str], timeout: float, note_required: tuple = ()) -> dict | None:
        """Publish a checkpoint and wait for the person's answer (None on timeout).
        note_required = choices that need a written text (a judgement, a reason to return)."""
        with self.lock:
            self.pending = {"id": event["id"], "allowed": allowed, "note_required": tuple(note_required)}
            self.answer = None
            self.answered.clear()
            self.state = "waiting"
        self.push(event)
        got = self.answered.wait(timeout)
        with self.lock:
            self.pending = None
            self.state = "running"
            return self.answer if got else None

    def give(self, checkpoint_id: str, choice: str, justification: str | None) -> str:
        """Record an answer; returns an error message or ''."""
        with self.lock:
            if not self.pending or self.pending["id"] != checkpoint_id:
                return "Энэ шалгах цэг хаагдсан байна."
            if choice not in self.pending["allowed"]:
                return "Энэ сонголтыг хийх боломжгүй: шийдэх зүйл үлдсэн байна."
            if choice in self.pending.get("note_required", ()) and not (justification or "").strip():
                return "Тайлбараа бичнэ үү: энэ сонголтод бичгээр үндэслэл шаардлагатай."
            self.answer = {"choice": choice, "justification": justification}
        self.answered.set()
        return ""


class WebRun(agent_mod.AgentRun):
    """AgentRun that also hands each logged step to the browser."""
    last: "WebRun | None" = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        WebRun.last = self

    def log(self, *args, **kwargs):
        step = super().log(*args, **kwargs)
        if CURRENT is not None:
            CURRENT.push({"type": "step", "step": to_dict(step)})
        return step


def web_ask_human(title, decision, cond, findings, justification, auto_approve, recommend_switch=False,
                  blockers=None, judgement=None):
    """Show the checkpoint in the page and wait for the person's choice. With a judgement
    the person must write an assessment to approve; it is returned as the text."""
    allowed, default = agent_mod.checkpoint_options(blockers, recommend_switch, bool(judgement))
    s = CURRENT
    if s is None:  # not a web run: fall back to the safe default
        return ("4" if judgement else default), justification, True
    fallback = (cond.fallback_method if cond else None) or "Харьцуулалт"
    labels = dict(agent_mod.CHOICE_LABEL, **{"3": f"{fallback} руу шилжүүлэх"})
    if judgement:
        labels["1"] = agent_mod.JUDGEMENT_LABEL
    event = {
        "type": "checkpoint", "kind": "checkpoint", "id": uuid.uuid4().hex[:8], "title": title,
        "options": [{"choice": c, "label": labels[c]} for c in allowed], "default": default,
        "blockers": list(blockers or []), "recommend_switch": recommend_switch,
        "justification": justification or "",
        "judgement": judgement["prompt"] if judgement else None,
        "suggestion": (judgement or {}).get("suggestion"),
        "condition": (f"{cond.condition_no}. {cond.condition_name}" if cond and cond.condition_no else None),
        "confidence": cond.confidence if cond else None,
        "amount": decision.amount_incl_vat if decision else None,
        "supplier": decision.quote.supplier if decision else None,
        "review": agent_mod.build_review(WebRun.last) if WebRun.last else None,
    }
    answer = s.ask(event, allowed, CHECKPOINT_TIMEOUT, note_required=("1",) if judgement else ())
    if answer is None:  # nobody answered: send back, never approve
        s.push({"type": "checkpoint_closed", "id": event["id"], "choice": "4", "timeout": True})
        return ("4" if "4" in allowed else default), justification, True
    s.push({"type": "checkpoint_closed", "id": event["id"], "choice": answer["choice"]})
    text = (answer.get("justification") or "").strip()
    if judgement and answer["choice"] == "1":
        return "1", text, False
    return answer["choice"], (text if answer["choice"] == "2" and text else justification), False


def web_ask_approver(step, total, approver, decision, auto_approve):
    """One signer of the e-approval route as a step in the page: Батлах / Буцаах (+ comment).
    In this prototype every signer answers in the same page; in production each gets a link."""
    s = CURRENT
    if s is None:
        return "4", "Веб ажиллагаа алга", True
    event = {
        "type": "checkpoint", "kind": "approval", "id": uuid.uuid4().hex[:8],
        "title": f"Цахим батлалт {step}/{total} — {approver.role}",
        "role": approver.role, "name": approver.name, "action": approver.action,
        "options": [{"choice": "1", "label": "Батлах"}, {"choice": "4", "label": "Буцаах"}], "default": "1",
        "blockers": [], "recommend_switch": False, "justification": "", "judgement": None,
        "condition": (f"{decision.condition.condition_no}. {decision.condition.condition_name}"
                      if decision.condition and decision.condition.condition_no else None),
        "confidence": decision.condition.confidence if decision.condition else None,
        "amount": decision.amount_incl_vat, "supplier": decision.quote.supplier,
        "trail": list(decision.approvals),
        "sheet": os.path.relpath(os.path.join(OUT, f"Тусгай_нөхцөл_шийдвэр_{decision.decision_date.isoformat()}.xlsx"), HERE),
    }
    answer = s.ask(event, ["1", "4"], CHECKPOINT_TIMEOUT, note_required=("4",))
    if answer is None:
        s.push({"type": "checkpoint_closed", "id": event["id"], "choice": "4", "timeout": True})
        return "4", "30 минутад хариу ирээгүй", True
    s.push({"type": "checkpoint_closed", "id": event["id"], "choice": answer["choice"]})
    return answer["choice"], (answer.get("justification") or "").strip(), False


def run_in_thread(s: Session, case_dir: str, today: date):
    global CURRENT
    try:
        CURRENT = s
        WebRun.last = None
        agent_mod.AgentRun = WebRun
        agent_mod.ask_human = web_ask_human
        agent_mod.ask_approver = web_ask_approver
        s.result = agent_mod.run_agent(case_dir, OUT, today, auto_approve=False)
        s.state = "done"
        s.push({"type": "done", "result": s.result})
    except Exception as exc:  # noqa: BLE001 — shown in the page
        s.error = f"{type(exc).__name__}: {exc}"
        s.state = "error"
        s.push({"type": "error", "message": s.error})
    finally:
        CURRENT = None
        RUN_LOCK.release()


def today() -> date:
    """Decision date: COSMOS_TODAY (YYYY-MM-DD) for a demo on fixed case files, else today."""
    value = os.environ.get("COSMOS_TODAY", "").strip()
    return date.fromisoformat(value) if value else date.today()


def _num(qs, key):
    try:
        v = (qs.get(key) or [""])[0].replace(",", "").replace(" ", "")
        return float(v) if v else None
    except ValueError:
        return None


def archive_items(qs) -> list[dict]:
    """Archive search for the page: summary fields, item lines, approval trail, files."""
    from cosmos_sc import archive
    root = os.path.join(OUT, "archive")
    items = archive.search(root, (qs.get("q") or [""])[0], (qs.get("from") or [""])[0],
                           (qs.get("to") or [""])[0], _num(qs, "min"), _num(qs, "max"))
    out = []
    for it in items:
        folder = it["folder"]
        files = [{"name": re.sub(r"^(task_|sanal_|evidence_)", "", n),
                  "path": os.path.relpath(os.path.join(folder, n), HERE)}
                 for n in it.get("files", []) if os.path.isfile(os.path.join(folder, n))]
        out.append({k: it.get(k) for k in ("number", "date", "supplier", "amount_incl_vat", "method", "unit",
                                           "purpose", "status", "lines", "approvals", "judgement",
                                           "evidence_valid_until", "discount_pct")}
                   | {"condition": (it.get("condition") or {}).get("name"), "files": files,
                      "changed": archive.verify(it)})
    return out


def history_items(qs) -> list[dict]:
    """Decision pool for the page. Approved cases carry their archive files and integrity check."""
    from cosmos_sc import history
    status = (qs.get("status") or [""])[0]
    items = history.search(OUT, (qs.get("q") or [""])[0], status)
    archived = {a["number"]: a for a in archive_items({})}
    out = []
    for it in items:
        a = archived.get(it.get("archive_number") or "")
        out.append({k: it.get(k) for k in ("key", "date", "status", "outcome", "unit", "purpose", "supplier",
                                           "manufacturer", "amount", "condition", "confidence", "method", "blockers",
                                           "checks", "judgement", "returned_by", "approvals", "archive_number",
                                           "attempts", "items", "evidence", "discount_pct")}
                   | {"files": a["files"] if a else [], "changed": a["changed"] if a else []})
    return out


# ---------------------------------------------------------------- case files

def list_case(folder: str) -> list[dict]:
    """Uploaded files in a case with the role the agent will give them."""
    if not os.path.isdir(folder):
        return []
    _, quotes, evidence = agent_mod.find_case_files(folder)
    out = []
    for role, paths in (("quote", quotes), ("evidence", evidence)):
        for p in paths:
            stored = os.path.basename(p)
            out.append({"id": stored, "name": re.sub(r"^(task_|sanal_|evidence_)", "", stored),
                        "role": role, "size": os.path.getsize(p)})
    return out


def clean_request(req: dict) -> tuple[dict | None, str]:
    """The request form, checked: (data for request.json, error message)."""
    if not isinstance(req, dict):
        return None, "Хүсэлтийн маягтыг бөглөнө үү."
    unit = " ".join(str(req.get("unit") or "").split())
    purpose = " ".join(str(req.get("purpose") or "").split())
    budgeted = req.get("budgeted")
    missing = [n for n, v in (("Захиалагч нэгж", unit), ("Захиалгын зориулалт", purpose)) if not v]
    if budgeted not in (True, False):
        missing.append("Төсөвтэй / Төсөвгүй")
    if missing:
        return None, "Маягтад бөглөөгүй: " + ", ".join(missing) + "."
    amount = req.get("budget_amount")
    if budgeted and amount not in (None, ""):
        try:
            amount = float(str(amount).replace(",", "").replace(" ", ""))
        except ValueError:
            return None, "Төсвийн дүн тоо байх ёстой."
        if amount <= 0:
            return None, "Төсвийн дүн 0-ээс их байх ёстой."
    else:
        amount = None
    items = req.get("items") or ""
    items = [x.strip() for x in (items.splitlines() if isinstance(items, str) else items) if str(x).strip()]
    return {"unit": unit[:120], "purpose": purpose[:400], "items": [str(i)[:200] for i in items[:20]],
            "budgeted": budgeted, "budget_amount": amount,
            "preparer": " ".join(str(req.get("preparer") or "").split())[:120]}, ""


def safe_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r'[<>:"/|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "file"


def pdf_text(body: bytes, pages: int = 2) -> str:
    try:
        import io
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(body))
        return " ".join((p.extract_text() or "") for p in reader.pages[:pages]).lower()
    except Exception:  # noqa: BLE001 — unreadable PDF: decide by name only
        return ""


def is_decision_sheet(filename: str, body: bytes) -> bool:
    """The old task / decision sheet (no longer uploaded: the template is built in)."""
    low = filename.lower()
    if any(k in low for k in ("даалгавар", "task", "шийдвэр", "загвар")):
        return True
    try:
        import io
        import zipfile
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            text = b"".join(z.read(n) for n in z.namelist()
                            if n.startswith("xl/worksheets/sheet") or n == "xl/sharedStrings.xml")
        return "SOLE SOURSE PROCUREMENT DECISION".encode() in text or \
               "ТУСГАЙ НӨХЦӨЛӨӨР ХУДАЛДАН АВАХ ШИЙДВЭР".encode("utf-8") in text
    except Exception:  # noqa: BLE001 — not a readable xlsx: decide by name only
        return False


def detect_role(folder: str, filename: str, body: bytes) -> str:
    """quote (price offer) or evidence (letter proving the condition)."""
    low = filename.lower()
    ext = os.path.splitext(low)[1]
    named_quote = any(k in low for k in ("sanal", "санал", "quote", "offer", "үнэ"))
    if ext == ".xlsx":
        return "quote"
    if named_quote:
        return "quote"
    if any(k in low for k in ("letter", "certif", "notloh", "нотлох", "бичиг")):
        return "evidence"
    text = pdf_text(body)
    if any(w in text for w in EVIDENCE_WORDS) and not re.search(r"үнийн санал|нийт дүн|quotation", text):
        return "evidence"
    return "quote"


def store_upload(case_id: str, filename: str, body: bytes, role: str | None = None) -> dict:
    """Store one file. role = the section it was added to (quote / evidence);
    None (drag and drop) = work it out from the name and text.
    One quote per case (a new one replaces the old); any number of evidence files.
    The decision sheet is not uploaded: the agent fills its built-in template."""
    folder = os.path.join(CASES, case_id)
    os.makedirs(folder, exist_ok=True)
    name = safe_name(filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in (".pdf", ".xlsx"):
        raise ValueError(f"{name}: зөвхөн PDF эсвэл Excel (.xlsx) файл оруулна.")
    if ext == ".xlsx" and is_decision_sheet(name, body):
        raise ValueError(f"{name}: шийдвэрийн хуудас оруулах шаардлагагүй — загвар агентад бий. "
                         "Хүсэлтийн мэдээллийг дээрх маягтад бөглөнө үү.")
    if role not in ("quote", "evidence"):
        role = detect_role(folder, name, body)
        has_quote = any(n.startswith(PREFIX["quote"]) for n in os.listdir(folder))
        if role == "quote" and has_quote and ext == ".pdf":
            role = "evidence"   # dropped files never replace the quote; a second PDF is extra evidence
    if role == "evidence" and ext != ".pdf":
        raise ValueError(f"{name}: нотлох баримтыг PDF файлаар оруулна.")
    if role == "quote":
        for old in os.listdir(folder):
            if old.startswith(PREFIX[role]):
                os.remove(os.path.join(folder, old))
    stored = PREFIX[role] + (name if role == "quote" else re.sub(r"(?i)sanal|санал|quote", "", name))
    with open(os.path.join(folder, stored), "wb") as fh:
        fh.write(body)
    return {"role": role, "id": stored}


# ---------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "COSMOS/2"

    def log_message(self, fmt, *args):  # keep the console for the agent's own lines
        pass

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def json_body(self) -> dict:
        raw = self.body()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def parts(self):
        return [unquote(p) for p in urlparse(self.path).path.strip("/").split("/") if p]

    # -- GET
    def do_GET(self):
        url = urlparse(self.path)
        parts = self.parts()
        q = parse_qs(url.query)

        if not parts:
            with open(UI, "rb") as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return

        if parts == ["api", "config"]:   # suggestions for the request form
            from cosmos_sc import inputs
            r = inputs._load_mock("reviewers.json")
            return self.send_json({"units": r.get("units", []), "budget_reviewer": r.get("budget_reviewer", ""),
                                   "procurement_reviewer": r.get("procurement_reviewer", "")})

        if parts == ["api", "health"]:
            return self.send_json({"ok": True, "busy": RUN_LOCK.locked(), "today": today().isoformat(),
                                   "demo_date": bool(os.environ.get("COSMOS_TODAY"))})

        if parts == ["api", "archive"]:   # search the archive (deck proposal 5)
            return self.send_json({"items": archive_items(q)})

        if parts == ["api", "history"]:   # the decision pool: every case, every outcome
            return self.send_json({"items": history_items(q)})

        if len(parts) == 3 and parts[:2] == ["api", "runs"]:
            s = RUNS.get(parts[2])
            if not s:
                return self.send_json({"error": "Ажиллагаа олдсонгүй."}, 404)
            since = int((q.get("since") or ["0"])[0])
            with s.lock:
                events = s.events[since:]
            return self.send_json({"state": s.state, "events": events, "next": since + len(events)})

        if parts == ["api", "file"]:
            path = os.path.abspath(os.path.join(HERE, (q.get("path") or [""])[0]))
            if not path.startswith(OUT + os.sep) or not os.path.isfile(path):
                return self.send_json({"error": "Файл олдсонгүй."}, 404)
            with open(path, "rb") as fh:
                data = fh.read()
            name = os.path.basename(path)
            ext = os.path.splitext(name)[1].lower()
            ctype = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     ".pdf": "application/pdf"}.get(ext, "application/json; charset=utf-8")
            # ?view=1 opens a PDF in the browser (the page link adds #page=N)
            mode = "inline" if (q.get("view") and ext == ".pdf") else "attachment"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition",
                             f"{mode}; filename=\"file{ext}\"; filename*=UTF-8''{quote(name)}")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_json({"error": "Олдсонгүй."}, 404)

    # -- POST
    def do_POST(self):
        parts = self.parts()

        if parts == ["api", "cases"]:
            case_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
            os.makedirs(os.path.join(CASES, case_id))
            return self.send_json({"id": case_id, "files": []})

        if len(parts) == 5 and parts[:2] == ["api", "cases"] and parts[3] == "remove":
            folder = os.path.join(CASES, safe_name(parts[2]))
            path = os.path.join(folder, safe_name(parts[4]))
            if os.path.isfile(path):
                os.remove(path)
            return self.send_json({"files": list_case(folder)})

        if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "answer":
            s = RUNS.get(parts[2])
            if not s:
                return self.send_json({"error": "Ажиллагаа олдсонгүй."}, 404)
            req = self.json_body()
            err = s.give(str(req.get("checkpoint") or ""), str(req.get("choice") or ""), req.get("justification"))
            if err:
                return self.send_json({"error": err}, 409)
            return self.send_json({"ok": True})

        if parts == ["api", "run"]:
            req = self.json_body()
            folder = os.path.join(CASES, safe_name(req.get("case") or ""))
            if not os.path.isdir(folder):
                return self.send_json({"error": "Эхлээд файлаа оруулна уу."}, 400)
            form, err = clean_request(req.get("request"))
            if err:
                return self.send_json({"error": err}, 400)
            with open(os.path.join(folder, "request.json"), "w", encoding="utf-8") as fh:
                json.dump(form, fh, ensure_ascii=False, indent=2)
            if not RUN_LOCK.acquire(blocking=False):
                return self.send_json({"error": "Өөр шалгалт явж байна. Дуусахыг хүлээгээд дахин оролдоно уу."}, 409)
            s = Session()
            RUNS[s.id] = s
            threading.Thread(target=run_in_thread, args=(s, folder, today()), daemon=True).start()
            return self.send_json({"id": s.id})

        self.send_json({"error": "Олдсонгүй."}, 404)

    # -- PUT /api/cases/<id>/files/<filename>
    def do_PUT(self):
        parts = self.parts()
        if len(parts) == 5 and parts[:2] == ["api", "cases"] and parts[3] == "files":
            case_id = safe_name(parts[2])
            role = (parse_qs(urlparse(self.path).query).get("role") or [None])[0]
            try:
                stored = store_upload(case_id, parts[4], self.body(), role)
            except ValueError as exc:
                return self.send_json({"error": str(exc)}, 400)
            return self.send_json({"added": stored, "files": list_case(os.path.join(CASES, case_id))})
        self.send_json({"error": "Олдсонгүй."}, 404)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    port = int(os.environ.get("PORT", "8765"))
    os.makedirs(CASES, exist_ok=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"COSMOS: http://127.0.0.1:{port}  (Ctrl+C зогсооно)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
