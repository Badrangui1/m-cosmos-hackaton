"""The approval gate: a case with a red (ШИЙДЭХ) issue is never approved or routed,
whatever the checkpoint answer; clean cases still go through."""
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

from cosmos_sc import agent, inputs  # noqa: E402
from cosmos_sc.models import Request  # noqa: E402

TODAY = date(2026, 12, 14)
MOCK_DIR = os.path.join(os.path.dirname(HERE), "mock_cases", "Тусгай нөхцөл")


def _rmtree(path):
    """Archived files are read-only: make them writable before removing (Windows)."""
    def onexc(func, p, _exc):
        os.chmod(p, 0o666)
        func(p)
    shutil.rmtree(path, onexc=onexc)


def run_case(name, ask=None, judgement=None, approver=None, out=None):
    keep = out is not None
    out = out or tempfile.mkdtemp(prefix="cosmos_gate_")
    try:
        with contextlib.ExitStack() as st:
            st.enter_context(contextlib.redirect_stdout(io.StringIO()))
            st.enter_context(mock.patch.dict(os.environ, {"COSMOS_AI": "0"}))
            if ask:
                st.enter_context(mock.patch.object(agent, "ask_human", ask))
            if approver:
                st.enter_context(mock.patch.object(agent, "ask_approver", approver))
            result = agent.run_agent(os.path.join(MOCK_DIR, name), out, TODAY, auto_approve=True,
                                     judgement=judgement)
        return result
    finally:
        if not keep:
            _rmtree(out)


def tools(result):
    return [s["tool"] for s in result["steps"]]


@unittest.skipUnless(os.path.isdir(MOCK_DIR), "mock cases not generated")
class Gate(unittest.TestCase):
    def test_blocked_cases_are_not_approved(self):
        cases = {
            "06_card_printer_math_error_small": "тооцоо",
            "07_ups_emergency_unbudgeted_xlsx": "Төсөвгүй",
            "09_corebanking_extension_tender_size_xlsx": "хязгаар",
            "03_scanner_expired_letter": "хугацаа",
        }
        for name, word in cases.items():
            with self.subTest(case=name):
                r = run_case(name)
                s = r["summary"]
                self.assertFalse(s["approved"], s["outcome"])
                self.assertTrue(any(word in b for b in s["blockers"]), s["blockers"])
                self.assertNotIn("route_approval", tools(r))
                self.assertNotIn("archive", tools(r))
                self.assertIn("gate", tools(r))

    def test_clean_cases_still_go_through(self):
        for name in ("01_server_exclusive_distributor", "08_atm_spare_parts_original_supplier",
                     "10_esg_software_project_owner"):
            with self.subTest(case=name):
                r = run_case(name)
                self.assertTrue(r["summary"]["approved"], r["summary"]["outcome"])
                self.assertEqual(r["summary"]["blockers"], [])
                self.assertIn("route_approval", tools(r))

    def test_forcing_approve_cannot_pass_the_gate(self):
        """Even an ask_human that answers 1 (approve) does not approve a blocked case."""
        def always_approve(*a, **k):
            return "1", a[4], False
        r = run_case("06_card_printer_math_error_small", ask=always_approve)
        self.assertFalse(r["summary"]["approved"])
        self.assertNotIn("route_approval", tools(r))

    def test_non_exclusive_needs_a_written_judgement(self):
        """Condition 2 with a non-exclusive letter is not blocked, but an automatic run
        cannot approve it without the specialist's written assessment."""
        r = run_case("02_firewall_nonexclusive_advance_xlsx")
        self.assertEqual(r["summary"]["blockers"], [])
        self.assertFalse(r["summary"]["approved"])
        self.assertIn("Буцаасан", r["summary"]["outcome"])
        self.assertNotIn("route_approval", tools(r))

        note = "Sentrix-ийн Монгол дахь эрх бүхий партнер 2: Нетсол, нөгөө нь лиценз сунгалт хийдэггүй."
        r = run_case("02_firewall_nonexclusive_advance_xlsx", judgement=note)
        self.assertTrue(r["summary"]["approved"], r["summary"]["outcome"])
        self.assertEqual(r["summary"]["judgement"], note)
        cp2 = next(s for s in r["steps"] if s["tool"] == "checkpoint_2")
        self.assertEqual(cp2["data"]["judgement"], note)

    def test_every_signer_is_recorded_in_order(self):
        r = run_case("01_server_exclusive_distributor")
        trail = r["approvals"]
        self.assertEqual(trail[0]["decision"], "Бэлтгэсэн")
        self.assertEqual(trail[1]["decision"], "Хянасан")
        self.assertTrue(all(s["decision"] == "Батласан" and s["at"] for s in trail[2:]))
        self.assertEqual(trail[-1]["action"], "Батлах")              # the approving director signs last
        self.assertEqual(len([s for s in r["steps"] if s["tool"] == "route_approval"]), len(trail) - 2)

    def test_a_signer_can_return_the_case(self):
        calls = []
        def second_returns(step, total, a, decision, auto):
            calls.append(a.role)
            return ("4", "Үнийг дахин тохиролцоно уу", False) if step == 2 else ("1", "", False)
        r = run_case("01_server_exclusive_distributor", approver=second_returns)
        self.assertFalse(r["summary"]["approved"])
        self.assertIn("Буцаасан", r["summary"]["outcome"])
        self.assertIn("Үнийг дахин", r["summary"]["outcome"])
        self.assertEqual(len(calls), 2)                              # nobody after the return is asked
        self.assertNotIn("archive", tools(r))
        self.assertEqual(r["approvals"][-1]["decision"], "Буцаасан")

    def test_rerun_does_not_take_a_new_number(self):
        out = tempfile.mkdtemp(prefix="cosmos_gate_")
        try:
            a = run_case("01_server_exclusive_distributor", out=out)
            b = run_case("01_server_exclusive_distributor", out=out)
            self.assertEqual(a["outputs"]["archive"], b["outputs"]["archive"])
            from cosmos_sc import archive
            items = archive.load_all(os.path.join(out, "archive"))
            self.assertEqual(len(items), 1)
            self.assertEqual(archive.verify(items[0]), [])
            sheet = next(n for n in items[0]["files"] if n.endswith(".xlsx"))
            self.assertFalse(os.access(os.path.join(items[0]["folder"], sheet), os.W_OK))   # read-only
        finally:
            _rmtree(out)

    def test_draft_sheet_has_banner(self):
        out = tempfile.mkdtemp(prefix="cosmos_gate_")
        try:
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {"COSMOS_AI": "0"}):
                r = agent.run_agent(os.path.join(MOCK_DIR, "06_card_printer_math_error_small"), out, TODAY, True)
            import openpyxl
            ws = openpyxl.load_workbook(r["outputs"]["sheet"]).active
            self.assertIn("БАТЛАГДААГҮЙ", ws["B1"].value or "")
        finally:
            shutil.rmtree(out, ignore_errors=True)


class Options(unittest.TestCase):
    def test_blocked_offers_no_approval(self):
        allowed, default = agent.checkpoint_options(["x"])
        self.assertEqual(allowed, ["3", "4"])
        self.assertEqual(default, "4")
        self.assertEqual(agent.checkpoint_options(["x"], recommend_switch=True)[1], "3")
        self.assertEqual(agent.checkpoint_options([])[1], "1")

    def test_unbudgeted_tick_beats_keyword_match(self):
        req = Request(unit="Мэдээллийн технологи", purpose="серверийн өрөөний UPS солих",
                      requested_items=["серверийн өрөөний UPS"], budget_amount=None, budgeted=False,
                      preparer="", budget_reviewer="", procurement_reviewer="")
        f = inputs.check_budget(req, 64_900_000)
        self.assertEqual(f.severity, "flag")


class WebCheckpoint(unittest.TestCase):
    def test_session_rejects_approval_when_not_allowed(self):
        import server
        s = server.Session()
        s.pending = {"id": "c1", "allowed": ["3", "4"]}
        self.assertTrue(s.give("c1", "1", None))      # error message
        self.assertTrue(s.give("other", "4", None))   # wrong checkpoint
        self.assertEqual(s.give("c1", "4", None), "")
        self.assertEqual(s.answer["choice"], "4")

    def test_judgement_and_return_need_text(self):
        import server
        s = server.Session()
        s.pending = {"id": "c2", "allowed": ["1", "3", "4"], "note_required": ("1",)}
        self.assertTrue(s.give("c2", "1", "  "))                    # approve without an assessment
        self.assertEqual(s.give("c2", "1", "2 борлуулагч байдаг"), "")
        s.pending = {"id": "a1", "allowed": ["1", "4"], "note_required": ("4",)}
        self.assertTrue(s.give("a1", "4", ""))                      # return without a reason
        self.assertEqual(s.give("a1", "1", ""), "")


if __name__ == "__main__":
    unittest.main()
