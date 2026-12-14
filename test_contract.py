import unittest
from pathlib import Path
from contract import forecast,report
from analyze import run
import json
import tempfile
EX=Path(__file__).parent/"examples"

class ContractTests(unittest.TestCase):
    def test_entitlement(self):
        r=report(EX/"demo-contract.json",EX/"demo-budget.csv")
        self.assertEqual(r["estimated_annual_consumption"],1425)
        self.assertEqual(r["projected_overage_charge"],562.5)
        self.assertEqual(r["contract_variance"],45)
    def test_missing_evidence_suppresses_only_affected_price(self):
        config=json.loads((EX/"model.json").read_text())
        config["products"]["Db2"]["flat_if_active"]=10
        with tempfile.TemporaryDirectory() as d:
            activity=Path(d)/"presence.csv"
            activity.write_text("\n".join(r for r in (EX/"presence.csv").read_text().splitlines() if "T00:00:00,Db2" not in r))
            result=run(EX/"published-hours.csv",config,activity,allow_unknown_activity=True)
            a,b=result["peaks"][1:]
            self.assertEqual(a["estimated_period_peak_charge"],230)
            self.assertIsNone(b["estimated_period_peak_charge"])
            self.assertTrue(result["unknown_product_hours"])
            complete=run(EX/"published-hours.csv",config,EX/"presence.csv")
            self.assertEqual(complete["peaks"][-1]["estimated_period_peak_charge"],10)
