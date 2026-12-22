"""Tests for Part A (cosmos_sc.inputs) against the real special-conditions case files.

Run from agent/:  py -m unittest tests.test_inputs -v
"""
import glob
import os
import unittest
from datetime import date

from cosmos_sc.inputs import (check_budget, check_master_contract, get_request,
                              lookup_approvers, read_evidence, read_quote)
from cosmos_sc.models import Request

CASE = os.path.join(os.path.dirname(__file__), "..", "..", "M Hackaton Procurement", "Тусгай нөхцөл даалгавар")
TASK = glob.glob(os.path.join(CASE, "261207*.xlsx"))[0]          # Latin "T" in the file name
QUOTE = os.path.join(CASE, "Uniin sanal Canon.pdf")
LETTER = os.path.join(CASE, "Letter of Certification_ITZone  (Canon).pdf")


class TestRequest(unittest.TestCase):
    def test_canon_request(self):
        r = get_request(TASK)
        self.assertEqual(r.unit, "Оффис менежмент")
        self.assertEqual(r.purpose, "Canon printer 1 өнгөт 1 харыг авах")
        self.assertEqual(r.requested_items, ["Canon өнгөт принтер", "Canon хар принтер"])
        self.assertIsNone(r.budget_amount)
        self.assertIsNone(r.budgeted)
        self.assertEqual(r.budget_reviewer, "Ч. Дагвасүмбэрэл")
        self.assertEqual(r.procurement_reviewer, "Н. Цолмонгэрэл")
        self.assertEqual(r.preparer, "Б. Номин, Захиргааны ажилтан")


class TestQuote(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q = read_quote(QUOTE)

    def test_header(self):
        q = self.q
        self.assertEqual(q.supplier, "Ай Ти Зон ХХК")
        for alias in ("ITZONE LLC", "ITZONE", "Ай Ти Зон"):
            self.assertIn(alias, q.supplier_aliases)
        self.assertEqual(q.number, "044660")
        self.assertEqual(q.quote_date, date(2026, 11, 18))
        self.assertEqual(q.validity_days, 14)
        self.assertEqual(q.signer, "Г. Алтаншагай")
        self.assertIsNone(q.payment_terms)
        self.assertTrue(q.vat_included)

    def test_lines(self):
        expected = [  # no, name, qty, unit_price, total, warranty, delivery
            (1, "Canon imageFORCE C3130", 1, 23_044_900, 23_044_900, "12 сар", "Бэлэн"),
            (2, "Canon imageRUNNER ADVANCE DX 4935i", 1, 21_839_900, 21_839_900, "12 сар", "Бэлэн"),
            (3, "Canon Pedestal 59x69x25 /Хувилагчын модон суурь/", 2, 145_000, 290_000, "1 сар", "Бэлэн"),
            (4, "Software: Canon uniFLOW Cloud", 2, 2_014_800, 4_029_600, "12 сар", "Бэлэн"),
            (5, "Micard reader /Ажлын үнэмлэх уншигч/", 2, 1_394_000, 2_788_000, "1 сар", "Бэлэн"),
            (6, "uniFLOW Cloud /суурьлуулалт болон тохиргоо хийх/", 2, 550_000, 1_100_000, "1 сар", "Бэлэн"),
        ]
        self.assertEqual(len(self.q.lines), 6)
        for line, (no, name, qty, price, total, warranty, delivery) in zip(self.q.lines, expected):
            with self.subTest(no=no):
                self.assertEqual(line.no, no)
                self.assertEqual(line.name, name)
                self.assertEqual(line.qty, qty)
                self.assertEqual(line.unit_price, price)
                self.assertEqual(line.total, total)
                self.assertEqual(line.warranty, warranty)
                self.assertEqual(line.delivery, delivery)

    def test_spec(self):
        spec1 = self.q.lines[0].spec.splitlines()
        self.assertEqual(spec1[0], "- Functions: Print, Copy, Scan")
        self.assertEqual(spec1[-1], "- Delivery, installation included")
        self.assertEqual(len(spec1), 13)
        self.assertIn("Subscription Period: 12 Months", self.q.lines[3].spec)
        self.assertEqual(self.q.lines[2].spec, "")

    def test_totals(self):
        q = self.q
        self.assertEqual(q.subtotal, 53_092_400)
        self.assertEqual(q.discount_pct, 11)
        self.assertEqual(q.discount_amount, 5_840_164)
        self.assertEqual(q.total, 47_252_236)
        self.assertEqual(sum(l.total for l in q.lines), q.subtotal)


class TestEvidence(unittest.TestCase):
    def test_canon_letter(self):
        e = read_evidence(LETTER)
        self.assertEqual(e.kind, "distributor_letter")
        self.assertEqual(e.issuer, "Canon Singapore Pte. Ltd.")
        self.assertTrue(e.issuer_is_manufacturer)
        self.assertEqual(e.beneficiary, "ITZONE LLC")
        self.assertEqual(e.territory, "Mongolia")
        self.assertEqual(e.issued, date(2026, 4, 1))
        self.assertEqual(e.valid_until, date(2027, 3, 31))
        self.assertFalse(e.exclusive)   # "exclusively" refers to Canon Singapore, not ITZONE
        for cat in ("Business Multifunction Device/Copier", "Smart Workspace Solutions",
                    "Laser Beam Printer", "Paper"):
            self.assertIn(cat, e.product_categories)
        self.assertEqual(len(e.product_categories), 32)
        self.assertTrue(2 <= len(e.key_quotes) <= 3)
        flat = " ".join(open_text(LETTER).split())
        for kq in e.key_quotes:
            self.assertLess(len(kq.split()), 15)
            self.assertIn(kq, flat)       # verbatim


def open_text(path):
    from pypdf import PdfReader
    return "\n".join(p.extract_text() for p in PdfReader(path).pages)


def _request(**kw):
    base = dict(unit="Оффис менежмент", purpose="Canon printer 1 өнгөт 1 харыг авах",
                requested_items=["Canon өнгөт принтер", "Canon хар принтер"], budget_amount=None,
                budgeted=None, preparer="Б. Номин, Захиргааны ажилтан",
                budget_reviewer="Ч. Дагвасүмбэрэл", procurement_reviewer="Н. Цолмонгэрэл")
    base.update(kw)
    return Request(**base)


class TestBudget(unittest.TestCase):
    def test_canon_no_budget_asks(self):
        f = check_budget(_request(), 47_252_236)
        self.assertEqual(f.check, "check_budget")
        self.assertEqual(f.severity, "ask")
        self.assertEqual(f.clause, "4.3")
        self.assertIn("НИЙТ ТӨСӨВТ ДҮН", f.message)
        self.assertIn("7.2", f.message)

    def test_over_budget_flags(self):
        f = check_budget(_request(budget_amount=40_000_000), 47_252_236)
        self.assertEqual(f.severity, "flag")

    def test_mock_line_ok(self):
        f = check_budget(_request(purpose="Оффисын ширээ сандал", requested_items=[]), 10_000_000)
        self.assertEqual(f.severity, "ok")


class TestMasterContract(unittest.TestCase):
    def test_canon_copier_ok(self):
        f = check_master_contract("Ай Ти Зон ХХК", "Хувилагч, принтер")
        self.assertEqual((f.check, f.severity, f.clause), ("check_master_contract", "ok", "9.4.3"))

    def test_toner_other_supplier_flags(self):
        self.assertEqual(check_master_contract("ITZONE LLC", "Принтерийн хор").severity, "flag")

    def test_toner_same_supplier_ok(self):
        self.assertEqual(check_master_contract("print solution llc", "toner").severity, "ok")


class TestApprovers(unittest.TestCase):
    def test_canon_47m(self):
        req = _request()
        a = lookup_approvers(47_252_236, "Оффис менежмент", "Тусгай нөхцөл", req)
        rows = {(x.role, x.sheet_row) for x in a}
        # Office Management: the HR director is the unit's responsible director (slide 9)
        self.assertNotIn("Хариуцсан захирал", [x.role for x in a])
        self.assertIn(("ХН хариуцсан захирал", "Баталсан"), rows)
        self.assertIn(("Газрын удирдлага", "Зөвшөөрсөн"), rows)
        self.assertIn(("Хэлтсийн удирдлага", "Зөвшөөрсөн"), rows)
        self.assertNotIn("Маркетингийн газрын захирал", [x.role for x in a])
        named = {x.sheet_row: x.name for x in a if x.name}
        self.assertEqual(named, {"Төсөв хянасан": "Ч. Дагвасүмбэрэл",
                                 "ХА хянасан": "Н. Цолмонгэрэл",
                                 "Бэлтгэсэн": "Б. Номин, Захиргааны ажилтан"})
        self.assertEqual(len(a), 6)

    def test_other_unit_keeps_responsible_director(self):
        a = lookup_approvers(47_252_236, "Мэдээллийн технологи", "Тусгай нөхцөл", _request())
        self.assertIn(("Хариуцсан захирал", "Баталсан"), {(x.role, x.sheet_row) for x in a})

    def test_3m_office(self):
        a = lookup_approvers(3_000_000, "Оффис менежмент", "Шууд", _request())
        approve = sorted(x.role for x in a if x.sheet_row == "Баталсан")
        self.assertEqual(approve, ["ХН хариуцсан захирал", "Хэлтсийн удирдлага"])
        self.assertFalse([x for x in a if x.sheet_row == "Зөвшөөрсөн"])
        self.assertEqual(len(a), 5)

    def test_board_over_1b(self):
        a = lookup_approvers(1_500_000_000, "Мэдээллийн технологи", "Тусгай нөхцөл", _request())
        self.assertTrue(any(x.role.startswith("ТУЗ") for x in a))


if __name__ == "__main__":
    unittest.main()
