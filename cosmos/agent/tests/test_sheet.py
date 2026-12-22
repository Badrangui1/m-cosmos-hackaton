"""fill_sheet on the real template with a hand-built Decision (no inputs/rules imports).

Run from agent/:  py -m unittest tests.test_sheet -v
"""
import os
import re
import sys
import tempfile
import unittest
import warnings
import zipfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from cosmos_sc.models import (Approver, ConditionResult, Decision, Evidence, Finding,  # noqa: E402
                              Quote, QuoteLine, Request, SheetLine)
from cosmos_sc.sheet import checkbox_map, fill_sheet  # noqa: E402

TEMPLATE = os.path.join(HERE, "..", "..", "M Hackaton Procurement", "Тусгай нөхцөл даалгавар",
                        "261207 Tусгай ХА даалгавар.xlsx")  # Latin "T"


def canon_decision() -> Decision:
    request = Request(unit="Оффис менежмент", purpose="Canon printer 1 өнгөт 1 харыг авах",
                      requested_items=["Canon өнгөт принтер", "Canon хар принтер"],
                      budget_amount=None, budgeted=True,
                      preparer="Б. Номин, Захиргааны ажилтан", budget_reviewer="Ч. Дагвасүмбэрэл",
                      procurement_reviewer="Н. Цолмонгэрэл")
    names = ["Canon imageFORCE C3130", "Canon imageFORCE 6160", "Тонер C-EXV 65 Bk",
             "Тонер C-EXV 65 C", "Тонер C-EXV 65 M", "Тонер C-EXV 65 Y"]
    totals = [20_000_000.0, 15_000_000.0, 2_000_000.0, 2_000_000.0, 2_000_000.0, 1_956_578.18]
    lines = [SheetLine(name=n, spec=f"{n} техникийн үзүүлэлт", quality="Үйлдвэрийн стандарт",
                       unit="ш", qty=1, unit_price_ex_vat=t, total_ex_vat=t) for n, t in zip(names, totals)]
    quote = Quote(supplier="Ай Ти Зон ХХК", supplier_aliases=["ITZONE LLC"], number="044660",
                  quote_date=date(2026, 12, 1), validity_days=30,
                  lines=[QuoteLine(no=i + 1, name=n, spec="", qty=1, unit_price=0, total=0) for i, n in enumerate(names)],
                  subtotal=53_092_400.0, discount_pct=11.0, discount_amount=5_840_164.0, total=47_252_236.0,
                  payment_terms=None)
    evidence = [Evidence(kind="distributor_letter", issuer="Canon Singapore Pte. Ltd.", issuer_is_manufacturer=True,
                         beneficiary="ITZONE LLC", territory="Mongolia", product_categories=["Office imaging"],
                         issued=date(2026, 1, 1), valid_until=date(2026, 12, 31), exclusive=False, key_quotes=[])]
    cond = ConditionResult(condition_no=2, condition_name="Нийлүүлэгч хязгаарлагдмал (1 нийлүүлэгчтэй бол)",
                           confidence="medium", reasons=["Canon-ы албан ёсны борлуулагч"],
                           gaps=["Онцгой эрх гэж заагаагүй"], fallback_method="Харьцуулалт")
    approvers = [
        Approver(order=1, role="Гүйцэтгэх захирал", action="Батлах", sheet_row="Баталсан"),
        Approver(order=2, role="Захиалагч нэгжийн захирал", action="Хянах", sheet_row="Зөвшөөрсөн"),
        Approver(order=None, role="Санхүүгийн нэгж", action="Хянах", sheet_row="Төсөв хянасан", name="Ч. Дагвасүмбэрэл"),
        Approver(order=None, role="Худалдан авалтын нэгж", action="Хянах", sheet_row="ХА хянасан", name="Н. Цолмонгэрэл"),
        Approver(order=None, role="Захиргааны ажилтан", action="Бэлтгэх", sheet_row="Бэлтгэсэн", name="Б. Номин"),
    ]
    findings = [
        Finding("check_math", "ok", "Тооцоо зөв."),
        Finding("check_budget", "ask", "Төсөвт дүн хоосон байна.", "3.2"),
        Finding("check_contract_required", "flag", "Гэрээ байгуулах шаардлагатай.", "9.3.1"),
    ]
    return Decision(request=request, quote=quote, evidence=evidence, condition=cond,
                    justification="Canon Singapore-оос олгосон итгэмжлэлээр Ай Ти Зон ХХК нь Монголд "
                                  "Canon бүтээгдэхүүний албан ёсны борлуулагч.\nЖурам 3.6-ийн 2-р нөхцөл.",
                    sheet_lines=lines, amount_ex_vat=42_956_578.18, vat=4_295_657.82,
                    amount_incl_vat=47_252_236.0, payment_terms="", delivery="Бэлэн", warranty="12 сар",
                    approvers=approvers, findings=findings, decision_date=date(2026, 12, 14))


@unittest.skipUnless(os.path.exists(TEMPLATE), "template not found")
class FillSheetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, "out.xlsx")
        fill_sheet(TEMPLATE, canon_decision(), cls.out)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import openpyxl
            wb = openpyxl.load_workbook(cls.out, data_only=True)
        cls.ws = wb.active
        cls.zip = zipfile.ZipFile(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.zip.close()
        cls.tmp.cleanup()

    def test_header(self):
        self.assertEqual(self.ws["D5"].value, "Оффис менежмент")
        self.assertEqual(self.ws["D7"].value, "Ай Ти Зон ХХК")
        self.assertEqual(self.ws["D8"].value.date(), date(2026, 12, 14))

    def test_lines_and_totals(self):
        self.assertEqual(self.ws["C12"].value, "Canon imageFORCE C3130")
        self.assertEqual(self.ws["C17"].value, "Тонер C-EXV 65 Y")
        self.assertAlmostEqual(self.ws["I18"].value, 42_956_578.18, places=2)
        self.assertAlmostEqual(self.ws["I19"].value, 4_295_657.82, places=2)
        self.assertAlmostEqual(self.ws["I20"].value, 47_252_236.0, places=2)
        self.assertAlmostEqual(self.ws["D37"].value, 47_252_236.0, places=2)

    def test_text_fields(self):
        self.assertIn("Canon Singapore", self.ws["B30"].value)
        self.assertEqual(self.ws["D33"].value, "Дутуу: нийлүүлэгчээс тодруулах")
        self.assertEqual(self.ws["D36"].value, "Дутуу: нэгжээс тодруулах")
        self.assertIn("Ч. Дагвасүмбэрэл", self.ws["D43"].value)
        self.assertIn("Гүйцэтгэх захирал", self.ws["D41"].value)
        self.assertIn("☑", self.ws["F24"].value)
        self.assertIn("9.3.1", self.ws["K33"].value)
        self.assertIn("АГЕНТЫН ТЭМДЭГЛЭЛ", self.ws["B50"].value)

    def test_checkbox_mapping_and_checked(self):
        with zipfile.ZipFile(TEMPLATE) as z:
            files = {n: z.read(n) for n in z.namelist()}
        rows = {b["row"]: b["ctrl_prop"] for b in checkbox_map(files) if b["col"] == "B"}
        self.assertEqual(sorted(rows), [23, 24, 25, 26, 27])
        checked = [n for n in self.zip.namelist()
                   if n.startswith("xl/ctrlProps/") and b'checked="Checked"' in self.zip.read(n)]
        self.assertIn(rows[24], checked)                          # condition 2
        for r in (23, 25, 26, 27):
            self.assertNotIn(rows[r], checked)
        self.assertIn(b"<x:Checked>1</x:Checked>", self.zip.read("xl/drawings/vmlDrawing1.vml"))

    def test_package_parts_survive(self):
        names = self.zip.namelist()
        self.assertEqual(len([n for n in names if n.startswith("xl/ctrlProps/")]), 11)
        for part in ("xl/drawings/drawing1.xml", "xl/drawings/vmlDrawing1.vml",
                     "xl/externalLinks/externalLink1.xml", "xl/printerSettings/printerSettings1.bin"):
            self.assertIn(part, names)
        self.assertNotIn("xl/calcChain.xml", names)
        self.assertIn(b'fullCalcOnLoad="1"', self.zip.read("xl/workbook.xml"))
        with zipfile.ZipFile(TEMPLATE) as z:   # untouched parts byte-identical
            self.assertEqual(z.read("xl/drawings/drawing1.xml"), self.zip.read("xl/drawings/drawing1.xml"))
        self.assertTrue(re.search(rb"<controls>", self.zip.read("xl/worksheets/sheet1.xml")))

    def test_more_than_six_lines_are_aggregated(self):
        d = canon_decision()
        extra = d.sheet_lines[-1]
        d.sheet_lines = d.sheet_lines + [extra]
        out = os.path.join(self.tmp.name, "seven.xlsx")
        fill_sheet(TEMPLATE, d, out)
        import openpyxl
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ws = openpyxl.load_workbook(out, data_only=True).active
        self.assertEqual(ws["C17"].value, "Бусад (2 мөр)")
        self.assertAlmostEqual(ws["I17"].value, 2 * extra.total_ex_vat, places=2)


if __name__ == "__main__":
    unittest.main()
