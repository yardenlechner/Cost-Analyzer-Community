"""Offline checks against small checked-in captures with controlled counterexamples."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import monthly
import validation_engine as engine

EX = Path(__file__).resolve().parent / "examples"
INPUTS = [EX / "synthetic70.rdw", EX / "evidence89.rdw"]
MODEL = EX / "mvm-model.json"
MAP = EX / "synthetic70-map.csv"


def statuses(report):
    return {row["code"]: row["status"] for row in report["checks"]}


class SiteEngineTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "case.json"

    def write(self, obj):
        self.path.write_text(json.dumps(obj))
        return self.path

    def test_observed_peaks_and_limits(self):
        report = engine.run(INPUTS, str(MODEL), MAP)
        json.dumps(report, allow_nan=False)
        metrics = report["metrics"]
        self.assertEqual((metrics["records_read"], metrics["intervals"], metrics["registrations"]), (60, 48, 12))
        self.assertGreaterEqual(metrics["seconds"], 0)
        status = statuses(report)
        for code in ("MODEL_BUILD", "REGISTRATION_MAPPING", "HOURLY_TOTALS", "MONTHLY_PEAKS", "HOURLY_LAC"):
            self.assertEqual(status[code], "PASS", report)
        self.assertEqual(status["MODEL_COVERAGE"], "WARNING")
        for code in ("EXTERNAL_REFERENCE", "SCRT_REFERENCE", "MONTHLY_REFERENCE", "R4HA_REBUILD"):
            self.assertEqual(status[code], "NOT_TESTED")
        peaks = {(p["cpc"], p["product"]): p for p in metrics["peaks"]}
        self.assertEqual([peaks[c, "DEMO-REGISTERED"]["peak_msu"] for c in ("CPC-A", "CPC-B")], ["155", "85"])
        self.assertEqual(peaks["CPC-B", None]["peak_msu"], "107")
        self.assertEqual(len(peaks["CPC-B", "DEMO-DECLARED"]["hours"]), 4)

    def test_no_build_after_failed_scan_or_in_scan_only_mode(self):
        self.path.write_bytes(b"broken")
        with patch.object(engine.cost_analyzer, "build") as build:
            failed = engine.run([self.path], MODEL, MAP)
            self.assertEqual(statuses(failed)["RDW_BOUNDARIES"], "FAIL")
            for result in (failed, engine.run(INPUTS, MODEL, MAP, full=False), engine.run(INPUTS, mapping=MAP)):
                self.assertTrue(all(statuses(result)[code] == "NOT_TESTED" for code in engine.CODES))
            build.assert_not_called()

    def test_bad_model_and_missing_activity_evidence(self):
        failed = engine.run(INPUTS, self.write({}), MAP)
        self.assertEqual(statuses(failed)["MODEL_BUILD"], "FAIL")
        self.assertEqual(statuses(failed)["MONTHLY_PEAKS"], "NOT_TESTED")
        report = engine.run(INPUTS[:1], MODEL, MAP)
        self.assertEqual(statuses(report)["HOURLY_TOTALS"], "NOT_TESTED")
        self.assertEqual(statuses(report)["REGISTRATION_MAPPING"], "NOT_TESTED")
        self.assertTrue(all(p["product"] is None for p in report["metrics"]["peaks"]))

    def test_registration_mismatch(self):
        config = json.loads(MODEL.read_bytes())
        first, second = config["registration_systems"][:2]
        first["lpar"], second["lpar"] = second["lpar"], first["lpar"]
        report = engine.run(INPUTS, self.write(config), MAP)
        self.assertEqual(statuses(report)["REGISTRATION_MAPPING"], "FAIL")

    def test_native_writer_targets_constrain_registration_without_sid_map(self):
        native = MODEL.read_text().replace("CPC-A", "3931-02-0000000000000001").replace(
            "CPC-B", "3931-02-0000000000000002")
        config = json.loads(native)
        valid = engine.run(INPUTS, self.write(config))
        self.assertEqual(statuses(valid)["REGISTRATION_MAPPING"], "PASS")
        self.assertEqual([p["peak_msu"] for p in valid["metrics"]["peaks"]
                          if p["product"] == "DEMO-REGISTERED"], ["155", "85"])

        first, _, third = config["registration_systems"]
        for key in ("cpc", "lpar"):
            first[key], third[key] = third[key], first[key]
        report = engine.run(INPUTS, self.write(config), monthly_reference=EX / "published-reference-zos.json")
        status = statuses(report)
        self.assertEqual(status["SID_MAPPING"], "PASS")
        self.assertEqual(status["HOURLY_LAC"], "PASS")
        self.assertEqual(status["REGISTRATION_MAPPING"], "FAIL")
        for code in ("MODEL_COVERAGE", "HOURLY_TOTALS", "MONTHLY_PEAKS", "MONTHLY_REFERENCE"):
            self.assertEqual(status[code], "NOT_TESTED")
        self.assertNotIn("peaks", report["metrics"])

    def test_exclusion_removes_the_registered_peak(self):
        config = json.loads(MODEL.read_bytes())
        config["exclude89"] = [dict(cpc="CPC-A", start="2025-01-10T10:00:00", resume="2025-01-10T11:00:00")]
        report = engine.run(INPUTS, self.write(config), MAP)
        self.assertEqual(statuses(report)["MONTHLY_PEAKS"], "PASS", report)
        self.assertEqual(statuses(report)["HOURLY_TOTALS"], "PASS")
        peak = next(p for p in report["metrics"]["peaks"] if p["cpc"] == "CPC-A" and p["product"] == "DEMO-REGISTERED")
        self.assertNotIn("2025-01-10T10:00:00", peak["hours"])

    def test_lost_tie_is_detected(self):
        build = monthly.build

        def lose_tie(*args, **kwargs):
            months = build(*args, **kwargs)
            months[0]["rows"][-1]["levels"][0][1].pop()
            return months

        with patch.object(monthly, "build", lose_tie):
            self.assertEqual(statuses(engine.run(INPUTS, MODEL, MAP))["MONTHLY_PEAKS"], "FAIL")

    def test_bad_means_and_product_totals(self):
        config = json.loads(MODEL.read_bytes())
        row = dict(hour=config["start"], cpc="CPC-A", complete=True, lpar_means={"DEMOA1":"71", "DEMOA2":"65"},
                   active_product_lpars={"DEMO-REGISTERED":["DEMOA1"]}, product_means={"DEMO-REGISTERED":"70"})
        self.assertEqual(engine._lac(engine._measurements(INPUTS, MAP, config)[0], config, [row])["status"], "FAIL")
        self.assertEqual(next(engine._audit({"hours":[row]}, config, {}))["status"], "FAIL")

    def test_reference_sample_match_mismatch_and_wrong_scope(self):
        ref = json.loads((EX / "published-reference-zos.json").read_bytes())
        ref["scope"].update(cpc="CPC-B", product="DEMO-REGISTERED", lpar_roster=["DEMOB1"])
        ref["coverage"].update(start_local="2025-01-10T08:00:00", end_local_exclusive="2025-01-10T09:00:00")
        ref["provenance"] = dict(source="Synthetic", alignment="Same site clock")
        ref["hours"] = [dict(hour="2025-01-10T08:00:00", state="measured", msu="85", lpars=["DEMOB1"])]

        def compare():
            return statuses(engine.run(INPUTS, MODEL, MAP, monthly_reference=self.write(ref)))

        self.assertEqual(compare()["MONTHLY_REFERENCE"], "WARNING")
        ref["hours"][0]["msu"] = "84"
        self.assertEqual(compare()["MONTHLY_REFERENCE"], "FAIL")
        ref["scope"]["cpc"] = "OTHER"
        status = compare()
        self.assertEqual(status["MONTHLY_REFERENCE"], "FAIL")
        self.assertEqual(status["MODEL_BUILD"], "PASS")
