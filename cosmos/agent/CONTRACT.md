# Module contract — special-conditions agent

Python 3.14, run with `py`. Only stdlib + `openpyxl` + `pypdf` (already installed; install nothing).
Package: `agent/cosmos_sc/`. Data types: `cosmos_sc/models.py` (do not change field names).
Tests: stdlib `unittest`, in `agent/tests/`, run with `py -m unittest discover -s tests` from `agent/`.
All user-facing messages in Mongolian (Cyrillic), short. Files are UTF-8.

Case files (read-only, never modify):
- `../M Hackaton Procurement/Тусгай нөхцөл даалгавар/261207 Tусгай ХА даалгавар.xlsx` (task sheet = template, note the Latin "T" in "Tусгай")
- `../M Hackaton Procurement/Тусгай нөхцөл даалгавар/Uniin sanal Canon.pdf` (quote)
- `../M Hackaton Procurement/Тусгай нөхцөл даалгавар/Letter of Certification_ITZone  (Canon).pdf` (two spaces before "(Canon)")
- Journal: `../procedures/02_hudaldan_avaltiin_uil_ajillagaanii_juram.md`

## Part A — `cosmos_sc/inputs.py` + `cosmos_sc/mockdata/*.json` (tools that read things)
```python
def get_request(task_xlsx: str) -> Request
def read_quote(path: str) -> Quote                 # .pdf (pypdf text) and .xlsx; generic regex parsing, not Canon-hardcoded
def read_evidence(path: str) -> Evidence
def check_budget(request: Request, amount_incl_vat: float) -> Finding      # uses mockdata/budget.json
def check_master_contract(supplier: str, category: str) -> Finding        # uses mockdata/master_contracts.json
def lookup_approvers(amount_incl_vat: float, unit: str, method: str, request: Request) -> list[Approver]  # mockdata/approval_matrix.json
```

## Part B — `cosmos_sc/rules.py` (pure functions, no file IO except reading nothing)
```python
def check_math(quote: Quote) -> list[Finding]
def check_validity(quote: Quote, today: date) -> Finding
def check_scope(request: Request, quote: Quote) -> Finding
def method_by_amount(amount_incl_vat: float) -> Finding          # data={"method": "Шууд"|"Харьцуулалт"|"Тендер"}
def classify_condition(request: Request, quote: Quote, evidence: list[Evidence], today: date) -> ConditionResult
def draft_justification(request: Request, quote: Quote, evidence: list[Evidence], cond: ConditionResult) -> str
def check_contract_required(quote: Quote) -> Finding             # journal 9.3
def check_approver_conflict(amount_incl_vat: float, approvers: list[Approver]) -> Finding   # journal 4.2 vs matrix
def build_sheet_lines(quote: Quote) -> tuple[list[SheetLine], float, float, float]  # lines, amount_ex_vat, vat, amount_incl_vat
```

## Part C — `cosmos_sc/sheet.py`, `cosmos_sc/agent.py`, `cosmos_sc/archive.py`, `run.py`
```python
def fill_sheet(template_xlsx: str, decision: Decision, out_xlsx: str) -> str   # edits the xlsx XML in place-copy; keeps checkboxes, drawings
def run_agent(case_dir: str, out_dir: str, today: date, auto_approve: bool) -> dict  # returns the Agent Run dict
def archive(decision: Decision, files: list[str], run: dict, archive_root: str) -> str
```
`run.py`: `py run.py --case "<dir>" --out out --today 2026-12-14 [--yes] [--judgement "<text>"]`.
`--today` defaults to the `COSMOS_TODAY` environment variable (YYYY-MM-DD), else the real date;
`server.py` uses the same variable.
