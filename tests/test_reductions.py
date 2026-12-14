import csv
import tempfile
import unittest
from pathlib import Path

import analyze
from reductions import compare, FIELDS


class AdjustedHours(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.model={"start":"2026-01-01T00:00:00","end":"2026-01-01T03:00:00","interval_minutes":60,
                    "cpcs":{"C":["A","B"]},"products":{"P":{}},
                    "reduction_policy":{"components":["M","Z"],"cpc_components":["M","Z"],"product_components":{"P":["M"]}}}
        self.capacity,self.activity,self.reductions=(self.root/s for s in ("base.csv","presence.csv","reductions.csv"))
        self.hour = [f"2026-01-01T0{i}:00:00" for i in range(3)]
        self.write(self.capacity,("cpc","lpar","timestamp","r4ha"),[
            ("C",l,h,v) for l,values in [("A",[100,80,80]),("B",[10,30,10])] for h,v in zip(self.hour,values)])
        self.scope=[("C",l,h,"P",int(l=="A")) for l in ("A","B") for h in self.hour]
        self.write(self.activity,("cpc","lpar","hour","product","active"),self.scope)
        self.gross=analyze.run(self.capacity,self.model,self.activity)
        self.rows=[("C",l,h,r,30 if i==0 and r=="M" and l=="A" else 9 if r=="Z" else 0)
                   for l in ("A","B") for i,h in enumerate(self.hour) for r in ("M","Z")]

    def write(self,path,header,rows):
        with path.open("w",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(header)
            writer.writerows(rows)

    def result(self):
        self.write(self.reductions,FIELDS,self.rows)
        return compare(self.gross,self.model,self.reductions,self.activity)

    def test_moving_peak_tie_selective_reductions(self):
        result=self.result()
        peaks={i["product"]:i for i in result["peaks"]}
        self.assertEqual(peaks[None]["gross_peak_hours"],self.hour[:2])
        self.assertEqual(peaks[None]["adjusted_observed_peak_msu"],92)
        self.assertEqual(peaks[None]["adjusted_peak_hours"],self.hour[1:2])
        self.assertEqual(peaks["P"]["adjusted_peak_hours"],self.hour[1:])
        self.assertEqual(peaks["P"]["period_peak_reduction_msu"],20)
        for row in result["hours"]:
            self.assertEqual(row["gross_msu"],row["adjusted_msu"]+row["reduction_msu"])

    def test_missing_component_unknown_only_for_policy_that_needs_it(self):
        self.rows=[r for r in self.rows if r!=("C","B",self.hour[1],"Z",9)]
        peaks={r["product"]:r for r in self.result()["peaks"]}
        self.assertIsNone(peaks[None]["period_peak_reduction_msu"])
        self.assertTrue(peaks["P"]["adjusted_coverage_complete"])

    def test_conservation_duplicate_cross_period(self):
        for extra, msg in [(self.rows[0],"duplicate"),(("C","A","2026-01-02T00:00:00","M",1),"scope")]:
            self.rows.append(extra)
            with self.assertRaisesRegex(ValueError,msg):
                self.result()
            self.rows.pop()
        self.rows[0]=("C","A",self.hour[0],"M",99)
        with self.assertRaisesRegex(ValueError,"exceed"):
            self.result()

    def test_unknown_product_and_disagreeing_presence(self):
        self.write(self.activity,("cpc","lpar","hour","product","active"),self.scope[1:])
        with self.assertRaisesRegex(ValueError,"differs"):
            self.result()
        self.gross=analyze.run(self.capacity,self.model,self.activity,allow_unknown_activity=True)
        peaks={r["product"]:r for r in self.result()["peaks"]}
        self.assertFalse(peaks["P"]["adjusted_coverage_complete"])
        self.assertIsNone(peaks["P"]["period_peak_reduction_msu"])
