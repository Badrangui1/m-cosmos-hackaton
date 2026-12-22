"""Several evidence files in one case: every file is read and judged, the strongest one
proves the condition whatever the upload order, and the rest are reported as unused."""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from cosmos_sc import agent  # noqa: E402

TODAY = date(2026, 12, 14)
MOCK = os.path.join(os.path.dirname(HERE), "mock_cases", "Тусгай нөхцөл")
C01 = os.path.join(MOCK, "01_server_exclusive_distributor")
GOOD = "Vantor_certification_MDATA.pdf"
OTHER_LETTER = os.path.join(MOCK, "04_toner_name_mismatch_master_contract", "Rikon_certification_DigitalOffice.pdf")
CONTRACT = os.path.join(MOCK, "08_atm_spare_parts_original_supplier", "Anhny_geree_ATM_2023.pdf")
NOT_EVIDENCE = os.path.join(MOCK, "03_scanner_expired_letter", "Uniin sanal Докутек.pdf")


def build_case(extra: list[tuple[str, str]]) -> str:
    """Case 01 (task, quote) plus the given (stored name, source) evidence files, web-style names."""
    d = tempfile.mkdtemp(prefix="cosmos_multi_")
    shutil.copy(os.path.join(C01, "Tусгай ХА даалгавар.xlsx"), os.path.join(d, "task_Tусгай ХА даалгавар.xlsx"))
    shutil.copy(os.path.join(C01, "Uniin sanal Эм Дата.pdf"), os.path.join(d, "sanal_Uniin sanal Эм Дата.pdf"))
    for name, src in extra:
        shutil.copy(src, os.path.join(d, name))
    return d


def run(case_dir):
    out = tempfile.mkdtemp(prefix="cosmos_multi_out_")
    try:
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {"COSMOS_AI": "0"}):
            return agent.run_agent(case_dir, out, TODAY, auto_approve=True)
    finally:
        shutil.rmtree(out, ignore_errors=True)
        shutil.rmtree(case_dir, ignore_errors=True)


@unittest.skipUnless(os.path.isdir(MOCK), "mock cases not generated")
class MultiEvidence(unittest.TestCase):
    def test_all_files_read_and_strongest_used(self):
        # names sort so the weak files come first: the good letter must still win
        r = run(build_case([("evidence_a_Rikon.pdf", OTHER_LETTER), ("evidence_b_geree.pdf", CONTRACT),
                            ("evidence_c_sanal_wrong.pdf", NOT_EVIDENCE), ("evidence_z_" + GOOD, os.path.join(C01, GOOD))]))
        reads = [s for s in r["steps"] if s["tool"] == "read_evidence"]
        self.assertEqual(len(reads), 4)
        ev = r["review"]["evidence"]
        self.assertEqual(len(ev), 4)
        used = [s for s in ev if s["used"]]
        self.assertEqual([s["file"] for s in used], ["z_" + GOOD])
        self.assertEqual(r["summary"]["confidence"], "high")
        self.assertTrue(r["summary"]["approved"], r["summary"]["outcome"])   # extra files alone do not block
        self.assertTrue(any(c["code"] == "evidence_unused" for c in r["review"]["cards"]))
        rikon = next(s for s in ev if "Rikon" in s["file"])
        self.assertIn("Ашиглаагүй", rikon["text"])
        self.assertIn("Vantor", next(s for s in r["steps"] if s["tool"] == "draft_justification")["output_summary"])

    def test_only_weak_files_blocks(self):
        r = run(build_case([("evidence_Rikon.pdf", OTHER_LETTER), ("evidence_wrong.pdf", NOT_EVIDENCE)]))
        self.assertFalse(r["summary"]["approved"])
        self.assertEqual(len(r["review"]["evidence"]), 2)
        self.assertFalse(any(s["used"] for s in r["review"]["evidence"]))

    def test_broken_file_is_reported_and_blocks(self):
        d = build_case([("evidence_" + GOOD, os.path.join(C01, GOOD))])
        with open(os.path.join(d, "evidence_broken.pdf"), "wb") as fh:
            fh.write(b"not a pdf")
        r = run(d)
        broken = next(s for s in r["review"]["evidence"] if s["file"] == "broken.pdf")
        self.assertEqual(broken["level"], "flag")
        self.assertFalse(r["summary"]["approved"])


class Uploads(unittest.TestCase):
    def setUp(self):
        import server
        self.server = server
        self.tmp = tempfile.mkdtemp(prefix="cosmos_up_")
        self.patch = mock.patch.object(server, "CASES", self.tmp)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def names(self):
        return sorted(os.listdir(os.path.join(self.tmp, "c1")))

    def test_many_evidence_files_kept(self):
        for n in ("a.pdf", "b.pdf", "c.pdf"):
            self.server.store_upload("c1", n, b"%PDF-1.4", "evidence")
        self.assertEqual(self.names(), ["evidence_a.pdf", "evidence_b.pdf", "evidence_c.pdf"])

    def test_evidence_must_be_pdf(self):
        with self.assertRaises(ValueError):
            self.server.store_upload("c1", "x.xlsx", b"PK", "evidence")

    def test_quote_section_replaces_old_quote(self):
        self.server.store_upload("c1", "q1.pdf", b"%PDF", "quote")
        self.server.store_upload("c1", "q2.pdf", b"%PDF", "quote")
        self.assertEqual(self.names(), ["sanal_q2.pdf"])

    def test_dropped_second_quote_pdf_becomes_evidence(self):
        self.server.store_upload("c1", "Uniin sanal 1.pdf", b"%PDF", None)
        self.server.store_upload("c1", "Uniin sanal 2.pdf", b"%PDF", None)
        self.assertEqual(len([n for n in self.names() if n.startswith("sanal_")]), 1)
        self.assertEqual(len([n for n in self.names() if n.startswith("evidence_")]), 1)


if __name__ == "__main__":
    unittest.main()
