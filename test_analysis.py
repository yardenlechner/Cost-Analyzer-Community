import csv
import json
import tempfile
import unittest
from pathlib import Path
from analyze import run, tariff
from decimal import Decimal

EX = Path(__file__).parent / "examples"

class AnalysisTests(unittest.TestCase):
    def test_published_product_peaks(self):
        result = run(EX/"published-hours.csv",json.loads((EX/"model.json").read_text()),EX/"presence.csv")
        by_product = {p["product"]:p for p in result["peaks"]}
        self.assertEqual(by_product["zOS"]["peak_msu"],130)
        self.assertEqual(by_product["zOS"]["estimated_period_peak_charge"],230)
        self.assertEqual(by_product["Db2"]["peak_msu"],75)
        self.assertEqual(by_product["Db2"]["hours"],["2025-01-01T01:00:00"])

    def test_published_quarter_hours_and_missing(self):
        config = dict(start="2025-01-01T20:00",end="2025-01-01T21:00",interval_minutes=15,cpcs={"C":["A"]})
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"intervals.csv"
            header="cpc,lpar,timestamp,r4ha\n"
            data=[f"C,A,2025-01-01T20:{m:02d},{v}\n" for m,v in zip((0,15,30,45),(53,53,52,50))]
            p.write_text(header+"".join(data)+data[0])
            result=run(p,config)
            self.assertEqual(result["peaks"][0]["peak_msu"],52)
            self.assertEqual(result["duplicates"],1)
            p.write_text(header+"".join(data[:-1]))
            result=run(p,config)
            self.assertIsNone(result["peaks"][0]["peak_msu"])
            self.assertFalse(result["peaks"][0]["coverage_complete"])
            p.write_text(header+"".join(data)+data[0].replace(",53",",50"))
            with self.assertRaisesRegex(ValueError,"conflicting duplicate"):
                run(p,config)

    def test_invalid_pricing_bands(self):
        with self.assertRaises(ValueError):
            tariff(Decimal(5),[{"up_to":10,"rate":2}])

    def test_duplicate_member_slots_preserve_decimal_scale_and_duration(self):
        config = dict(start="2025-01-01T00:00", end="2025-01-01T01:00", interval_minutes=60,
                      cpcs={"C1": ["A"], "C2": ["A"]})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "intervals.csv"
            original = ("cpc,lpar,timestamp,r4ha,duration_seconds\n"
                        "C2,A,2025-01-01T00:00,8,3600\n"
                        "C1,A,2025-01-01T00:00,5.0,3599.75\n"
                        "C1,A,2025-01-01T00:00,5.00,3599.75\n")
            path.write_text(original)
            result = run(path, config)
            self.assertEqual([str(row["lpar_means"]["A"]) for row in result["hours"]], ["5.00", "8"])
            self.assertEqual((result["duplicates"], result["subsecond_duration_adjustments"]), (1, 1))
            path.write_text(original + "C1,A,2025-01-01T00:00,5,3599.50\n")
            with self.assertRaisesRegex(ValueError, "conflicting duplicate interval duration"):
                run(path, config)

    def test_partial_interval_duration_is_rejected(self):
        config=dict(start="2025-01-01T00:00",end="2025-01-01T01:00",interval_minutes=60,cpcs={"C":["A"]})
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"one.csv"
            for duration in ("900.0", "3599", "3601"):
                with self.subTest(duration=duration):
                    p.write_text("cpc,lpar,timestamp,r4ha,duration_seconds\nC,A,2025-01-01T00:00,120," + duration + "\n")
                    with self.assertRaisesRegex(ValueError, "partial"):
                        run(p, config)

    def test_missing_lpar_suppresses_pricing(self):
        with tempfile.TemporaryDirectory() as d:
            config=json.loads((EX/"model.json").read_text())
            p=Path(d)/"missing.csv"
            data=(EX/"published-hours.csv").read_text().splitlines()
            p.write_text("\n".join(data[:-1])+"\n")
            result=run(p,config,EX/"presence.csv")
            zos=next(row for row in result["peaks"] if row["product"]=="zOS")
            self.assertFalse(zos["coverage_complete"])
            self.assertIsNone(zos["estimated_period_peak_charge"])
            self.assertEqual(len(result["missing"]),1)
