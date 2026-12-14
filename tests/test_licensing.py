import csv
import json
import tempfile
import unittest
from pathlib import Path

from licensing import derive_activity
from smf89 import COLUMNS, extract


class TestLicensing(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.path = self.root / "evidence.csv"
        self.model = {
            "start": "2025-01-10T08:00:00", "end": "2025-01-10T10:00:00",
            "cpcs": {"C": ["L"]},
            "products": {
                "P": {"activity": {"type": "registration89", "owner": "O", "product_ids": ["PID"]}},
                "N": {"activity": {"type": "no89", "members": "ALL"}},
            },
            "registration_systems": [{"cpc": "C", "lpar": "L", "sid": "S", "system": "SYS"}],
            "registration_extract_complete": True,
        }

    def row(self, hour, start=0, stop=60, owner="O", flags="00", evidence="registered"):
        def time(h, m):
            return f"2025-01-10T{h+m//60:02}:{m%60:02}:00"
        return dict(sid="S", system="SYS", usage_start_local=time(hour,0),
                    usage_end_local=time(hour,60), recording_start_local=time(hour,start),
                    recording_end_local=time(hour,stop), evidence=evidence, owner=owner,
                    product_id="PID", usage_flags_hex=flags, tcb_seconds="0", srb_seconds="0")

    def result(self, *rows):
        with self.path.open("w", newline="") as f:
            writer=csv.DictWriter(f, COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        activity, audit = self.root / "active.csv", self.root / "audit.csv"
        derive_activity(self.path, self.model, activity, audit)
        with audit.open() as f:
            return {(r["hour"][11:13], r["product"]): (r["active"], r["reason"])
                    for r in csv.DictReader(f)}

    def test_alias_wrong_owner_zero_cpu_and_missing(self):
        rows = self.result(self.row(8), self.row(8), self.row(9, owner="WRONG"))
        self.assertEqual(rows["08","P"], ("1", "matching_registration"))
        self.assertEqual(rows["09","P"], ("0", "complete_extract_no_matching_registration"))
        self.assertEqual(rows["09","N"][0], "1")
        self.assertEqual(self.result()["08","N"], ("", "missing_recording_coverage"))

    def test_coverage_union_with_holes_and_declaration(self):
        rows = self.result(self.row(8, 0, 20, evidence="no_registration"),
                           self.row(8, 21, 60, evidence="no_registration"),
                           self.row(9, 0, 30, evidence="no_registration"),
                           self.row(9, 30, 60, evidence="no_registration"))
        self.assertEqual(rows["08","N"][0], "")
        self.assertEqual(rows["08","P"][0], "")
        self.assertEqual(rows["09","N"][0], "1")
        self.assertEqual(rows["09","P"][0], "0")
        self.model["registration_extract_complete"] = False
        self.assertEqual(self.result(self.row(8, evidence="no_registration"))["08","N"][0], "")

    def test_flags_and_no89_scope(self):
        self.model["products"]["N"]["activity"]["members"]="NONE"
        self.assertEqual(self.result(self.row(8, flags="80"))["08","P"],
                         ("", "unreviewed_registration_flags"))
        self.assertEqual(self.result(self.row(8))["08","N"][0], "0")
        self.model["products"]["N"]["activity"]["members"]=[{"cpc":"C","lpar":"BAD"}]
        with self.assertRaisesRegex(ValueError, "unknown NO89"):
            self.result(self.row(8))

    def test_binary_example(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        model=json.loads((examples/"evidence-model.json").read_text())
        extract([examples/"evidence89.rdw"], self.path)
        result=derive_activity(self.path, model, self.root/"active.csv", self.root/"audit.csv")
        self.assertEqual(result, {"active":12, "inactive":12, "unknown":0, "unmapped_evidence_rows":0})


class TestAggregateGroups(unittest.TestCase):
    def setUp(self):
        self.model = {"start":"2025-01-10T08:00:00", "end":"2025-01-10T11:00:00",
                      "cpcs":{"A":["L"],"B":["L"]},"products":{"Product":{}}, "currency":"DEMO",
                      "aggregate_groups":[{"name":"G","product":"Product","cpcs":["A","B"],
                                           "bands":[{"up_to":"100","rate":"2"},{"up_to":None,"rate":"1"}]}]}
        self.rows=[]
        for cpc, values in [("A",[80,60,50]),("B",[20,40,40])]:
            for hour, value in enumerate(values,8):
                self.rows.append({"hour":f"2025-01-10T{hour:02}:00:00","cpc":cpc,"complete":True,
                                  "product_means":{"Product":value}})

    def aggregate(self):
        from licensing import aggregate_groups
        return aggregate_groups({"hours":self.rows}, self.model)[0]

    def test_coincident_ties_second_and_marginal_tier(self):
        r=self.aggregate()
        self.assertEqual(r["observed_peak_msu"],100)
        self.assertEqual(len(r["observed_peak_hours"]),2)
        self.assertEqual(r["second_distinct_msu"],90)
        self.assertEqual(r["estimated_period_peak_charge"],200)
        self.assertEqual(r["cost_delta_if_peak_increases_one_msu"],1)
        self.assertEqual(r["savings_if_peak_decreases_one_msu"],2)

    def test_absent_product_and_entire_cpc_hour(self):
        self.rows[0]["product_means"] = {}
        self.rows.pop()
        r=self.aggregate()
        self.assertEqual(len(r["missing_hours"]),2)
        self.assertFalse(r["coverage_complete"])
        self.assertEqual(r["observed_peak_msu"],100)
        self.assertIsNone(r["estimated_period_peak_charge"])
        self.assertIsNone(r["savings_if_peak_decreases_one_msu"])
        self.assertIsNone(r["hourly"][0]["cpc_product_msu"]["A"])

    def test_empty_group_activity_and_duplicate_rows(self):
        for row in self.rows:
            row["product_means"]={}
        r=self.aggregate()
        self.assertIsNone(r["observed_peak_msu"])
        self.assertEqual(r["observed_peak_hours"],[])
        self.rows.append(self.rows[0])
        with self.assertRaisesRegex(ValueError,"duplicate capacity"):
            self.aggregate()
