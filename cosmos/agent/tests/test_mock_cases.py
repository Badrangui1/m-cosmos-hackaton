"""Regression tests on the 10 mock special-conditions cases (mock_cases/Тусгай нөхцөл)
plus unit tests for the parser/rule fixes those cases drove."""
import glob
import json
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cosmos_sc import inputs, rules  # noqa: E402
from cosmos_sc.agent import find_case_files  # noqa: E402
from cosmos_sc.models import Evidence, Quote, QuoteLine  # noqa: E402

TODAY = date(2026, 12, 14)
MOCK_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "mock_cases", "Тусгай нөхцөл")


def _quote(supplier, aliases=(), total=0.0, lines=()):
    return Quote(supplier=supplier, supplier_aliases=list(aliases), number="", quote_date=TODAY,
                 validity_days=30, lines=list(lines), subtotal=total, discount_pct=0, discount_amount=0,
                 total=total, vat_included=True, payment_terms="", signer="")


@unittest.skipUnless(os.path.isdir(MOCK_DIR), "mock cases not generated")
class MockCases(unittest.TestCase):
    def test_condition_and_confidence(self):
        cases = sorted(d for d in glob.glob(os.path.join(MOCK_DIR, "*")) if os.path.isdir(d))
        self.assertEqual(len(cases), 10)
        for d in cases:
            with self.subTest(case=os.path.basename(d)):
                exp = json.load(open(os.path.join(d, "expected.json"), encoding="utf-8"))
                task, quotes, evid = find_case_files(d)
                req = inputs.get_request(task)
                quote = inputs.read_quote(quotes[0])
                self.assertTrue(quote.supplier)
                self.assertTrue(quote.lines)
                ev = [inputs.read_evidence(p) for p in evid]
                cond = rules.classify_condition(req, quote, ev, TODAY)
                self.assertEqual(cond.condition_no, exp["condition_no"])
                self.assertEqual(cond.confidence, exp["confidence"])
                self.assertEqual(rules.method_by_amount(quote.total).data["method"], exp["method_by_amount"])


class Fixes(unittest.TestCase):
    def test_bank_like_supplier_name_is_kept(self):
        lines = ["СЕКЬЮР БАНКИНГ ХХК", "Секьюр Банкинг ХХК, Чингисийн өргөн чөлөө-24"]
        supplier, _ = inputs._supplier_from_text(lines, "\n".join(lines))
        self.assertEqual(supplier, "Секьюр Банкинг ХХК")

    def test_client_bank_is_skipped(self):
        supplier, _ = inputs._supplier_from_text(["М Банк ХК", "Ай Ти Зон ХХК"], "")
        self.assertEqual(supplier, "Ай Ти Зон ХХК")

    def test_multiline_row_with_tail_on_one_line(self):
        tokens = ["1", "Kyoden TASKalfa 3554ci color", "multifunction copier", "- A3 color, 35 ppm",
                  "12 сар Бэлэн 2 10,450,000.00 ₮ 20,900,000.00 ₮",
                  "2 Хувилагчийн суурь тавиур 1 сар Бэлэн 2 180,000.00 ₮ 360,000.00 ₮"]
        lines = inputs._parse_lines(tokens)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].name, "Kyoden TASKalfa 3554ci color multifunction copier")
        self.assertEqual(lines[0].spec, "- A3 color, 35 ppm")
        self.assertEqual((lines[0].qty, lines[0].total, lines[0].warranty), (2, 20_900_000, "12 сар"))

    def test_duration_is_not_a_quantity(self):
        self.assertEqual(inputs._derive_items("Core banking гэрээг 12 сараар сунгах"),
                         ["Core banking гэрээг 12 сараар сунгах"])

    def test_transliterated_name_match(self):
        q = _quote("Гринтек Мониторинг ХХК")
        self.assertTrue(rules._same_company("GreenTech Monitoring LLC", q))
        self.assertFalse(rules._same_company("DIGITAL OFFICE LLC", _quote("Оффис Тек ХХК", ["OFFICETEK LLC"])))

    def test_server_line_in_schedule(self):
        ev = Evidence(kind="exclusivity", issuer="Vantor Systems Singapore Pte. Ltd.", issuer_is_manufacturer=True,
                      beneficiary="MDATA LLC", territory="Mongolia", product_categories=["Rack Server"],
                      issued=TODAY, valid_until=date(2027, 2, 9), exclusive=True, key_quotes=[])
        line = QuoteLine(1, "Vantor PowerNode R750 server", "", 2, 1, 2, "36 сар", "Бэлэн")
        req = inputs.Request(unit="МТ", purpose="Vantor server 2 серверийг авах",
                             requested_items=["Vantor server (2 ш)"], budget_amount=None, budgeted=None,
                             preparer="", budget_reviewer="", procurement_reviewer="")
        ok, _, gaps = rules._check_distributor(ev, req, _quote("Эм Дата ХХК", ["MDATA LLC"], 2, [line]), TODAY)
        self.assertTrue(ok, gaps)

    def test_extension_price_cap(self):
        ev = Evidence(kind="original_contract", issuer="Финкор Технологи ХХК", issuer_is_manufacturer=False,
                      beneficiary="Финкор Технологи ХХК", territory="", product_categories=[], issued=None,
                      valid_until=date(2026, 12, 31), exclusive=False, key_quotes=[],
                      price_cap_pct=8, previous_amount=352_000_000)
        req = inputs.Request(unit="МТ", purpose="гэрээг нэмэлт гэрээгээр сунгах", requested_items=[],
                             budget_amount=None, budgeted=None,
                             preparer="", budget_reviewer="", procurement_reviewer="")
        cond = rules.classify_condition(req, _quote("Финкор Технологи ХХК", total=418_100_000), [ev], TODAY)
        self.assertEqual(cond.condition_no, 4)
        self.assertIn("18.8%", cond.gaps[0])


if __name__ == "__main__":
    unittest.main()
