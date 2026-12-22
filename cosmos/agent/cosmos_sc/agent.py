"""Orchestrator for the special-conditions (Тусгай нөхцөл) procurement agent (Part C).

run_agent() calls the tools of Part A (inputs) and Part B (rules) in a fixed order,
logs every call as a StepLog (the "Agent Run"), stops at two human checkpoints,
simulates the approval route and archives the result.

Every tool call is wrapped: if a tool raises, the error becomes a "flag" step
and the run continues where that makes sense.
"""
from __future__ import annotations

import glob
import json
import os
import sys
from datetime import date, datetime

from .models import Decision, Finding, StepLog, to_dict

AGENT_NAME = "cosmos-special-conditions"
RANK = {"ok": 0, "human": 0, "ask": 1, "flag": 2}
TAG = {"ok": "ЗӨВ", "ask": "АСУУХ", "flag": "АНХААР", "human": "ХҮН"}
COLOR = {"ok": "\033[32m", "ask": "\033[33m", "flag": "\033[31m", "human": "\033[36m"}
CONF_MN = {"high": "өндөр", "medium": "дунд", "low": "бага"}


# ---------------------------------------------------------------- console

def setup_console() -> bool:
    """UTF-8 output on Windows; returns True if ANSI colours can be used."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    use_color = hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    if use_color and os.name == "nt":
        os.system("")  # enables ANSI escape handling in the classic Windows console
    return use_color


def worst(findings: list[Finding]) -> str:
    if not findings:
        return "ok"
    return max((f.severity for f in findings), key=lambda s: RANK[s])


def short(text, limit=140) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template", "tusgai_shiidver.xlsx")


def find_case_files(case_dir: str) -> tuple[str | None, list[str], list[str]]:
    """(request source, quote files, evidence files) found in the case folder.

    The request comes from request.json (the web form) or, for older cases, a task xlsx.
    None when there is neither. The decision sheet is always filled from TEMPLATE."""
    def is_quote(path):
        name = os.path.basename(path).lower()
        return any(k in name for k in ("sanal", "санал", "quote"))

    xlsx = sorted(p for p in glob.glob(os.path.join(case_dir, "*.xlsx"))
                  if not os.path.basename(p).startswith("~$"))
    pdfs = sorted(glob.glob(os.path.join(case_dir, "*.pdf")))
    def is_evidence(path):
        return os.path.basename(path).lower().startswith("evidence_")

    quotes = [p for p in pdfs + xlsx if is_quote(p) and not is_evidence(p)]
    # a file the web page stored as task_ wins; otherwise any xlsx that is not a quote
    tasks = sorted((p for p in xlsx if not is_quote(p) and not is_evidence(p)),
                   key=lambda p: not os.path.basename(p).startswith("task_"))
    evidence = [p for p in pdfs if not is_quote(p) or is_evidence(p)]
    form = os.path.join(case_dir, "request.json")
    if os.path.isfile(form):
        return form, quotes, evidence
    return (tasks[0] if tasks else None), quotes, evidence


# ---------------------------------------------------------------- run log

class AgentRun:
    """Collects StepLogs, prints one line per step, keeps all findings."""

    def __init__(self, color: bool):
        self.steps: list[StepLog] = []
        self.findings: list[Finding] = []
        self.color = color
        self.ctx: dict = {"notes": []}   # parsed request/quote/evidence/condition, for the issue cards

    def log(self, tool, input_summary, output_summary, severity, decision="", clause="", data=None, started=None):
        step = StepLog(step=len(self.steps) + 1, tool=tool, input_summary=short(input_summary),
                       output_summary=short(output_summary, 300), severity=severity, decision=decision,
                       clause=clause, started_at=started or datetime.now().isoformat(timespec="seconds"),
                       data=data or {})
        self.steps.append(step)
        tag = f"[{TAG.get(severity, severity)}]"
        if self.color:
            tag = f"{COLOR.get(severity, '')}{tag}\033[0m"
        line = f"{step.step:>2}. {tag:<8} {tool}: {short(output_summary, 110)}"
        if clause:
            line += f"  (журам {clause})"
        print(line)
        return step

    def log_findings(self, tool, input_summary, findings: list[Finding], started, decision=""):
        self.findings.extend(findings)
        bad = [f for f in findings if f.severity != "ok"] or findings
        text = " / ".join(f.message for f in bad) if bad else "OK"
        clause = ", ".join(sorted({f.clause for f in bad if f.clause}))
        data = {"findings": [to_dict(f) for f in findings]}
        return self.log(tool, input_summary, text, worst(findings), decision, clause, data, started)

    def call(self, tool, input_summary, fn, *args):
        """Run one tool. On exception: log a flag step, return (False, None)."""
        started = datetime.now().isoformat(timespec="seconds")
        try:
            return True, fn(*args), started
        except Exception as exc:  # noqa: BLE001 — any tool error is logged, the run goes on
            msg = f"Алдаа: {type(exc).__name__}: {exc}"
            self.findings.append(Finding(check=tool, severity="flag", message=msg))
            self.log(tool, input_summary, msg, "flag", "алгассан", started=started)
            return False, None, started

    def counts(self):
        return (sum(1 for s in self.steps if s.severity == "flag"),
                sum(1 for s in self.steps if s.severity == "ask"))


# ---------------------------------------------------------------- checkpoints

CHOICE_LABEL = {"1": "Зөвшөөрөх", "2": "Засах (үндэслэл)", "3": "Өөр арга руу шилжүүлэх",
                "4": "Буцаах — асуудлыг шийдүүлэх"}
JUDGEMENT_LABEL = "Үнэлж зөвшөөрөх (үндэслэл бичнэ)"
JUDGEMENT_PROMPT = ("3.6, 2-р нөхцөл: албан ёсны эрх бүхий борлуулагч цөөн гэж үзэж буй үндэслэлээ бичнэ үү "
                    "(жишээ нь: Монголд Canon-ий эрх бүхий 2 борлуулагч байдаг, нөгөө нь ...). "
                    "Энэ бичвэр шийдвэрийн хуудасны ТАЙЛБАР-т орно.")


def checkpoint_options(blockers: list[str] | None, recommend_switch: bool = False,
                       judgement: bool = False) -> tuple[list[str], str]:
    """(allowed choices, default). With blockers the case cannot be approved: only switch or
    send back. A judgement checkpoint approves only with a written assessment ("1")."""
    if blockers:
        return ["3", "4"], ("3" if recommend_switch else "4")
    if judgement:
        return ["1", "3", "4"], "1"
    return ["1", "2", "3", "4"], ("3" if recommend_switch else "1")


def ask_human(title: str, decision: Decision | None, cond, findings: list[Finding], justification: str,
              auto_approve: bool, recommend_switch: bool = False,
              blockers: list[str] | None = None, judgement: dict | None = None) -> tuple[str, str, bool]:
    """Ask: 1 approve, 2 edit justification, 3 switch method, 4 send back.

    The issue cards were printed just before, so this shows only the decision itself.
    With blockers (red issues) 1 and 2 are not offered: the case cannot be approved.
    judgement = {"prompt", "auto"}: approving needs a written assessment by this person;
    then the returned text is that assessment. An automatic run never invents one: without
    judgement["auto"] (run.py --judgement) it sends the case back.
    Returns (choice, text, was_automatic).
    """
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)
    if cond is not None:
        name = cond.condition_name if cond.condition_no else "тохирох нөхцөл алга"
        print(f"Нөхцөл: {cond.condition_no or '-'} — {name} (итгэл: {CONF_MN.get(cond.confidence, cond.confidence)})")
    if decision is not None:
        print(f"Дүн (НӨАТ-тэй): {decision.amount_incl_vat:,.0f}₮   Нийлүүлэгч: {decision.quote.supplier}")
    checks = len([f for f in findings if f.severity != "ok"])
    if blockers:
        print(f"БАТЛАХ БОЛОМЖГҮЙ — {len(blockers)} зүйл шийдэх шаардлагатай:")
        for b in blockers:
            print(f"   ✗ {b}")
    elif checks:
        print(f"Шалгах {checks} зүйлийг дээрх картуудаас харна уу.")
    suggestion = (judgement or {}).get("suggestion")
    if judgement:
        print("ҮНЭЛГЭЭ: " + judgement["prompt"])
        if suggestion:
            print(f"Өмнөх үнэлгээ ({suggestion['from']}): {suggestion['text']}")
    if recommend_switch and cond is not None:
        print(f"ЗӨВЛӨМЖ: тусгай нөхцөл батлагдахгүй — '{cond.fallback_method or 'Харьцуулалт'}' арга руу шилжүүлэх.")
    allowed, default = checkpoint_options(blockers, recommend_switch, bool(judgement))
    labels = dict(CHOICE_LABEL, **({"1": JUDGEMENT_LABEL} if judgement else {}))
    print("   ".join(f"[{c}] {labels[c]}" for c in allowed))

    def automatic(reason):
        if judgement and default == "1":
            if judgement.get("auto"):
                print(f"> 1 ({reason}) — үнэлгээ: {judgement['auto']}")
                return "1", judgement["auto"], True
            print(f"> 4 ({reason}) — хүний үнэлгээ шаардлагатай тул буцаав (--judgement-ээр өгч болно)")
            return "4", justification, True
        print(f"> {default} ({reason})")
        return default, justification, True

    if auto_approve:
        return automatic("auto, demo")
    if not (sys.stdin and sys.stdin.isatty()):
        return automatic("консол интерактив биш")
    try:
        while True:
            choice = input(f"Сонголт [{'/'.join(allowed)}]: ").strip()
            if choice not in allowed:
                print(f"{', '.join(allowed)}-аас сонгоно уу.")
                continue
            if choice == "1" and judgement:
                note = ""
                while not note:
                    prompt = "Үнэлгээ (заавал" + ("; '=' = өмнөх үнэлгээг ашиглах" if suggestion else "") + "): "
                    note = input(prompt).strip()
                    if note == "=" and suggestion:   # the person adopts it explicitly; never automatic
                        note = f"{suggestion['text']} (өмнөх үнэлгээ {suggestion['from']}-ийг хэвээр баталсан)"
                return "1", note, False
            if choice == "2":
                new = input("Шинэ үндэслэл (Enter = хэвээр): ").strip()
                return "2", new or justification, False
            return choice, justification, False
    except EOFError:  # e.g. stdin is NUL on Windows (reports as a TTY but has no input)
        return automatic("оролт алга")


def ask_approver(step: int, total: int, approver, decision: Decision, auto_approve: bool) -> tuple[str, str, bool]:
    """One signer of the e-approval route: "1" approve or "4" return, with a comment.
    The web server replaces this with a step in the page (Батлах / Буцаах)."""
    who = f"{approver.role}" + (f" ({approver.name})" if approver.name else "")
    print(f"\nБАТЛАЛТ {step}/{total} — {who}: {approver.action}   [1] Батлах   [4] Буцаах")
    if auto_approve or not (sys.stdin and sys.stdin.isatty()):
        print("> 1 (auto, demo)")
        return "1", "", True
    try:
        while True:
            choice = input("Сонголт [1/4]: ").strip()
            if choice in ("1", "4"):
                comment = input("Тайлбар (заавал биш): ").strip() if choice == "1" else ""
                while choice == "4" and not comment:
                    comment = input("Буцаах шалтгаан (заавал): ").strip()
                return choice, comment, False
    except EOFError:
        return "1", "", True


def approval_route(approvers) -> list:
    """Signers in the order they sign: budget check first, then proposal (3), review (2),
    approval (1). The preparer and the procurement reviewer signed at the checkpoints."""
    route = [a for a in approvers if a.sheet_row not in ("Бэлтгэсэн", "ХА хянасан")]
    return sorted(route, key=lambda a: (0 if a.sheet_row == "Төсөв хянасан" else 1, -(a.order or 0)))


def stamp(role, name, action, decision, comment="") -> dict:
    return {"role": role, "name": name or "", "action": action, "decision": decision,
            "comment": comment or "", "at": datetime.now().strftime("%Y-%m-%d %H:%M")}


# ---------------------------------------------------------------- main flow

def run_agent(case_dir: str, out_dir: str, today: date, auto_approve: bool,
              judgement: str | None = None) -> dict:
    """judgement: the procurement specialist's written assessment for an automatic run
    (run.py --judgement); used only when a checkpoint asks for one."""
    from cosmos_sc import inputs, rules        # lazy: Part A / B may be written later
    from cosmos_sc import archive as archive_mod
    from cosmos_sc.sheet import fill_sheet
    archive = archive_mod.archive

    color = setup_console()
    os.makedirs(out_dir, exist_ok=True)
    run = AgentRun(color)
    started_at = datetime.now().isoformat(timespec="seconds")
    outputs = {"sheet": None, "archive": None}
    outcome = "Дуусаагүй"
    print(f"Агент: {AGENT_NAME}   Худалдан авалт: {case_dir}   Огноо: {today.isoformat()}\n")

    request_src, quote_files, evidence_files = find_case_files(case_dir)
    template = TEMPLATE
    form = request_src if request_src and request_src.endswith(".json") else None   # the form answers
    sources = [p for p in [form, *quote_files, *evidence_files] if p]
    # same documents = same case: the archive number and the decision-pool record follow this key
    run.ctx.update(case_key=archive_mod.case_key(sources) if sources else "", out_dir=out_dir)

    # 1-3: read inputs -------------------------------------------------------
    request = None
    if request_src is None:
        run.findings.append(Finding("get_request", "flag", "Хүсэлтийн мэдээлэл (нэгж, зориулалт, төсөв) алга."))
        run.log("get_request", case_dir, "Хүсэлтийн мэдээлэл (нэгж, зориулалт, төсөв) алга.", "flag")
    else:
        ok, request, t = run.call("get_request", request_src, inputs.read_request, request_src)
        if ok:
            src = "маягт" if request_src.endswith(".json") else os.path.basename(request_src)
            budget = ("төсөвгүй" if request.budgeted is False else
                      f"{request.budget_amount:,.0f}₮" if request.budget_amount is not None else "тодорхойгүй")
            run.log("get_request", src,
                    f"Нэгж: {request.unit}; зориулалт: {request.purpose}; төсөв: {budget}",
                    "ok", started=t, data=to_dict(request))
            if not request.unit or not request.purpose:
                msg = "Хүсэлтэд " + " ба ".join(x for x, v in (("захиалагч нэгж", request.unit),
                                                             ("зориулалт", request.purpose)) if not v) + " бөглөөгүй."
                run.findings.append(Finding("get_request", "flag", msg))
                run.log("get_request", src, msg, "flag")

    quote = None
    for path in quote_files:
        ok, q, t = run.call("read_quote", path, inputs.read_quote, path)
        if ok:
            run.log("read_quote", os.path.basename(path),
                    f"{q.supplier or 'нийлүүлэгч ?'}, №{q.number or '-'}, {len(q.lines)} мөр, нийт {q.total:,.0f}₮ (НӨАТ-тэй)",
                    "ok", started=t, data=to_dict(q))
            missing = []
            if not q.supplier:
                missing.append(("Нийлүүлэгчийн нэр үнийн саналаас олдсонгүй",
                                "Нийлүүлэгчийн нэр, тамга бүхий үнийн санал авах (албан бичгийн толгойгүй файл байж болно)."))
            if not q.lines:
                missing.append(("Үнийн саналаас бараа, үнийн мөр уншигдсангүй",
                                "Бараа, тоо, нэгж үнэ бүхий хүснэгттэй үнийн санал (PDF текст эсвэл Excel) авах."))
            for title, action in missing:
                msg = f"{title}: {os.path.basename(path)}."
                run.findings.append(Finding("read_quote", "flag", msg, "3.7", {"actions": [action]}))
                run.log("read_quote", os.path.basename(path), msg, "flag", clause="3.7")
            quote = quote or q
    if not quote_files:
        run.findings.append(Finding("read_quote", "flag", "Үнийн санал олдсонгүй.", "3.7"))
        run.log("read_quote", case_dir, "Үнийн санал олдсонгүй.", "flag", clause="3.7")

    # every evidence file is read and judged on its own; classify_condition then picks the strongest
    evidence, failed = [], {}
    for path in evidence_files:
        ok, ev, t = run.call("read_evidence", path, inputs.read_evidence, path)
        if ok:
            evidence.append(ev)
            if not ev.text_chars:
                msg, sev = "Текстгүй (скан) PDF — уншиж чадсангүй, хүнээр шалгуулна.", "ask"
            elif ev.kind == "other":
                msg, sev = "Тусгай нөхцөлийн баримт гэж танигдсангүй.", "ask"
            else:
                msg, sev = f"{ev.kind}: {ev.issuer} → {ev.beneficiary}, хүчинтэй {ev.valid_until}", "ok"
            run.log("read_evidence", os.path.basename(path), msg, sev, started=t, data=to_dict(ev))
        else:
            failed[path] = run.findings[-1].message if run.findings else "алдаа"
    if not evidence_files:
        run.log("read_evidence", case_dir, "Нотлох баримт оруулаагүй.", "ask", clause="3.7")

    run.ctx.update(request=request, quote=quote, evidence=evidence, today=today,
                   evidence_files=list(evidence_files), evidence_failed=failed)
    if request is None or quote is None:
        outcome = "Зогссон: хүсэлт эсвэл үнийн санал уншигдсангүй"
        return _finish(run, case_dir, out_dir, today, started_at, None, None, outcome, outputs)

    amount = quote.total  # VAT incl.

    # 4-9: checks ------------------------------------------------------------
    ok, res, t = run.call("check_math", quote.number, rules.check_math, quote)
    if ok:
        run.log_findings("check_math", f"санал №{quote.number}", res, t)
    for tool, fn, args, inp in [
        ("check_validity", rules.check_validity, (quote, today), f"{quote.quote_date}, {quote.validity_days} хоног"),
        ("check_scope", rules.check_scope, (request, quote), ", ".join(request.requested_items)),
        ("check_budget", inputs.check_budget, (request, amount), f"{amount:,.0f}₮"),
    ]:
        ok, res, t = run.call(tool, inp, fn, *args)
        if ok:
            run.log_findings(tool, inp, [res], t)

    method = "Харьцуулалт"
    ok, res, t = run.call("method_by_amount", f"{amount:,.0f}₮", rules.method_by_amount, amount)
    if ok:
        method = res.data.get("method", method)
        run.log_findings("method_by_amount", f"{amount:,.0f}₮", [res], t, decision=f"Дүнгээр: {method}")

    category = request.requested_items[0] if request.requested_items else request.purpose
    ok, res, t = run.call("check_master_contract", f"{quote.supplier} / {category}",
                          inputs.check_master_contract, quote.supplier, category)
    if ok:
        run.log_findings("check_master_contract", f"{quote.supplier} / {category}", [res], t)

    # 10: classify -----------------------------------------------------------
    def classify(rerun=False):
        ok, cond, t = run.call("classify_condition", f"{len(evidence)} нотлох баримт",
                               rules.classify_condition, request, quote, evidence, today)
        if not ok:
            return None
        usable = cond.condition_no is not None and cond.confidence != "low"
        sev = "ok" if usable else "flag"
        msg = (f"Нөхцөл {cond.condition_no}: {cond.condition_name} (итгэл {CONF_MN.get(cond.confidence)})"
               if cond.condition_no else "Тохирох тусгай нөхцөл алга")
        if rerun:
            msg += " — AI-тай нэгтгэсний дараа"
        run.findings[:] = [f for f in run.findings if f.check != "classify_condition"]
        run.findings.append(Finding("classify_condition", sev, msg, "3.6",
                                    {"reasons": cond.reasons, "gaps": cond.gaps}))
        run.log("classify_condition", f"{len(evidence)} нотлох баримт", msg, sev,
                decision="Тусгай нөхцөл" if usable else f"Шилжүүлэх: {cond.fallback_method}",
                clause="3.6", data={**to_dict(cond), "rerun": rerun}, started=t)
        return cond

    cond = classify()

    # 10a: AI looks only at what the rules could not settle, then the rules decide again
    if cond is not None:
        cond = ai_second_look(run, request, quote, evidence, cond, today, classify)

    usable = cond is not None and cond.condition_no is not None and cond.confidence != "low"
    run.ctx.update(cond=cond, method=method)

    # 10b: condition 2 at medium = the manufacturer's official supplier, but the letter does not
    # say exclusive. 3.6 condition 2 also covers "a limited number of official authorised
    # suppliers": whether that holds is the procurement specialist's call, written down at
    # checkpoint 2 — not a blocker (3.6 still prefers comparison, so switching stays offered).
    weak = usable and cond.condition_no == 2 and cond.confidence == "medium"
    if weak:
        msg = (f"Албан ёсны эрх бүхий нийлүүлэгч нотлогдсон, онцгой эрх биш: борлуулагч цөөн эсэхийг "
               f"ХА мэргэжилтэн үнэлж, үндэслэлээ бичиж батална. Цөөн биш бол "
               f"{cond.fallback_method or method} аргаар явуулна.")
        run.findings.append(Finding("proof_gate", "ask", msg, "3.6"))
        run.log("proof_gate", f"итгэл {CONF_MN['medium']}", msg, "ask",
                decision="ХА мэргэжилтэн үнэлнэ", clause="3.6")
        cond.fallback_method = cond.fallback_method or method

    # 10c: decision pool — what happened to similar purchases before (every outcome, not only approved)
    precedent = precedents(run, request, quote, evidence, cond, today, out_dir)

    if not usable:
        blockers = gate(run, method)
        print_review(run)
        choice, _, auto = ask_human("ШАЛГАХ ЦЭГ 1 — Бэлтгэсэн ажилтан", None, cond, run.findings, "",
                                    auto_approve, recommend_switch=True, blockers=blockers)
        fallback = (cond.fallback_method if cond else None) or "Харьцуулалт"
        outcome = (f"Шилжүүлсэн: {fallback}" if choice == "3"
                   else "Буцаасан: тусгай нөхцөл тогтоогдоогүй, баримт нэмж дахин шалгуулна")
        run.log("checkpoint_1", "Бэлтгэсэн ажилтан", outcome + (" (auto, demo)" if auto else ""), "human",
                decision=f"сонголт {choice}", clause="3.6")
        return _finish(run, case_dir, out_dir, today, started_at, cond, None, outcome, outputs, method)

    # 11-15: draft the decision ----------------------------------------------
    ok, justification, t = run.call("draft_justification", f"нөхцөл {cond.condition_no}",
                                    rules.draft_justification, request, quote, evidence, cond)
    if ok:
        run.log("draft_justification", f"нөхцөл {cond.condition_no}", justification, "ok",
                clause="3.6", started=t)
    else:
        justification = ""

    lines, ex_vat, vat, incl = [], round(amount / 1.1, 2), round(amount - amount / 1.1, 2), amount
    ok, res, t = run.call("build_sheet_lines", f"{len(quote.lines)} мөр", rules.build_sheet_lines, quote)
    if ok:
        lines, ex_vat, vat, incl = res
        run.log("build_sheet_lines", f"{len(quote.lines)} мөр",
                f"{len(lines)} мөр; Дүн {ex_vat:,.2f}, НӨАТ {vat:,.2f}, Нийт {incl:,.2f}", "ok", started=t)

    # 12a: price history — "you bought this before at X₮" (deck, proposal 5)
    archive_root = os.path.join(out_dir, "archive")
    ok, hits, t = run.call("price_history", f"{len(quote.lines)} мөр", archive_mod.price_history,
                           archive_root, quote.lines, rules.discount_factor(quote), today,
                           run.ctx["case_key"])
    if ok:
        run.log_findings("price_history", f"{len(quote.lines)} мөр", [price_finding(hits)], t)
        for h in hits:
            sign = "+" if (h["change_pct"] or 0) > 0 else ""
            run.ctx["notes"].append(f"Өмнөх үнэ: {h['name']} — {h['then']:,.0f}₮ ({h['number']}, {h['date']}, "
                                    f"{h['supplier']}); одоо {h['now']:,.0f}₮ ({sign}{h['change_pct']}%).")

    ok, res, t = run.call("check_contract_required", quote.number, rules.check_contract_required, quote)
    if ok:
        run.log_findings("check_contract_required", quote.number, [res], t)

    approvers = []
    ok, res, t = run.call("lookup_approvers", f"{incl:,.0f}₮, {request.unit}",
                          inputs.lookup_approvers, incl, request.unit, "Тусгай нөхцөл", request)
    if ok:
        approvers = res
        run.log("lookup_approvers", f"{incl:,.0f}₮, {request.unit}",
                "; ".join(f"{a.order or '-'}. {a.role} ({a.action})" for a in approvers), "ok",
                started=t, data={"approvers": [to_dict(a) for a in approvers]})

    ok, res, t = run.call("check_approver_conflict", f"{len(approvers)} батлагч",
                          rules.check_approver_conflict, incl, approvers)
    if ok:
        run.log_findings("check_approver_conflict", f"{len(approvers)} батлагч", [res], t)

    # 15a: gate — any red issue means the case cannot be approved as it stands
    blockers = gate(run, method)

    decision = Decision(
        request=request, quote=quote, evidence=evidence, condition=cond, justification=justification,
        sheet_lines=lines, amount_ex_vat=ex_vat, vat=vat, amount_incl_vat=incl,
        payment_terms=quote.payment_terms or "",
        delivery=rules.group_by_value([(l.no, l.delivery) for l in quote.lines]),
        warranty=rules.group_by_value([(l.no, l.warranty) for l in quote.lines]),
        approvers=approvers, findings=run.findings, decision_date=today, blockers=blockers,
        checks=list(run.ctx.get("checks") or []))

    # 16: fill the sheet -----------------------------------------------------
    sheet_path = os.path.join(out_dir, f"Тусгай_нөхцөл_шийдвэр_{today.isoformat()}.xlsx")

    def fill():
        ok, path, t = run.call("fill_sheet", "загвар", fill_sheet, template, decision, sheet_path)
        if ok:
            outputs["sheet"] = path
            run.log("fill_sheet", "загвар", f"Хуудас бөглөгдлөө: {path}", "ok", started=t)
        return ok
    fill()

    # 17-18: human checkpoints -----------------------------------------------
    print_review(run)
    signer_of = {a.sheet_row: a for a in approvers}
    for no, who, row in ((1, "Бэлтгэсэн ажилтан", "Бэлтгэсэн"), (2, "ХА мэргэжилтэн", "ХА хянасан")):
        needs = ({"prompt": JUDGEMENT_PROMPT, "auto": judgement,
                  "suggestion": (precedent or {}).get("suggestion")}
                 if weak and no == 2 and not blockers else None)
        choice, new_text, auto = ask_human(f"ШАЛГАХ ЦЭГ {no} — {who}", decision, cond, run.findings,
                                           decision.justification, auto_approve,
                                           recommend_switch=False, blockers=blockers, judgement=needs)
        fallback = cond.fallback_method or method or "Харьцуулалт"
        label = {"1": "Үнэлж зөвшөөрсөн" if needs else "Зөвшөөрсөн", "2": "Засаж зөвшөөрсөн",
                 "3": f"{fallback} руу шилжүүлсэн", "4": "Буцаасан — асуудлыг шийдүүлэх"}[choice]
        if auto:
            label += " (auto, demo)"
        data = {"justification": new_text} if choice == "2" else {}
        if needs and choice == "1":
            data = {"judgement": new_text}
            label += f": {short(new_text, 120)}"
        run.log(f"checkpoint_{no}", who, label, "human", decision=f"сонголт {choice}", clause="3.6" if needs else "",
                data=data)
        if choice == "3":
            outcome = f"Шилжүүлсэн: {fallback} ({who})"
            return _finish(run, case_dir, out_dir, today, started_at, cond, decision, outcome, outputs, method)
        if choice == "4" or blockers:   # never approve past a red issue, whatever was chosen
            outcome = (f"Хүлээгдэж буй: {len(blockers)} зүйл шийдэх ({who} буцаасан)" if blockers
                       else f"Буцаасан ({who})")
            return _finish(run, case_dir, out_dir, today, started_at, cond, decision, outcome, outputs, method)
        signer = signer_of.get(row)
        decision.approvals.append(stamp(signer.role if signer else who, signer.name if signer else "",
                                        "Бэлтгэх" if no == 1 else "Хянах",
                                        "Бэлтгэсэн" if no == 1 else "Хянасан",
                                        new_text if needs else ""))
        if needs and choice == "1":
            decision.judgement = new_text
            decision.justification = (f"{decision.justification} ХА мэргэжилтний үнэлгээ: {new_text.strip()}"
                                      if decision.justification else new_text)
        if choice == "2" and new_text != decision.justification:
            decision.justification = new_text

    # 19: e-approval route — every signer in order, approve or return, with a timestamp --------
    route = approval_route(approvers)
    for i, a in enumerate(route, 1):
        who = a.role + (f" ({a.name})" if a.name else "")
        choice, comment, auto = ask_approver(i, len(route), a, decision, auto_approve)
        verdict = "Батласан" if choice == "1" else "Буцаасан"
        decision.approvals.append(stamp(a.role, a.name, a.action, verdict, comment))
        run.log("route_approval", f"{i}/{len(route)}. {who} — {a.action}",
                f"{verdict} {decision.approvals[-1]['at']}" + (f": {comment}" if comment else "")
                + (" (auto, demo)" if auto else ""),
                "human" if choice == "1" else "flag", decision=verdict, data={**to_dict(a), **decision.approvals[-1]})
        if choice != "1":
            outcome = f"Буцаасан: {a.role}" + (f" — {comment}" if comment else "")
            fill()
            return _finish(run, case_dir, out_dir, today, started_at, cond, decision, outcome, outputs, method)
    outcome = "Батлагдсан"
    fill()   # the sheet now carries the e-approval trail

    # 20: archive ------------------------------------------------------------
    run_dict = _run_dict(run, case_dir, today, started_at, cond, decision, outcome, outputs, method)
    files = [p for p in [outputs["sheet"], *sources] if p]
    archive_root = os.path.join(out_dir, "archive")
    before = {x["number"] for x in archive_mod.load_all(archive_root)}
    ok, folder, t = run.call("archive", archive_root, archive, decision, files, run_dict, archive_root, sources)
    if ok:
        outputs["archive"] = folder
        number = os.path.basename(folder).split("_")[0]
        if number in before:
            run.log("archive", archive_root, f"Эдгээр баримт {number} дугаартай аль хэдийн архивлагдсан — "
                    f"шинэ дугаар өгөөгүй: {folder}", "ok", started=t)
        else:
            run.log("archive", archive_root, f"{number} — архивлав (файлууд зөвхөн уншигдана, SHA-256): {folder}",
                    "ok", started=t)
    # the archived agent_run.json is the log up to the archive step; archived files are read-only
    return _finish(run, case_dir, out_dir, today, started_at, cond, decision, outcome, outputs, method)


def precedents(run, request, quote, evidence, cond, today, out_dir) -> dict:
    """Look up similar past cases in the decision pool; log one finding. Returns its data
    (cases, points, suggestion, evidence) or {} when the lookup fails."""
    from cosmos_sc import history
    ok, hits, t = run.call("precedent", "шийдвэрийн сан", history.similar, out_dir, request, quote, evidence,
                           run.ctx.get("case_key", ""))
    if not ok:
        return {}
    f = history.precedent_finding(hits, cond, today)
    run.log_findings("precedent", f"{len(hits)} ижил төстэй худалдан авалт", [f], t)
    run.ctx["precedent"] = f.data
    if f.severity == "ok" and hits:
        run.ctx["notes"].append(f.message)
    for e in f.data.get("evidence", []):
        if not evidence or cond is None or cond.condition_no is None:
            run.ctx["notes"].append(f"Архивт хүчинтэй нотлох баримт байна: {e['file']} ({e['issuer']} → "
                                    f"{e['beneficiary']}, {e['valid_until']} хүртэл; {e['case']}). Энэ худалдан авалтад хавсаргаж болно.")
    return f.data


def price_finding(hits: list[dict]) -> Finding:
    """Turn price-history hits into one finding: ask when any item costs >5% more than before."""
    if not hits:
        return Finding("price_history", "ok", "Архивт ижил барааны өмнөх үнэ олдсонгүй.", "9.4.4", {"hits": []})
    up = [h for h in hits if (h["change_pct"] or 0) > 5]
    if up:
        text = "; ".join(f"{h['name']}: {h['then']:,.0f}₮ → {h['now']:,.0f}₮ (+{h['change_pct']}%, {h['number']})"
                         for h in up)
        return Finding("price_history", "ask", f"Өмнө авснаас үнэтэй {len(up)} бараа: {text}.", "9.4.4", {"hits": up})
    text = "; ".join(f"{h['name']} ({h['number']}, {h['change_pct']:+}%)" for h in hits)
    return Finding("price_history", "ok", f"Өмнө авсан үнэтэй нийцэж байна: {text}.", "9.4.4", {"hits": hits})


# ---------------------------------------------------------------- AI second look

def ai_second_look(run, request, quote, evidence, cond, today, classify):
    """Send only the unsettled parts to the AI, feed the answers back, re-run the rules.

    Without the AI (no key, no SDK, COSMOS_AI=0, error) the rules' result stands and the
    step says so. Returns the condition to use from here on.
    """
    from cosmos_sc import ai_review, rules

    questions = ai_review.select_questions(request, quote, evidence, cond)
    if not questions:
        run.log("ai_review", "0 асуулт", "Дүрмээр бүгд шийдэгдсэн, AI дуудаагүй.", "ok")
        return cond

    started = datetime.now().isoformat(timespec="seconds")
    scope_before = rules.check_scope(request, quote).severity
    try:
        review = ai_review.review(request, quote, evidence, cond, call=ai_review_call)
    except ai_review.AIUnavailable as exc:
        run.log("ai_review", f"{len(questions)} асуулт", f"AI шалгалт алгассан: {exc} Дүрмийн дүгнэлт хэвээр.",
                "ask", started=started, data={"questions": [q.__dict__ for q in questions]})
        run.ctx["notes"].append(f"AI шалгалт ажиллаагүй ({exc}) Дүгнэлтийг зөвхөн дүрмээр гаргасан.")
        return cond
    except Exception as exc:  # noqa: BLE001 — the AI pass must never stop the run
        run.log("ai_review", f"{len(questions)} асуулт", f"AI алдаа: {type(exc).__name__}: {exc}. Дүрмийн дүгнэлт хэвээр.",
                "ask", started=started)
        run.ctx["notes"].append(f"AI шалгалт алдаатай дууссан ({type(exc).__name__}). Дүгнэлтийг зөвхөн дүрмээр гаргасан.")
        return cond

    sev = "ask" if review.notes else "ok"
    run.log("ai_review", f"{len(questions)} асуулт", ai_review.summary(review), sev, started=started,
            data={"questions": [q.__dict__ for q in review.questions], "answers": review.answers,
                  "changes": review.changes, "notes": review.notes, "usage": review.usage})

    before = (cond.condition_no, cond.confidence)
    if review.changes:
        if request.confirmed_matches:
            f = rules.check_scope(request, quote)
            if f.severity != scope_before:
                run.findings[:] = [x for x in run.findings if x.check != "check_scope"]
                run.findings.append(f)
                run.log("check_scope", ", ".join(request.requested_items), f.message + " — AI-тай нэгтгэсний дараа",
                        f.severity, clause=f.clause, data={"findings": [to_dict(f)], "rerun": True})
        cond = classify(rerun=True) or cond
    for note in review.notes:
        cond.gaps.append(note)

    after = (cond.condition_no, cond.confidence)
    text = ("Өөрчлөлтгүй" if after == before else
            f"Нөхцөл {before[0]} ({CONF_MN.get(before[1])}) → {after[0]} ({CONF_MN.get(after[1])})")
    run.log("ai_merge", f"{len(review.changes)} баримт", text + (": " + " / ".join(review.changes) if review.changes else ""),
            "ok", data={"before": list(before), "after": list(after), "changes": review.changes,
                        "notes": review.notes})
    return cond


def gate(run, method="") -> list[str]:
    """Red issues that stop the case (titles). Empty list = the case may go to approval.

    Uses the same red ШИЙДЭХ cards the person sees, plus every "flag" finding that has
    no card. If the cards cannot be built, the case is blocked (fail closed).
    """
    from cosmos_sc import issues
    started = datetime.now().isoformat(timespec="seconds")
    try:
        cards = issues.build({**run.ctx, "findings": run.findings,
                              "method": method or run.ctx.get("method", "")})["cards"]
    except Exception as exc:  # noqa: BLE001
        cards = [{"level": "fix", "check": "gate", "title": f"Шалгалтын дүнг нэгтгэж чадсангүй ({type(exc).__name__})"}]
    blockers = [c["title"] for c in cards if c["level"] == "fix"]
    carded = {c.get("check") for c in cards if c["level"] == "fix"}
    card_of = {"proof_gate": "classify_condition"}   # proof_gate is shown on the condition's cards
    blockers += [f.message for f in run.findings
                 if f.severity == "flag" and card_of.get(f.check, f.check) not in carded]
    blockers = list(dict.fromkeys(blockers))
    run.ctx["blockers"] = blockers
    run.ctx["checks"] = [c["title"] for c in cards if c["level"] != "fix"]
    if blockers:
        run.log("gate", f"{len(blockers)} шийдэх зүйл",
                f"Батлах боломжгүй: {' / '.join(blockers)}", "flag",
                decision="Батлалт руу илгээхгүй", started=started,
                data={"blockers": blockers})
    else:
        run.log("gate", "0 шийдэх зүйл", "Шийдэх зүйл алга — батлалт руу илгээж болно.", "ok",
                decision="Батлалт руу илгээнэ", started=started, data={"blockers": []})
    return blockers


def ai_review_call(system, prompt):
    """The model call; tests replace this."""
    from cosmos_sc import ai_review
    return ai_review.ask_model(system, prompt)


# ---------------------------------------------------------------- output files

def build_review(run, outcome="", method="") -> dict:
    """Issue cards for this run; a bug here must not lose the run."""
    from cosmos_sc import issues
    try:
        return issues.build({**run.ctx, "findings": run.findings, "outcome": outcome,
                             "method": method or run.ctx.get("method", "")})
    except Exception as exc:  # noqa: BLE001
        return {"verdict": "Анхаарах зүйлсийг бэлтгэж чадсангүй — алхмуудыг доороос харна уу.",
                "fix": 0, "check": 0, "cards": [], "notes": [f"issues: {type(exc).__name__}: {exc}"]}


def print_review(run):
    from cosmos_sc import issues
    issues.print_cards(build_review(run))


def _run_dict(run, case_dir, today, started_at, cond, decision, outcome, outputs, method="") -> dict:
    flags, asks = run.counts()
    return {
        "review": build_review(run, outcome, method),
        "agent": AGENT_NAME,
        "case": os.path.abspath(case_dir),
        "started_at": started_at,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "steps": [to_dict(s) for s in run.steps],
        "summary": {
            "condition": (f"{cond.condition_no}. {cond.condition_name}" if cond and cond.condition_no else None),
            "confidence": cond.confidence if cond else None,
            "amount": decision.amount_incl_vat if decision else None,
            "method": "Тусгай нөхцөл" if decision else method,
            "flags": flags,
            "asks": asks,
            "blockers": list(run.ctx.get("blockers") or []),
            "approved": outcome.startswith("Батлагдсан"),
            "outcome": outcome,
            "judgement": decision.judgement if decision else "",
        },
        "approvals": list(decision.approvals) if decision else [],
        "outputs": dict(outputs),
    }


def _finish(run, case_dir, out_dir, today, started_at, cond, decision, outcome, outputs, method="") -> dict:
    result = _run_dict(run, case_dir, today, started_at, cond, decision, outcome, outputs, method)
    with open(os.path.join(out_dir, "agent_run.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, "agent_run.md"), "w", encoding="utf-8") as fh:
        fh.write(run_markdown(result))
    # every case goes to the decision pool, whatever the outcome; a failure here must not lose the run
    try:
        from cosmos_sc import history
        history.save(out_dir, history.record_from(result, run.ctx, decision))
    except Exception as exc:  # noqa: BLE001
        print(f"(шийдвэрийн санд хадгалж чадсангүй: {type(exc).__name__}: {exc})")
    s = result["summary"]
    print(f"\nҮр дүн: {outcome} | нөхцөл: {s['condition']} | анхааруулга: {s['flags']}, асуулт: {s['asks']}")
    return result


def run_markdown(result: dict) -> str:
    def cell(x):
        return str(x or "").replace("|", "\\|").replace("\n", " ")

    s = result["summary"]
    out = [f"# Agent Run — {result['agent']}", "",
           f"- Худалдан авалт: `{result['case']}`",
           f"- Огноо: {result['today']} (эхэлсэн {result['started_at']}, дууссан {result['finished_at']})",
           f"- Нөхцөл: {s['condition']} (итгэл: {s['confidence']})",
           f"- Дүн: {s['amount']}  Арга: {s['method']}",
           f"- Анхааруулга: {s['flags']}, Асуулт: {s['asks']}",
           f"- **Үр дүн: {s['outcome']}**", "",
           "| # | Хэрэгсэл | Оролт | Гаралт | Түвшин | Шийдвэр | Заалт |",
           "|---|---|---|---|---|---|---|"]
    for st in result["steps"]:
        out.append("| " + " | ".join(cell(st[k]) for k in
                   ("step", "tool", "input_summary", "output_summary", "severity", "decision", "clause")) + " |")
    out += ["", f"Хуудас: {result['outputs'].get('sheet')}", f"Архив: {result['outputs'].get('archive')}", ""]
    return "\n".join(out)
