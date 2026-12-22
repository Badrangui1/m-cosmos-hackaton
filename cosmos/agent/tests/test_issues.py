"""Issue cards: every red/yellow item must point at the exact text in the uploaded files."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cosmos_sc import agent, locate  # noqa: E402

TODAY = date(2026, 12, 14)
MOCK_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "mock_cases", "Тусгай нөхцөл")


def review(case):
    old = os.environ.get("COSMOS_AI")
    os.environ["COSMOS_AI"] = "0"
    try:
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
            return agent.run_agent(os.path.join(MOCK_DIR, case), out, TODAY, auto_approve=True)["review"]
    finally:
        if old is None:
            os.environ.pop("COSMOS_AI", None)
        else:
            os.environ["COSMOS_AI"] = old


def card(rv, code_or_check):
    return next(c for c in rv["cards"] if code_or_check in (c["code"], c["check"]))


@unittest.skipUnless(os.path.isdir(MOCK_DIR), "mock cases not generated")
class Cards(unittest.TestCase):
    def test_case02_non_exclusive_is_a_judgement_card(self):
        """3.6 condition 2 also covers a limited number of official suppliers: the specialist
        judges it (yellow), it does not block the case (red)."""
        rv = review("02_firewall_nonexclusive_advance_xlsx")
        c = card(rv, "not_exclusive")
        self.assertEqual(c["level"], "check")
        e = c["evidence"][0]
        self.assertEqual((e["file"], e["page"]), ("Sentrix_partner_letter_NETSOL.pdf", 1))
        self.assertIn("other authorised resellers", e["text"])
        self.assertIn("ХА мэргэжилтэн", c["actions"][0])
        self.assertIn("Харьцуулалт", c["actions"][1])
        self.assertIn("ХА мэргэжилтэн үнэлж", rv["verdict"])

    def test_case02_extra_line_points_at_its_row(self):
        c = card(review("02_firewall_nonexclusive_advance_xlsx"), "check_scope")
        self.assertEqual(c["level"], "check")
        rows = [e for e in c["evidence"] if e["role"] == "Үнийн санал"]
        self.assertIn("FortiAnalyzer", rows[0]["text"])
        self.assertIn("33,600,000₮", c["answer"])                 # total without the extra line

    def test_case06_math_error_shows_the_row(self):
        c = card(review("06_card_printer_math_error_small"), "check_math")
        self.assertEqual(c["level"], "fix")
        self.assertIn("420,000.00 ₮ 1,350,000.00 ₮", c["evidence"][0]["text"])
        self.assertEqual(c["compare"][0]["need"], "1,260,000₮")

    def test_case05_expired_quote_shows_date_and_validity(self):
        c = card(review("05_mfp_wrong_territory_stale_quote"), "check_validity")
        self.assertIn("14 Хоног", c["evidence"][0]["text"])
        self.assertIn("10/20/2026", c["evidence"][0]["text"])

    def test_case09_price_rise_quotes_the_contract(self):
        c = card(review("09_corebanking_extension_tender_size_xlsx"), "price_rise")
        self.assertIn("8%", c["evidence"][0]["text"])
        self.assertIn("380,160,000₮", c["compare"][0]["need"])

    def test_every_card_has_an_action(self):
        for case in sorted(os.listdir(MOCK_DIR)):
            if not os.path.isdir(os.path.join(MOCK_DIR, case)):
                continue
            for c in review(case)["cards"]:
                with self.subTest(case=case, card=c["title"]):
                    self.assertTrue(c["actions"])


class Journal(unittest.TestCase):
    def test_clause_text_and_table_row(self):
        self.assertIn("ТУЗ", locate.clause_text("4.3"))
        self.assertIn("5,000,001–50,000,000₮", locate.clause_text("4.2", "Тусгай нөхцөл"))
        self.assertIn("Мастер гэрээтэй", locate.clause_text("9.4.3"))


if __name__ == "__main__":
    unittest.main()
