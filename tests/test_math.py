"""Checks the Python math against values the Pipeline sheet computed (Nov 2026)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import scan  # noqa: E402

CFG = json.loads((ROOT / "config.json").read_text())
A = CFG["sheet_assumptions"]

# price, rehab, arv, rent, taxes, ins, zip -> sheet E (cash flow), C (score), B (verdict)
SHEET_ROWS = [
    ((75000, 40000, 165000, 1500, 900, 1500, "36116"), 59.72204566593564, 75, "Maybe"),
    ((57000, 30000, 95000, 1150, 700, 1800, "36108"), 155.9763293228114, 30, "Pass"),
    ((119000, 30000, 160000, 1400, 1100, 1800, "36109"), -30.724076930001843, 10, "Pass"),
    ((37000, 25000, 80000, 1100, 500, 1800, "36105"), 213.80462820166576, 78, "Buy"),
]


class SheetMatch(unittest.TestCase):
    def test_rows(self):
        for args, cash_flow, score, verdict in SHEET_ROWS:
            r = scan.underwrite(*args, A)
            self.assertAlmostEqual(r["cash_flow_mo"], cash_flow, places=1)
            self.assertEqual(r["score"], score, args)
            self.assertEqual(r["verdict"], verdict, args)

    def test_excel_round(self):
        self.assertEqual(scan.excel_round(74.5), 75)
        self.assertEqual(scan.excel_round(74.49), 74)

    def test_rehab_bands(self):
        self.assertEqual(scan.rehab_for(1955, CFG), (40000, False))
        self.assertEqual(scan.rehab_for(1960, CFG), (30000, False))
        self.assertEqual(scan.rehab_for(1989, CFG), (30000, False))
        self.assertEqual(scan.rehab_for(1990, CFG), (20000, False))
        self.assertEqual(scan.rehab_for(None, CFG), (40000, True))


if __name__ == "__main__":
    unittest.main()
