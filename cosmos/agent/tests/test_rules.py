"""Tests for cosmos_sc.rules using the Canon case, built by hand (no file IO)."""
import os
import sys
import unittest
from dataclasses import replace
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cosmos_sc.models import Approver, Evidence, Quote, QuoteLine, Request  # noqa: E402
from cosmos_sc import rules  # noqa: E402

TODAY = date(2026, 12, 14)


def canon_request():
    return Request(
        unit="Оффис менежмент",
        purpose="Canon printer 1 өнгөт 1 харыг авах",
        requested_items=["Canon өнгөт принтер", "Canon хар принтер"],
        budget_amount=None, budgeted=None,
        preparer="Б. Номин, Захиргааны ажилтан",
        budget_reviewer="Ч. Дагвасүмбэрэл",
        procurement_reviewer="Н. Цолмонгэрэл",
    )


def canon_quote():
    lines = [
        QuoteLine(1, "Canon imageFORCE C3130", "A3 Color Multifunction Copier", 1, 23_044_900, 23_044_900, "12 сар", "Бэлэн"),
        QuoteLine(2, "Canon imageRUNNER ADVANCE DX 4935i", "A3 Monochrome Multifunction Copier", 1, 21_839_900, 21_839_900, "12 сар", "Бэлэн"),
        QuoteLine(3, "Canon Pedestal 59x69x25 /Хувилагчын модон суурь/", "", 2, 145_000, 290_000, "1 сар", "Бэлэн"),
        QuoteLine(4, "Software: Canon uniFLOW Cloud", "12-month subscription", 2, 2_014_800, 4_029_600, "12 сар", "Бэлэн"),
        QuoteLine(5, "Micard reader /Ажлын үнэмлэх уншигч/", "", 2, 1_394_000, 2_788_000, "1 сар", "Бэлэн"),
        QuoteLine(6, "uniFLOW Cloud /суурьлуулалт болон тохиргоо хийх/", "", 2, 550_000, 1_100_000, "1 сар", "Бэлэн"),
    ]
    return Quote(
        supplier="Ай Ти Зон ХХК", supplier_aliases=["ITZONE LLC", "ITZONE", "Ай Ти Зон"],
        number="044660", quote_date=date(2026, 11, 18), validity_days=14, lines=lines,
        subtotal=53_092_400, discount_pct=11.0, discount_amount=5_840_164, total=47_252_236,
        vat_included=True, payment_terms=None,
    )


def canon_letter():
    return Evidence(
        kind="distributor_letter", issuer="Canon Singapore Pte. Ltd.", issuer_is_manufacturer=True,
        beneficiary="ITZONE LLC", territory="Mongolia",
        product_categories=["Business Multifunction Device/Copier", "Smart Workspace Solutions",
                            "Laser Beam Printer", "Multifunction Laser Printer", "Scanner"],
        issued=date(2026, 4, 1), valid_until=date(2027, 3, 31), exclusive=False,
        key_quotes=["directly or through authorised distributors/resellers"],
    )


class MathTest(unittest.TestCase):
    def test_canon_ok(self):
        found = rules.check_math(canon_quote())
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].severity, "ok")

    def test_bad_line_and_total(self):
        q = canon_quote()
        q.lines[0] = replace(q.lines[0], total=23_000_000)
        q.total = 47_000_000
        sev = [f.severity for f in rules.check_math(q)]
        self.assertGreaterEqual(len(sev), 2)
        self.assertTrue(all(s == "flag" for s in sev))


class ValidityTest(unittest.TestCase):
    def test_canon_expired(self):
        f = rules.check_validity(canon_quote(), TODAY)
        self.assertEqual(f.severity, "flag")
        self.assertEqual(f.data["expires"], "2026-12-02")
        self.assertEqual(f.data["days_expired"], 12)

    def test_still_valid(self):
        self.assertEqual(rules.check_validity(canon_quote(), date(2026, 11, 30)).severity, "ok")

    def test_missing(self):
        q = canon_quote()
        q.validity_days = None
        self.assertEqual(rules.check_validity(q, TODAY).severity, "ask")


class ScopeTest(unittest.TestCase):
    def test_canon_extras(self):
        f = rules.check_scope(canon_request(), canon_quote())
        self.assertEqual(f.severity, "ask")
        self.assertEqual(f.clause, "5.3")
        self.assertEqual(f.data["matches"], {"Canon өнгөт принтер": 1, "Canon хар принтер": 2})
        self.assertEqual(f.data["extra_lines"], [3, 4, 5, 6])
        self.assertEqual(f.data["extra_subtotal"], 8_207_600)

    def test_missing_item(self):
        req = canon_request()
        req.requested_items.append("Зөөврийн компьютер laptop")
        self.assertEqual(rules.check_scope(req, canon_quote()).severity, "flag")


class MethodTest(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(rules.method_by_amount(5_000_000).data["method"], "Шууд")
        self.assertEqual(rules.method_by_amount(5_000_001).data["method"], "Харьцуулалт")
        self.assertEqual(rules.method_by_amount(300_000_000).data["method"], "Харьцуулалт")
        self.assertEqual(rules.method_by_amount(300_000_001).data["method"], "Тендер")

    def test_canon(self):
        f = rules.method_by_amount(47_252_236)
        self.assertEqual(f.data["method"], "Харьцуулалт")
        self.assertEqual(f.severity, "ok")
        self.assertEqual(f.clause, "3.1")


class ConditionTest(unittest.TestCase):
    def test_canon_medium(self):
        c = rules.classify_condition(canon_request(), canon_quote(), [canon_letter()], TODAY)
        self.assertEqual(c.condition_no, 2)
        self.assertEqual(c.condition_name, "Нийлүүлэгч хязгаарлагдмал (1 нийлүүлэгчтэй бол)")
        self.assertEqual(c.confidence, "medium")
        self.assertIn("онцгой эрх биш", c.gaps[0])
        self.assertTrue(any("магадлалтай" in r for r in c.reasons))  # uniFLOW -> Smart Workspace

    def test_exclusive_high(self):
        ev = replace(canon_letter(), exclusive=True)
        c = rules.classify_condition(canon_request(), canon_quote(), [ev], TODAY)
        self.assertEqual((c.condition_no, c.confidence), (2, "high"))

    def test_wrong_beneficiary_low(self):
        ev = replace(canon_letter(), beneficiary="Other Trading LLC")
        c = rules.classify_condition(canon_request(), canon_quote(), [ev], TODAY)
        self.assertEqual(c.confidence, "low")
        self.assertEqual(c.fallback_method, "Харьцуулалт")

    def test_expired_letter_low(self):
        c = rules.classify_condition(canon_request(), canon_quote(), [canon_letter()], date(2027, 6, 1))
        self.assertEqual(c.confidence, "low")

    def test_no_evidence(self):
        c = rules.classify_condition(canon_request(), canon_quote(), [], TODAY)
        self.assertIsNone(c.condition_no)
        self.assertEqual(c.fallback_method, "Харьцуулалт")


class JustificationTest(unittest.TestCase):
    def test_canon(self):
        req, q, ev = canon_request(), canon_quote(), [canon_letter()]
        c = rules.classify_condition(req, q, ev, TODAY)
        text = rules.draft_justification(req, q, ev, c)
        for part in ["Оффис менежмент", "Canon imageFORCE C3130", "Canon Singapore Pte. Ltd.",
                     "2026.04.01", "ITZONE LLC", "Mongolia", "2027.03.31", "3.6",
                     "Нийлүүлэгч хязгаарлагдмал", "Нотлох баримтыг хавсаргав (3.7)"]:
            self.assertIn(part, text)

    def test_no_condition(self):
        req, q = canon_request(), canon_quote()
        c = rules.classify_condition(req, q, [], TODAY)
        text = rules.draft_justification(req, q, [], c)
        self.assertIn("хангахгүй", text)
        self.assertIn("Харьцуулалт", text)


class ContractTest(unittest.TestCase):
    def test_canon(self):
        f = rules.check_contract_required(canon_quote())
        self.assertEqual(f.severity, "ask")
        self.assertTrue(f.data["required"])
        for sub in ["9.3.1", "9.3.3", "9.3.5"]:
            self.assertIn(sub, f.data["subclauses"])

    def test_advance_payment(self):
        q = canon_quote()
        q.payment_terms = "50% урьдчилгаа"
        f = rules.check_contract_required(q)
        self.assertEqual(f.severity, "ok")
        self.assertIn("9.3.6", f.data["subclauses"])


class ApproverTest(unittest.TestCase):
    def test_canon_conflict(self):
        approvers = [Approver(1, "Гүйцэтгэх захирал", "Батлах", "Баталсан"),
                     Approver(2, "Хариуцсан захирал", "Хянах", "Зөвшөөрсөн")]
        f = rules.check_approver_conflict(47_252_236, approvers)
        self.assertEqual(f.severity, "ask")
        self.assertEqual(f.data["journal_role"], "Санхүү хариуцсан захирал")

    def test_match(self):
        approvers = [Approver(1, "Санхүү хариуцсан захирал", "Батлах", "Баталсан")]
        self.assertEqual(rules.check_approver_conflict(47_252_236, approvers).severity, "ok")

    def test_bands(self):
        self.assertEqual(rules.required_approver_role(5_000_000)[0], "Нэгжийн хариуцсан газрын захирал")
        self.assertEqual(rules.required_approver_role(60_000_000)[0], "Гүйцэтгэх захирал")
        self.assertEqual(rules.required_approver_role(2_000_000_000)[1], "4.5")


class SheetLinesTest(unittest.TestCase):
    def test_canon(self):
        lines, ex, vat, incl = rules.build_sheet_lines(canon_quote())
        self.assertEqual(len(lines), 6)
        self.assertEqual((ex, vat, incl), (42_956_578.18, 4_295_657.82, 47_252_236.00))
        # lines carry the quote's own prices without VAT; the 11% discount is taken on "Дүн"
        line_sum = round(sum(l.total_ex_vat for l in lines), 2)
        self.assertEqual(round(line_sum * 0.89, 2), ex)
        self.assertEqual(round(ex + vat, 2), incl)
        self.assertEqual(lines[0].quality, "")                      # warranty is not a quality standard
        self.assertEqual(lines[0].unit_price_ex_vat, round(23_044_900 / 1.1, 2))
        self.assertEqual(lines[2].total_ex_vat, round(round(145_000 / 1.1, 2) * 2, 2))

    def test_group_by_value(self):
        self.assertEqual(rules.group_by_value([(1, "12 сар"), (2, "12 сар")]), "12 сар")
        self.assertEqual(rules.group_by_value([(1, "12 сар"), (2, "1 сар"), (3, "12 сар")]),
                         "12 сар (1, 3-р мөр); 1 сар (2-р мөр)")


if __name__ == "__main__":
    unittest.main()
