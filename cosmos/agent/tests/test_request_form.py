"""Request from the web form (request.json) with the built-in template: no task sheet upload."""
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

TODAY = date(2026, 12, 14)
MOCK = os.path.join(os.path.dirname(HERE), "mock_cases", "Тусгай нөхцөл")
C01 = os.path.join(MOCK, "01_server_exclusive_distributor")
C07 = os.path.join(MOCK, "07_ups_emergency_unbudgeted_xlsx")


def form_case(src_dir, quote, letters, form):
    d = tempfile.mkdtemp(prefix="cosmos_form_")
    shutil.copy(os.path.join(src_dir, quote), os.path.join(d, "sanal_" + quote))
    for n in letters:
        shutil.copy(os.path.join(src_dir, n), os.path.join(d, "evidence_" + n))
    with open(os.path.join(d, "request.json"), "w", encoding="utf-8") as fh:
        json.dump(form, fh, ensure_ascii=False)
    return d


def run(d):
    out = tempfile.mkdtemp(prefix="cosmos_form_out_")
    try:
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {"COSMOS_AI": "0"}):
            return agent.run_agent(d, out, TODAY, auto_approve=True), out
    finally:
        shutil.rmtree(d, ignore_errors=True)


@unittest.skipUnless(os.path.isdir(MOCK), "mock cases not generated")
class FormCases(unittest.TestCase):
    def test_form_case_matches_task_sheet_case(self):
        """Case 01 with the form instead of its task sheet gives the same result."""
        d = form_case(C01, "Uniin sanal Эм Дата.pdf", ["Vantor_certification_MDATA.pdf"],
                      {"unit": "Мэдээллийн технологи", "purpose": "Vantor server 2 серверийг авах",
                       "items": [], "budgeted": True, "budget_amount": 180000000, "preparer": "Г. Мөнхзул"})
        r, out = run(d)
        try:
            s = r["summary"]
            self.assertEqual((s["condition"][:1], s["confidence"]), ("2", "high"))
            self.assertTrue(s["approved"], s["outcome"])
            import openpyxl
            ws = openpyxl.load_workbook(r["outputs"]["sheet"]).active
            self.assertEqual(ws["D5"].value, "Мэдээллийн технологи")
            self.assertEqual(ws["D6"].value, "Vantor server 2 серверийг авах")
            self.assertEqual(ws["D36"].value, 180000000)
            self.assertNotIn("Canon", str(ws["D6"].value))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_unbudgeted_form_blocks(self):
        d = form_case(C07, "Uniin sanal Пауэр Систем.xlsx", ["Yaraltai_albanbichig_UPS.pdf"],
                      {"unit": "Мэдээллийн технологи", "purpose": "Серверийн өрөөний UPS яаралтай солих",
                       "items": ["UPS"], "budgeted": False, "budget_amount": None, "preparer": ""})
        r, out = run(d)
        shutil.rmtree(out, ignore_errors=True)
        self.assertFalse(r["summary"]["approved"])
        self.assertIn("Төсөвгүй худалдан авалт", r["summary"]["blockers"])

    def test_no_request_at_all_blocks(self):
        d = tempfile.mkdtemp(prefix="cosmos_form_")
        shutil.copy(os.path.join(C01, "Uniin sanal Эм Дата.pdf"), os.path.join(d, "sanal_q.pdf"))
        r, out = run(d)
        shutil.rmtree(out, ignore_errors=True)
        self.assertFalse(r["summary"]["approved"])


class Parsing(unittest.TestCase):
    def test_items_from_lines_or_purpose(self):
        r = inputs.request_from_dict({"unit": "МТ", "purpose": "Canon printer 1 өнгөт 1 харыг авах",
                                      "items": "", "budgeted": True, "budget_amount": "50,000,000"})
        self.assertEqual(r.requested_items, ["Canon өнгөт принтер", "Canon хар принтер"])
        self.assertEqual(r.budget_amount, 50_000_000)
        self.assertTrue(r.budget_reviewer)          # default reviewers from reviewers.json
        r = inputs.request_from_dict({"unit": "МТ", "purpose": "x", "items": "A\n\nB", "budgeted": False,
                                      "budget_amount": 5})
        self.assertEqual(r.requested_items, ["A", "B"])
        self.assertIsNone(r.budget_amount)           # Төсөвгүй ignores an amount


class Server(unittest.TestCase):
    def test_clean_request(self):
        import server
        ok, err = server.clean_request({"unit": "МТ", "purpose": "p", "budgeted": True, "budget_amount": "1 000"})
        self.assertEqual(err, "")
        self.assertEqual(ok["budget_amount"], 1000)
        self.assertTrue(server.clean_request({"unit": "", "purpose": "p", "budgeted": True})[1])
        self.assertTrue(server.clean_request({"unit": "u", "purpose": "p", "budgeted": None})[1])
        self.assertTrue(server.clean_request({"unit": "u", "purpose": "p", "budgeted": True, "budget_amount": "abc"})[1])

    def test_decision_sheet_upload_refused(self):
        import server
        tmp = tempfile.mkdtemp()
        try:
            with mock.patch.object(server, "CASES", tmp):
                with open(os.path.join(C01, "Tусгай ХА даалгавар.xlsx"), "rb") as fh:
                    body = fh.read()
                with self.assertRaises(ValueError):
                    server.store_upload("c1", "anything.xlsx", body, None)     # detected by content
                with self.assertRaises(ValueError):
                    server.store_upload("c1", "Tусгай ХА даалгавар.xlsx", b"PK", "quote")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
