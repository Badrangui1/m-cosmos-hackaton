"""Decision pool: every case is saved whatever the outcome, and a similar later case is told
what was decided before (returned with a reason, approved with an assessment)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from cosmos_sc import agent, history, inputs  # noqa: E402

TODAY = date(2026, 12, 14)
MOCK_DIR = os.path.join(os.path.dirname(HERE), "mock_cases", "Тусгай нөхцөл")


def _rmtree(path):
    def onexc(func, p, _exc):
        os.chmod(p, 0o666)
        func(p)
    shutil.rmtree(path, onexc=onexc)


def as_form_case(name, purpose_suffix, tmp):
    """A copy of a mock case with the request as a web form (request.json): same quote and
    evidence, different request = a different case with the same purchase."""
    src = os.path.join(MOCK_DIR, name)
    dst = os.path.join(tmp, name + "_" + str(abs(hash(purpose_suffix)) % 1000))
    os.makedirs(dst)
    task = None
    for f in os.listdir(src):
        if f == "expected.json":
            continue
        if f.lower().endswith(".xlsx") and "даалгавар" in f.lower():
            task = os.path.join(src, f)
            continue
        shutil.copy(os.path.join(src, f), dst)
    r = inputs.read_request(task)
    with open(os.path.join(dst, "request.json"), "w", encoding="utf-8") as fh:
        json.dump({"unit": r.unit, "purpose": f"{r.purpose} {purpose_suffix}".strip(), "items": r.requested_items,
                   "budgeted": r.budgeted, "budget_amount": r.budget_amount, "preparer": r.preparer}, fh,
                  ensure_ascii=False)
    return dst


def run(case_dir, out, judgement=None, approver=None):
    with contextlib.ExitStack() as st:
        st.enter_context(contextlib.redirect_stdout(io.StringIO()))
        st.enter_context(mock.patch.dict(os.environ, {"COSMOS_AI": "0"}))
        if approver:
            st.enter_context(mock.patch.object(agent, "ask_approver", approver))
        return agent.run_agent(case_dir, out, TODAY, auto_approve=True, judgement=judgement)


def step(result, tool):
    return next(s for s in result["steps"] if s["tool"] == tool)


class Pool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cosmos_hist_")
        self.out = os.path.join(self.tmp, "out")

    def tearDown(self):
        _rmtree(self.tmp)

    def test_every_outcome_is_saved_once_per_case(self):
        case = os.path.join(MOCK_DIR, "02_firewall_nonexclusive_advance_xlsx")
        run(case, self.out)                                       # no assessment → returned
        pool = history.load_all(self.out)
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["status"], "returned")
        self.assertEqual(pool[0]["supplier"], "Нетсол ХХК")
        run(case, self.out, judgement="Эрх бүхий 2 партнер, нөгөө нь сунгалт хийдэггүй.")
        pool = history.load_all(self.out)
        self.assertEqual(len(pool), 1)                            # same documents = same record
        self.assertEqual(pool[0]["status"], "approved")
        self.assertEqual([a["status"] for a in pool[0]["attempts"]], ["returned", "approved"])
        self.assertTrue(pool[0]["archive_number"].startswith("ХА-"))
        run(case, self.out)                                       # a later return does not undo approval
        pool = history.load_all(self.out)
        self.assertEqual(pool[0]["status"], "approved")
        self.assertEqual(len(pool[0]["attempts"]), 3)

    def test_blocked_and_switched_cases_are_saved(self):
        run(os.path.join(MOCK_DIR, "06_card_printer_math_error_small"), self.out)
        run(os.path.join(MOCK_DIR, "03_scanner_expired_letter"), self.out)
        by = {r["status"]: r for r in history.load_all(self.out)}
        self.assertEqual(set(by), {"blocked", "switched"})
        self.assertTrue(by["blocked"]["blockers"])
        self.assertIn("Шилжүүлсэн", by["switched"]["outcome"])

    def test_past_return_reason_reaches_the_new_case(self):
        def second_returns(stepno, total, a, decision, auto):
            return ("4", "Үнийг 5%-иар бууруулж тохиролцоно уу", False) if stepno == 2 else ("1", "", False)
        run(as_form_case("01_server_exclusive_distributor", "", self.tmp), self.out, approver=second_returns)
        r = run(as_form_case("01_server_exclusive_distributor", "(дахин)", self.tmp), self.out)
        s = step(r, "precedent")
        self.assertEqual(s["severity"], "ask")
        self.assertIn("Үнийг 5%-иар", s["output_summary"])
        card = next(c for c in r["review"]["cards"] if c["check"] == "precedent")
        self.assertEqual(card["level"], "check")                  # a precedent never blocks
        self.assertIn("1 буцаасан", r["review"]["verdict"])
        self.assertTrue(r["summary"]["approved"])                 # this time all signers approve

    def test_past_assessment_is_offered_not_used(self):
        note = "Sentrix-ийн Монгол дахь эрх бүхий партнер 2, нөгөө нь сунгалт хийдэггүй."
        run(as_form_case("02_firewall_nonexclusive_advance_xlsx", "", self.tmp), self.out, judgement=note)
        seen = {}

        def ask(title, decision, cond, findings, justification, auto, recommend_switch=False,
                blockers=None, judgement=None):
            if judgement:
                seen["suggestion"] = judgement.get("suggestion")
                return "4", "", True
            return "1", justification, True
        with mock.patch.object(agent, "ask_human", ask):
            r = run(as_form_case("02_firewall_nonexclusive_advance_xlsx", "2027", self.tmp), self.out)
        self.assertEqual(seen["suggestion"]["text"], note)
        self.assertFalse(r["summary"]["approved"])                # offered to the person, never applied
        self.assertIn("үнэлгээг эхлэл болгож", r["review"]["verdict"])
        self.assertEqual(step(r, "precedent")["severity"], "ok")

    def test_unrelated_purchase_is_not_a_precedent(self):
        run(os.path.join(MOCK_DIR, "01_server_exclusive_distributor"), self.out)
        r = run(os.path.join(MOCK_DIR, "08_atm_spare_parts_original_supplier"), self.out)
        self.assertEqual(step(r, "precedent")["data"]["findings"][0]["data"]["cases"], [])

    def test_search(self):
        run(os.path.join(MOCK_DIR, "01_server_exclusive_distributor"), self.out)
        run(os.path.join(MOCK_DIR, "06_card_printer_math_error_small"), self.out)
        self.assertEqual(len(history.search(self.out)), 2)
        self.assertEqual(len(history.search(self.out, status="blocked")), 1)
        self.assertEqual(history.search(self.out, "эм дата")[0]["supplier"], "Эм Дата ХХК")


if __name__ == "__main__":
    unittest.main()
