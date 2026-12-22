"""The quote parser on the hackathon's own quote files (not just the team's mock cases),
plus archive search and price history."""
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

from cosmos_sc import agent, archive, inputs  # noqa: E402

HACK = os.path.join(os.path.dirname(HERE), "M Hackaton Procurement")
DIRECT = os.path.join(HACK, "Шууд даалгавар", "Шууд үнийн санал.pdf")
COMP = os.path.join(HACK, "Харьцуулалтын даалгавар")
CANON_DIR = os.path.join(HACK, "Тусгай нөхцөл даалгавар")


@unittest.skipUnless(os.path.isdir(HACK), "hackathon files not present")
class HackathonQuotes(unittest.TestCase):
    def test_direct_pdf_accounting_export(self):
        """Every word on its own line in plain text, apostrophe thousands: read via the layout."""
        q = inputs.read_quote(DIRECT)
        self.assertEqual(q.supplier, "Топика ХХК")
        self.assertEqual(q.number, "QU20546")
        self.assertEqual(len(q.lines), 4)
        self.assertEqual((q.lines[0].qty, q.lines[0].unit_price, q.lines[0].total), (10, 4000, 40000))
        self.assertEqual(q.total, 171_500)
        self.assertEqual(sum(l.total for l in q.lines), q.total)
        self.assertEqual(q.quote_date, date(2026, 9, 7))
        self.assertEqual(q.payment_terms, "Шууд төлбөр")
        self.assertEqual(q.validity_days, 0)

    def test_comparison_xlsx(self):
        q = inputs.read_quote(os.path.join(COMP, "Uniin sanal 3.xlsx"))
        self.assertEqual(q.supplier, "Төгс эвт цамхаг ХХК")
        self.assertEqual((len(q.lines), q.total, q.validity_days), (1, 46_800_000, 30))

    def test_comparison_xlsx_without_supplier_name(self):
        q = inputs.read_quote(os.path.join(COMP, "Uniin sanal 1.xlsx"))
        self.assertEqual(q.supplier, "")                      # the file has no company name
        self.assertEqual(q.total, 41_288_000)

    def test_letter_quote_with_amount_in_prose(self):
        q = inputs.read_quote(os.path.join(COMP, "Uniin sanal 2.pdf"))
        self.assertEqual(len(q.lines), 1)
        self.assertEqual(q.total, 21_506_210)
        self.assertIn("заслын ажил", q.lines[0].name)
        self.assertIsNone(q.payment_terms)                    # "төлбөрийн нөхцөлөөс ..." is not a label

    def test_canon_unchanged(self):
        q = inputs.read_quote(os.path.join(CANON_DIR, "Uniin sanal Canon.pdf"))
        self.assertEqual((q.supplier, len(q.lines), q.total), ("Ай Ти Зон ХХК", 6, 47_252_236))

    def test_missing_supplier_blocks_the_case(self):
        case = tempfile.mkdtemp(prefix="cosmos_q_")
        out = tempfile.mkdtemp(prefix="cosmos_q_out_")
        try:
            shutil.copy(os.path.join(COMP, "Uniin sanal 1.xlsx"), os.path.join(case, "sanal_1.xlsx"))
            with open(os.path.join(case, "request.json"), "w", encoding="utf-8") as fh:
                json.dump({"unit": "Оффис менежмент", "purpose": "Дотор засал", "budgeted": True}, fh)
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {"COSMOS_AI": "0"}):
                r = agent.run_agent(case, out, date(2026, 4, 25), auto_approve=True)
            self.assertTrue(any("Нийлүүлэгчийн нэр" in b for b in r["summary"]["blockers"]), r["summary"])
            self.assertTrue(any(c["check"] == "read_quote" and c["level"] == "fix" for c in r["review"]["cards"]))
        finally:
            shutil.rmtree(case, ignore_errors=True)
            shutil.rmtree(out, ignore_errors=True)


class ArchiveSearch(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="cosmos_arch_")
        for no, d, sup, amt, item, price in [
                ("ХА-2026-001", "2026-03-01", "Ай Ти Зон ХХК", 47_252_236, "Canon imageFORCE C3130", 21_000_000),
                ("ХА-2026-002", "2026-06-10", "Нетсол ХХК", 38_550_000, "Sentrix FG-200F license", 30_000_000)]:
            folder = os.path.join(self.root, no)
            os.makedirs(folder)
            with open(os.path.join(folder, "index.json"), "w", encoding="utf-8") as fh:
                json.dump({"number": no, "date": d, "supplier": sup, "supplier_aliases": [], "amount_incl_vat": amt,
                           "unit": "МТ", "purpose": "", "condition": {"name": "x"}, "discount_pct": 0,
                           "lines": [{"name": item, "qty": 1, "unit": "ш", "unit_price": price, "total": price}],
                           "sha256": {}}, fh, ensure_ascii=False)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_filters(self):
        self.assertEqual([x["number"] for x in archive.search(self.root, "ай ти зон")], ["ХА-2026-001"])
        self.assertEqual([x["number"] for x in archive.search(self.root, "imageforce")], ["ХА-2026-001"])
        self.assertEqual(len(archive.search(self.root, date_from="2026-05-01")), 1)
        self.assertEqual(len(archive.search(self.root, amount_min=40_000_000)), 1)
        self.assertEqual(len(archive.search(self.root)), 2)

    def test_price_history(self):
        line = inputs.QuoteLine(1, "Canon imageFORCE C3130", "", 1, 23_044_900, 23_044_900)
        hits = archive.price_history(self.root, [line], factor_now=0.89, before=date(2026, 12, 1))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["number"], "ХА-2026-001")
        self.assertAlmostEqual(hits[0]["change_pct"], round((23_044_900 * 0.89 / 21_000_000 - 1) * 100, 1))
        f = agent.price_finding(hits)
        self.assertEqual(f.severity, "ok")                   # -2.3%: not dearer
        line.unit_price = 30_000_000
        f = agent.price_finding(archive.price_history(self.root, [line], 1.0, date(2026, 12, 1)))
        self.assertEqual(f.severity, "ask")


if __name__ == "__main__":
    unittest.main()
