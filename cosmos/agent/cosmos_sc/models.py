"""Shared data contract for the special-conditions (Тусгай нөхцөл) procurement agent.

Every module (inputs, rules, sheet, agent) imports from here. Do not change field
names without updating all three parts. Money is MNT as float; quote prices are
VAT-INCLUSIVE unless a field name says otherwise. VAT rate is 10%.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date
from typing import Literal, Optional

VAT_RATE = 0.10

Severity = Literal["ok", "flag", "ask"]          # ok = passed, flag = problem, ask = info missing, ask a person
Confidence = Literal["high", "medium", "low"]


@dataclass
class Request:
    """The purchase request (task sheet header / M Digital Hub request)."""
    unit: str                       # Захиалагч нэгж, e.g. "Оффис менежмент"
    purpose: str                    # Захиалгын зориулалт
    requested_items: list[str]      # plain-language items the unit asked for, e.g. ["Canon өнгөт принтер", "Canon хар принтер"]
    budget_amount: Optional[float]  # НИЙТ ТӨСӨВТ ДҮН (VAT incl.); None if blank
    budgeted: Optional[bool]        # Төсөвтэй / Төсөвгүй; None if not chosen
    preparer: str                   # Бэлтгэсэн ажилтан, e.g. "Б. Номин, Захиргааны ажилтан"
    budget_reviewer: str            # Төсөв хянасан, e.g. "Ч. Дагвасүмбэрэл"
    procurement_reviewer: str       # ХА хянасан, e.g. "Н. Цолмонгэрэл"
    source_file: str = ""
    # set by the AI review when the rules could not match an item: item -> quote line no
    confirmed_matches: dict = field(default_factory=dict)


@dataclass
class QuoteLine:
    no: int
    name: str                       # short product name, e.g. "Canon imageFORCE C3130"
    spec: str                       # specification text (may be multi-line)
    qty: float
    unit_price: float               # VAT incl., before discount
    total: float                    # VAT incl., before discount, as printed on the quote
    warranty: str = ""              # e.g. "12 сар"
    delivery: str = ""              # e.g. "Бэлэн"
    unit: str = "ш"


@dataclass
class Quote:
    supplier: str                   # e.g. "Ай Ти Зон ХХК"
    supplier_aliases: list[str]     # e.g. ["ITZONE LLC", "ITZONE", "Ай Ти Зон"]
    number: str                     # quote number, e.g. "044660"
    quote_date: Optional[date]
    validity_days: Optional[int]    # ХҮЧИНТЭЙ ХУГАЦАА in days
    lines: list[QuoteLine]
    subtotal: float                 # printed total before discount, VAT incl.
    discount_pct: float             # e.g. 11.0 (0 if none)
    discount_amount: float          # printed discount amount
    total: float                    # printed final total, VAT incl.
    vat_included: bool = True
    payment_terms: Optional[str] = None
    signer: str = ""
    source_file: str = ""


@dataclass
class Evidence:
    """A document attached to prove a special condition (journal 3.6 / 3.7)."""
    kind: Literal["distributor_letter", "exclusivity", "original_contract", "emergency_memo", "project_owner_letter", "other"]
    issuer: str                     # e.g. "Canon Singapore Pte. Ltd."
    issuer_is_manufacturer: bool
    beneficiary: str                # the supplier named, e.g. "ITZONE LLC"
    territory: str                  # e.g. "Mongolia"
    product_categories: list[str]   # schedule lines
    issued: Optional[date]
    valid_until: Optional[date]
    exclusive: bool                 # does the text say exclusive / sole?
    key_quotes: list[str]           # short verbatim snippets used as proof
    source_file: str = ""
    # original_contract only: contractual cap on the yearly price rise and last year's price
    price_cap_pct: Optional[float] = None
    previous_amount: Optional[float] = None
    # set by the AI review (with a verified quote from the letter): quote line name -> schedule category
    confirmed_products: dict = field(default_factory=dict)
    # characters of text found in the PDF (0 = scanned image without a text layer)
    text_chars: int = 0


@dataclass
class Finding:
    """One result of one check. Rules return lists of these."""
    check: str                      # tool/check name, e.g. "check_validity"
    severity: Severity
    message: str                    # Mongolian, one or two sentences, shown to the user and in the sheet notes
    clause: str = ""                # journal clause, e.g. "3.6", "9.3.1"
    data: dict = field(default_factory=dict)


@dataclass
class ConditionResult:
    condition_no: Optional[int]     # 1..5 per journal 3.6 table, None if nothing fits
    condition_name: str             # e.g. "Нийлүүлэгч хязгаарлагдмал (1 нийлүүлэгчтэй бол)"
    confidence: Confidence
    reasons: list[str]              # what matched
    gaps: list[str]                 # what is weak or missing
    fallback_method: Optional[str]  # if condition_no is None or low: "Шууд" / "Харьцуулалт" / "Тендер"
    # one dict per gap: {"code", "text", "ev" (evidence index or None), ...facts} — for the issue cards
    details: list = field(default_factory=list)
    # which evidence file proves the chosen condition (index into evidence), and every
    # condition each file could support: [{"ev", "condition_no", "confidence", "gaps"}]
    evidence_index: Optional[int] = None
    candidates: list = field(default_factory=list)


@dataclass
class Approver:
    order: Optional[int]            # signature order from the matrix (1,2,3) or None
    role: str                       # e.g. "Хариуцсан захирал"
    action: Literal["Батлах", "Хянах", "Санал оруулах", "Бэлтгэх", "Нэгтгэх"]
    sheet_row: Literal["Баталсан", "Зөвшөөрсөн", "Төсөв хянасан", "ХА хянасан", "Бэлтгэсэн"]
    name: str = ""                  # filled when known (reviewers from the request)


@dataclass
class SheetLine:
    """One item line as it goes into the decision sheet (rows 12-17)."""
    name: str
    spec: str
    quality: str
    unit: str
    qty: float
    unit_price_ex_vat: float        # the quote's unit price without VAT, before the discount
    total_ex_vat: float             # qty × unit_price_ex_vat (the discount is taken on the "Дүн" row)


@dataclass
class Decision:
    """Everything fill_sheet needs. Built by the agent from the other parts."""
    request: Request
    quote: Quote
    evidence: list[Evidence]
    condition: ConditionResult
    justification: str              # ТАЙЛБАР text
    sheet_lines: list[SheetLine]
    amount_ex_vat: float            # Дүн
    vat: float                      # НӨАТ 10%
    amount_incl_vat: float          # Нийт / ХУДАЛДАН АВАЛТЫН ДҮН
    payment_terms: str              # "" -> flagged as missing
    delivery: str
    warranty: str
    approvers: list[Approver]
    findings: list[Finding]
    decision_date: date
    # red issues that stop approval (titles); non-empty -> the sheet is a draft, never routed
    blockers: list = field(default_factory=list)
    # yellow issues (titles): looked at by a person, do not stop approval
    checks: list = field(default_factory=list)
    # the e-approval trail: [{"role", "name", "action", "decision", "comment", "at"}]
    approvals: list = field(default_factory=list)
    # the procurement specialist's written judgement (condition 2 with a non-exclusive letter)
    judgement: str = ""


@dataclass
class StepLog:
    """One entry of the Agent Run log."""
    step: int
    tool: str
    input_summary: str
    output_summary: str
    severity: Severity | Literal["human"]
    decision: str = ""
    clause: str = ""
    started_at: str = ""            # ISO timestamp
    data: dict = field(default_factory=dict)


def to_dict(obj) -> dict:
    """JSON-friendly dict (dates -> ISO strings)."""
    def conv(v):
        if isinstance(v, date):
            return v.isoformat()
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [conv(x) for x in v]
        return v
    return conv(asdict(obj))
