# COSMOS — Тусгай нөхцөлийн худалдан авалтын агент

M Bank-ны "Тусгай нөхцөл" (sole-source) худалдан авалтын шийдвэрийн хуудсыг
үнийн санал, нотлох баримтаас автоматаар бэлтгэж, хүнээр хянуулж, архивлах прототип.

A prototype agent that prepares the special-conditions procurement decision sheet from
the supplier quote and evidence, stops for two human checkpoints, simulates the approval
route and archives everything.

## Ажиллуулах / Run

```powershell
cd agent
$env:COSMOS_TODAY = "2026-12-01"                  # demo date: the Canon quote (2026-11-18, 14 days) is still valid
py run.py --yes --judgement "Монголд Canon-ий албан ёсны борлуулагч 2 ..."   # Canon, auto-approve, specialist's written assessment
py run.py --case "..\M Hackaton Procurement\Тусгай нөхцөл даалгавар" --out out --today 2026-12-14
py server.py                                      # web page (uses COSMOS_TODAY too; shows "Demo огноо")
py -m unittest discover -s tests -v              # tests
```

`--today` defaults to `COSMOS_TODAY`, else the real date. With the real date (after 2026-12-02)
the Canon quote is expired and the case is correctly blocked.

Only Python 3 stdlib + `openpyxl` + `pypdf`.

## Юу хийдэг вэ / What it does

| # | Алхам | Модуль |
|---|---|---|
| 1-3 | get_request (вэб маягт `request.json`, эсвэл хуучин даалгаврын xlsx), read_quote (xlsx; PDF хүснэгт, нягтлан бодох программын экспорт, захидал хэлбэрийн санал), read_evidence (бүх нотлох баримтын файл тус бүр). Нийлүүлэгч эсвэл мөр уншигдаагүй бол улаан карт | `inputs.py` |
| 4-9 | check_math, check_validity, check_scope, check_budget, method_by_amount, check_master_contract | `rules.py`, `inputs.py` |
| 10-11 | classify_condition (журам 3.6, 5 нөхцөл), draft_justification | `rules.py` |
| 12-15 | build_sheet_lines, **price_history** (архивт ижил барааны өмнөх үнэ, 9.4.4), check_contract_required (9.3), lookup_approvers, check_approver_conflict (4.2) | `rules.py`, `archive.py`, `inputs.py` |
| 15a | **gate** — улаан ШИЙДЭХ карт эсвэл `flag` үр дүн байвал батлалт руу илгээхгүй | `agent.py` |
| 16 | fill_sheet — загвар xlsx-г бөглөнө (gate хаалттай бол B1-д "ТӨСӨЛ — БАТЛАГДААГҮЙ") | `sheet.py` |
| 17-18 | ШАЛГАХ ЦЭГ 1 (бэлтгэсэн ажилтан), ШАЛГАХ ЦЭГ 2 (ХА мэргэжилтэн): [1] Зөвшөөрөх [2] Засах [3] Өөр арга руу шилжүүлэх [4] Буцаах. Шийдэх зүйл байвал зөвхөн [3]/[4]. 2-р нөхцөл итгэл "дунд" бол ХА мэргэжилтэн **бичгээр үнэлж** зөвшөөрнө | `agent.py`, `server.py` |
| 19 | route_approval — **цахим батлалт**: матрицын дарааллаар нэг нэгээр [1] Батлах / [4] Буцаах + тайлбар, цаг тэмдэглэнэ. Буцаавал дараагийнхаас асуухгүй | `agent.py`, `server.py` |
| 20 | archive — `out/archive/ХА-2026-001_<нийлүүлэгч>/` + `index.csv`, зөвхөн батлагдсан худалдан авалт. Ижил баримтаар дахин ажиллуулахад шинэ дугаар өгөхгүй; файлууд read-only, SHA-256 | `archive.py` |

**Архив / Archive (deck proposal 5).** The web page has an **Архив** tab: search by supplier, item,
unit or number, filter by date and amount, open the archived sheet, quote and evidence, see the
e-approval trail and whether any file changed since archiving (SHA-256). `GET /api/archive?q=&from=&to=&min=&max=`.
`price_history` compares each quote line (after the discount, with VAT) with the same item in
earlier approved cases; more than 5% dearer becomes a yellow card.

**Шийдвэрийн сан / Decision pool (`history.py`).** Every case is saved, whatever the outcome
(approved, returned with the signer's reason, switched to another method, blocked with its red
issues), one record per case in `out/history/<key>.json`; a rerun of the same documents adds an
attempt, and an approved case stays approved. After the condition is set, the `precedent` step
finds similar past cases (same items, supplier, manufacturer, unit, amount range) and:

- a similar case that was **returned, switched or blocked**, or approved under **another
  condition** → yellow card "Өмнөх ижил худалдан авалтаас анхаарах зүйл" with the reason;
- similar cases approved the same way → a note, and the verdict names them;
- a past specialist's assessment for the same condition → offered at checkpoint 2
  ("Эхлэл болгох" in the page, `=` in the console). It is never filled in or used automatically;
- past evidence still valid (approved case) → a note when this case lacks evidence.

Precedents never approve or block a case on their own. The page's **Шийдвэрийн сан** tab lists the
pool (status filter, search, dates, amounts); approved cases link to their archived files.
`GET /api/history?q=&status=`.

**Sheet lines.** Unit price and line total are the quote's own prices without VAT (÷1.1). A
quote-level discount is taken on "Дүн" (I18 = `ROUND(SUM(I12:I17)*(1-11%),2)`), with the
arithmetic in K18, so a reader can match every line to the quote. Column E (quality standard)
stays empty: warranty goes to D35, grouped by line ("12 сар (1, 2, 4-р мөр); 1 сар (3, 5, 6-р мөр)").
For Оффис менежмент the HR director is the responsible director, so the generic "Хариуцсан захирал"
row is not added.

**Web page inputs.** No task sheet is uploaded: the decision sheet is always filled from the
built-in template `cosmos_sc/template/tusgai_shiidver.xlsx`. The page has a short request form
(unit, purpose, optional item list, Төсөвтэй/Төсөвгүй + amount, preparer), saved as `request.json`
in the case; reviewers come from `mockdata/reviewers.json`. Upload one quote and **any number of
evidence PDFs**. Every evidence file is read and judged: the strongest one proves the condition
(upload order does not matter), the others are listed with the reason they were not used, and a
file that cannot be read blocks the case. An uploaded decision sheet is refused with a hint.
The CLI still accepts a case folder with a task xlsx (mock cases).

**Where AI answers come from.** `ai_review.ask_model` tries, in order: an answer file in
`out/ai_queue/<key>.answer.json`, the Anthropic API (`ANTHROPIC_API_KEY`), then the Claude Code
CLI (`claude -p`, found on PATH or inside the Claude desktop app; it must be signed in). If none
answers, the questions are written to `out/ai_queue/<key>.question.json` and the rules' result
stands. A reviewer (for example Claude in a Claude Code session) writes the matching answer file
in the same JSON shape (`{"by": ..., "answers": [{id, verdict, line, quote, note}]}`), and the next
run with the same documents uses it. Queue answers are checked exactly like model answers: a
quote that is not in the document is thrown out.

**Gate (хаалт).** Any red issue (math error, expired quote or letter, unbudgeted, price over the
contract cap, expired contract, wrong company, unreadable quote…) stops the case: the
checkpoint offers only "switch method" or "send back", the outcome is
`Хүлээгдэж буй: N зүйл шийдэх`, nothing is routed or archived, and the sheet carries a draft
banner. A checkpoint answer of "approve" cannot pass the gate (the server also rejects it). If the
issue cards cannot be built, the case is blocked (fail closed). In the web page each checkpoint
waits for the person; no answer in 30 minutes = sent back.

### Анхаарах картууд / Issue cards (`issues.py`, `locate.py`)

Every red or yellow result becomes a card (`agent_run.json` → `review`, the web page,
and the console before checkpoint 1) that answers, without opening the files:
what is wrong · the exact sentence or row from the uploaded file (PDF page / Excel
row, key words highlighted, link opens the PDF at that page) · required vs found ·
what to do · the journal clause text. Red **ШИЙДЭХ** = blocks the decision;
yellow **ШАЛГАХ** = the agent has an answer, the quote confirms it at a glance.
Rules give each condition gap a code (`ConditionResult.details`) so cards point at
the right document.

### AI хоёр дахь шалгалт / Hybrid AI review (`ai_review.py`)

The rules run first. After `classify_condition`, `ai_review` sends **only** what the rules
left open and a document can answer (unmatched requested item, company name match,
issuer = manufacturer, product in the letter's schedule, exclusivity for condition 2),
in **one** request with only the documents needed. A clean case makes no call
(mock cases: 4 of 10 call, ~400-500 input tokens each). Policy questions (extra lines,
dates, budget, approval rights) are never sent.

The answers become facts for the rules (alias, item match, schedule category,
exclusive flag) and the rules run again (`ai_merge`). The AI never sets the condition
or confidence; a fact that strengthens the case must quote the document word for word,
and the quote is checked against the document text. Without credentials, the SDK, or
with `COSMOS_AI=0`, the step is skipped and the rules' result stands.

```powershell
py -m pip install anthropic
ant auth login            # or set ANTHROPIC_API_KEY
$env:COSMOS_AI = "0"      # turn the AI step off; COSMOS_AI_MODEL overrides claude-opus-5-5
```

Condition 2 at medium confidence (`proof_gate`): the supplier is an official authorised
reseller, but the letter is not exclusive. Journal 3.6 condition 2 covers "a limited number
of official suppliers" too, so this is a yellow card, not a block: at checkpoint 2 the
procurement specialist approves only with a written assessment (how many authorised
resellers there are and why this one), which goes to the sheet (K30) and the archive. If they
cannot, they switch to the amount-based method. An automatic run (`--yes`) never invents the
assessment: without `--judgement` it sends the case back.

Нөхцөл тогтоогдохгүй эсвэл итгэл "бага" бол хуудас бөглөхгүй, ШАЛГАХ ЦЭГ 1 дээр
зогсоод `fallback_method` (жишээ нь Харьцуулалт) руу шилжүүлэхийг санал болгоно.

Every tool call is logged as a step (`out/agent_run.json`, `out/agent_run.md`) with
severity `ok` / `flag` / `ask` / `human` and the journal clause. A tool that crashes
becomes a `flag` step; the run continues.

## Гаралт / Outputs

- `out/Тусгай_нөхцөл_шийдвэр_<date>.xlsx` — бөглөсөн шийдвэрийн хуудас
- `out/agent_run.json`, `out/agent_run.md` — Agent Run лог
- `out/archive/index.csv` (UTF-8 BOM, Excel-д кирилл зөв харагдана), `out/archive/ХА-…/index.json`

## Шийдвэрийн хуудас хэрхэн бөглөгддөг / How the sheet is filled

The template has form-control checkboxes, shapes and external links that openpyxl would
drop on save, so `sheet.py` copies the xlsx zip and edits only `sheet1.xml` (inline
strings, same cell styles), the chosen `ctrlProp*.xml` (`checked="Checked"`) and the
VML drawing. Formulas in I18/I20 are kept with correct cached values, `calcChain.xml`
is removed and `fullCalcOnLoad="1"` is set so Excel recalculates.

Checkbox ↔ row mapping is computed from the `<controls>` anchors (vertical centre of
each box vs. real row heights): `ctrlProp7..11` = conditions 1..5 (rows 23..27);
`ctrlProp4/3` = Төсөвтэй / Төсөвгүй (row 43). A visible "☑" is also written in column F
of the chosen condition row. Agent findings go to column K and, as a printable list,
from row 50 down.
