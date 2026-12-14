"""Exercise timed deletion through the public report builder on paired binary RMF inputs."""
import csv
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_lpar_removal import A, B, CPC, OTHER, OTHER_LPAR, write_inputs
from smf70 import iter_records
from smf72 import parse_record
from wlm_workload_removal import HOURLY, WINDOW

ROOT = Path(__file__).resolve().parent
PLAN = ROOT / "examples/wlm-workload-removal-plan.json"
PAGE = "wlm-workload-removal"
REPORT = f"{PAGE}.json"
FILES = {f"{PAGE}.{suffix}" for suffix in ("json", "csv", "html")} | {f"{PAGE}-input.json"}


def member(row, cpc, lpar):
    return next(item for item in row["members"] if (item["cpc"], item["lpar"]) == (cpc,lpar))


def workload(row, cpc, lpar, name):
    return next(item for item in member(row, cpc, lpar)["workloads"] if item["workload"] == name)


class WLMWorkloadRemoval(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.inputs = write_inputs(self.path)
        self.out = self.path / "report.zip"

    def run_cli(self, request=PLAN, *, inputs=None, args=(), with_map=True, error=None):
        capture, model, mapping = inputs or self.inputs
        cmd = [sys.executable, str(ROOT/"cost_analyzer.py"), str(capture), "--model", str(model), "--out", str(self.out), *args]
        if with_map:
            cmd.extend(("--map", str(mapping)))
        if request:
            cmd.extend(("--wlm-workload-removal", str(request)))
        previous = self.out.read_bytes() if self.out.exists() else None
        got = subprocess.run(cmd, capture_output=True, text=True)
        if error:
            self.assertNotEqual(got.returncode, 0)
            self.assertIn(error, got.stderr)
            self.assertEqual(self.out.read_bytes() if self.out.exists() else None, previous)
            return None
        self.assertEqual(got.returncode, 0, got.stderr)
        with ZipFile(self.out) as z:
            return {n: z.read(n) for n in z.namelist()}

    def write_request(self, *, effective=None, **source):
        body = json.loads(PLAN.read_bytes())
        body["removal"]["source"].update(source)
        if effective:
            body["removal"]["effective_hour_utc"] = effective
        path = self.path/"request.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        return path

    def test_public_cli_capture_preserved_and_crossing_window_matches_hand_oracle(self):
        before = self.run_cli(None, args=("--workload-rollup", "--show-prices"))
        after = self.run_cli(args=("--workload-rollup", "--show-prices"))
        self.assertEqual(set(after) - set(before), FILES)
        self.assertEqual(after["summary.html"].replace(b'<a href="wlm-workload-removal.html">WLM workload removal plan \xe2\x86\x97</a>', b""),
                         before["summary.html"])
        for name in set(before) - {"summary.html"}:
            self.assertEqual(before[name], after[name], name)
        report = json.loads(after[REPORT])
        self.assertEqual((report["expected_removal_hours"], report["complete_removal_hours"],
                          report["known_removed_million_su"], report["total_removed_million_su"]), (5,5,"80","80"))
        hours = report["hours"]
        self.assertEqual([row["removed_million_su"] for row in hours], ["0","0","0","80","0","0","0","0"])
        self.assertEqual([row["selected_captured_million_su"] for row in hours], ["0","0","80","80","0","0","0","0"])
        selected = workload(hours[3], CPC, A, "BATCH")
        self.assertEqual(selected["service_periods"], [{"service_class":"BATCH","period":1}])
        self.assertEqual(selected["modeled_status"], "removed_by_plan")
        history = workload(hours[2], CPC, A, "BATCH")
        self.assertEqual((history["modeled_status"], history["modeled_million_su"]), ("retained","80"))
        self.assertEqual([workload(hours[3], cpc, lpar, name)["modeled_million_su"] for cpc,lpar,name in
                          ((CPC,A,"ONLINE"),(CPC,B,"BATCH"),(OTHER,OTHER_LPAR,"BATCH"))], ["40","40/3","80"])
        for hour in hours:
            for row in hour["members"]:
                if (row["cpc"], row["lpar"]) != (CPC,A):
                    self.assertEqual(row["baseline_million_su"], row["modeled_million_su"])
                    self.assertTrue(all(work["modeled_status"] == "retained" for work in row["workloads"]))
        self.assertEqual(workload(hours[4], CPC, A, "BATCH")["evidence"], "measured")
        self.assertEqual(tuple(report["windows"][0][key] for key in WINDOW),
                         ("2025-01-10T06:00:00+00:00","2025-01-10T10:00:00+00:00",3,1,4,4,4,4,"80","60","95","75"))
        self.assertEqual(report["peaks"]["cpc"], {
            "baseline":{"complete_windows":5,"peak_million_su_per_hour":"117.5","peak_end_exclusive_utc":["2025-01-10T12:00:00+00:00"]},
            "modeled":{"complete_windows":5,"peak_million_su_per_hour":"97.5","peak_end_exclusive_utc":["2025-01-10T12:00:00+00:00"]},
        })
        exported = list(csv.DictReader(StringIO(after[f"{PAGE}.csv"].decode("utf-8-sig"))))
        for kind, rows, fields in (("hour", hours, HOURLY), ("window", report["windows"], WINDOW)):
            self.assertEqual([[row[k] for k in fields] for row in exported if row["row_type"] == kind],
                             [[str(row[k]) if row[k] is not None else "" for k in fields] for row in rows])
        self.assertEqual(after[REPORT], self.run_cli()[REPORT])

    def test_period_gaps_before_after_and_on_another_lpar(self):
        report = json.loads(self.run_cli(inputs=write_inputs(self.path/"after", gap="selected-after"))[REPORT])
        hour = report["hours"][4]
        self.assertEqual((hour["selected_status"],hour["selected_captured_million_su"],hour["removed_million_su"],
                          hour["baseline_lpar_million_su"],hour["modeled_lpar_million_su"],
                          hour["baseline_cpc_million_su"],hour["modeled_cpc_million_su"]),
                         ("unmeasured_period",None,None,None,"10",None,"95"))
        self.assertEqual((report["known_removed_million_su"],report["total_removed_million_su"]), ("80",None))
        row = report["windows"][1]
        self.assertEqual((row["baseline_cpc_measured_hours"],row["modeled_cpc_measured_hours"],
                          row["baseline_cpc_million_su_per_hour"],row["modeled_cpc_million_su_per_hour"]), (3,4,None,"86.25"))
        report = json.loads(self.run_cli(inputs=write_inputs(self.path/"before", gap="selected-before"))[REPORT])
        row = report["windows"][0]
        self.assertEqual((row["baseline_cpc_measured_hours"],row["modeled_cpc_measured_hours"],
                          row["baseline_cpc_million_su_per_hour"],row["modeled_cpc_million_su_per_hour"]), (3,3,None,None))
        report = json.loads(self.run_cli(inputs=write_inputs(self.path/"neighbor", gap="resident-after"))[REPORT])
        hour = report["hours"][5]
        self.assertEqual((hour["modeled_lpar_million_su"],hour["modeled_cpc_million_su"]), ("10",None))

    def test_absent_period_and_absent_whole_hour_are_different(self):
        source, config, mapping = self.inputs
        def filtered(remove_online):
            dest = self.path/("all-missing.rdw" if remove_online else "missing-batch.rdw")
            with source.open("rb") as stream, dest.open("wb") as output:
                for raw in iter_records(stream):
                    if raw[5] == 72 and raw[14:18].decode("cp037") == "DM01":
                        item = parse_record(raw)[0]
                        if "T12:" in item["interval_start_local"] and item["class_type"] == "service" and (
                            remove_online or item["workload"] == "BATCH"
                        ):
                            continue
                    output.write(raw)
            return dest,config,mapping
        partial = json.loads(self.run_cli(inputs=filtered(False))[REPORT])
        fully_missing = json.loads(self.run_cli(inputs=filtered(True))[REPORT])
        self.assertEqual((partial["hours"][4]["selected_status"],partial["hours"][4]["modeled_lpar_million_su"]),
                         ("missing_service_period","10"))
        self.assertEqual((fully_missing["hours"][4]["selected_status"],fully_missing["hours"][4]["modeled_lpar_million_su"]),
                         ("missing_72_3",None))

    def test_validation_binding_and_independent_scenarios(self):
        scenario = self.run_cli()
        bound = self.path/"replay.json"
        bound.write_bytes(scenario[f"{PAGE}-input.json"])
        combined = self.run_cli(bound, args=("--lpar-removal", str(ROOT/"examples/lpar-removal-plan.json")))
        self.assertTrue(all(combined[name] == scenario[name] for name in FILES))
        altered = write_inputs(self.path/"altered", gap="selected-after")
        self.run_cli(bound, inputs=altered, error="does not match the original")
        capture, model, mapping = self.inputs
        alternate_map = self.path/"other-map.csv"
        alternate_map.write_bytes(mapping.read_bytes().replace(b"\n",b"\r\n"))
        self.run_cli(bound, inputs=(capture,model,alternate_map), error="does not match the original")
        self.run_cli(with_map=False, error="requires an explicit SID map")
        self.run_cli(self.write_request(lpar="missing"), error="requires an exact configured CPC and LPAR")
        for edit in ({"workload":"NOTSEEN"}, {"policy":"NOTSEEN"}, {"sysplex":"NOTSEEN"}):
            with self.subTest(edit=edit):
                self.run_cli(self.write_request(**edit), error="no complete measured workload hour")
        for timestamp,error in (("2025-01-10T09:00:00","explicit UTC offset"),
                                ("2025-01-10T09:15:00Z","UTC hour boundary"),
                                ("2025-01-10T14:00:00Z","outside the UTC planning horizon")):
            self.run_cli(self.write_request(effective=timestamp), error=error)
        late = json.loads(self.run_cli(self.write_request(effective="2025-01-10T13:00:00Z"))[REPORT])
        self.assertEqual((late["total_removed_million_su"], late["complete_removal_hours"]), ("0",1))
        self.assertTrue(all(row["baseline_cpc_million_su_per_hour"] == row["modeled_cpc_million_su_per_hour"]
                            for row in late["windows"]))


if __name__ == "__main__":
    unittest.main()
