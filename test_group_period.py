from copy import deepcopy
from datetime import timedelta
import unittest
import group_history
from group_report import evaluate,utc

def sample():
    h=group_history.example()
    start=utc(h["hour_utc"])
    return dict(start=start.isoformat(),end=(start+timedelta(hours=1)).isoformat(),cpc=h["cpc"],products=list(h["products"]),hours=[h])

class PeriodTests(unittest.TestCase):
    def test_gap_retains_observation(self):
        d=sample()
        d["end"]=(utc(d["end"])+timedelta(hours=1)).isoformat()
        for p in evaluate(d)["peaks"]:
            self.assertIsNone(p["complete_peak"])
            self.assertEqual(len(p["unknown_hours"]),1)
            self.assertIsNotNone(p["observed"])
    def test_two_tied_hours(self):
        d=sample()
        b=deepcopy(d["hours"][0])
        b["hour_utc"]=d["end"]
        d["hours"].append(b)
        d["end"]=(utc(d["end"])+timedelta(hours=1)).isoformat()
        for p in evaluate(d)["peaks"]:
            self.assertEqual(len(p["tied_observed_hours"]),2)
            self.assertEqual(p["observed"],p["complete_peak"])
    def test_duplicate_rejected(self):
        d=sample()
        d["hours"]*=2
        with self.assertRaises(ValueError):
            evaluate(d)
