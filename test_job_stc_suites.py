"""Run declared Job/STC Suites through the ordinary capture-to-report CLI."""
from copy import deepcopy
import csv
from datetime import datetime
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_job_group_plan import job
from examples.make_monthly_job_peak_demo import write_inputs
from job_stc_suites import COUNTERS, INPUT, REPORT

ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "examples" / INPUT


def run_cli(directory, inputs, selection=EXAMPLE, *, name="report", options=("--peak-jobs",)):
    binary, model, mapping, activity = inputs
    output = directory / (name + ".zip")
    if isinstance(selection, dict):
        path = directory / (name + ".json")
        path.write_text(json.dumps(selection), encoding="utf-8")
        selection = path
    process = subprocess.run([sys.executable, str(ROOT / "cost_analyzer.py"), str(binary), "--model", str(model),
                              "--map", str(mapping), "--activity", str(activity), *options,
                              "--job-stc-suites", str(selection), "--out", str(output)], capture_output=True, text=True)
    return process, output


def trip(value):
    return tuple(value[k] for k in COUNTERS)


class JobStcSuites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        cls.inputs = write_inputs(cls.root)
        cls.selection = json.loads(EXAMPLE.read_bytes())

    def archive(self, *args, **kwargs):
        process, output = run_cli(self.root, self.inputs, *args, **kwargs)
        self.assertEqual(process.returncode, 0, process.stderr)
        return ZipFile(output)

    def test_native_multilpar_suites_identify_runs_and_keep_same_counter_residual(self):
        with self.archive(name="default", options=("--peak-jobs", "--show-prices", "--monthly-job-peak-comparison",
                                                   str(ROOT / "examples/monthly-job-peak-selection.json"))) as archive:
            report = json.loads(archive.read(REPORT + ".json"))
            self.assertEqual(report["window_start_local"], "2024-02-01T20:00:00")
            self.assertEqual(report["window_end_exclusive_local"], "2024-02-02T00:00:00")
            self.assertEqual([trip(row["totals"]) for row in report["suites"]],
                             [("76", "16", "92"), ("0", "0", "0"), (None, None, None)])
            batch, spare, absent = report["suites"]
            self.assertEqual(trip(batch["by_lpar"]["ALPHA"]), ("76", "16", "92"))
            self.assertEqual(trip(batch["by_lpar"]["BETA"]), ("0", "0", "0"))
            self.assertEqual(absent["members"][0]["status"], "unobserved")
            self.assertEqual(absent["members"][0]["hours"], [])
            self.assertEqual(batch["members"][0]["reader_start_local"], "2024-02-01T17:00:00")
            self.assertEqual([trip(row["observed"]) for row in batch["members"][0]["hours"]],
                             [("16","4","20"), ("0","0","0"), ("30","6","36"), ("30","6","36")])
            alpha = report["lpar_totals"]["ALPHA"]
            self.assertEqual([trip(alpha[k]) for k in ("captured", "assigned", "residual", "identified_residual")],
                             [("136","28","164"), ("76","16","92"), ("60","12","72"), ("60","12","72")])
            self.assertEqual([(row["job"], row["jes_id"], row["reader_start_local"], trip(row["observed"]))
                              for row in report["residual_run_hours"]],
                             [("SAMENAME", "JOB00001", "2024-02-01T23:00:00", ("60", "12", "72"))])
            self.assertEqual(report["quality"]["exact_duplicate_rows"], 1)
            self.assertEqual(report["quality"]["prorated_rows"], 3)
            self.assertEqual(report["quality"]["other_cpc_or_lpar_rows"], 1)
            self.assertIsNone(report["complete_lpar_cpu_seconds"])
            self.assertEqual(len(report["lpar_hours"]), 12)
            self.assertIn(b"job-stc-suites.html", archive.read("summary.html"))
            self.assertIn(b"job-stc-suites.html", archive.read("peak-jobs.html"))
            self.assertEqual(json.loads(archive.read(INPUT)), self.selection)
            self.assertEqual(json.loads(archive.read("input-digests.json"))["job_stc_suites_selection_input_sha256"],
                             sha256(EXAMPLE.read_bytes()).hexdigest())
            rows = list(csv.DictReader(StringIO(archive.read(REPORT + ".csv").decode("utf-8-sig"))))
            self.assertFalse(any(token in key for key in rows[0] for token in ("cost", "charge", "currency")))
            groups = [row for row in rows if row["record"] == "suite"]
            self.assertEqual([row["cpt_plus_cps_seconds"] for row in groups], ["92", "0", ""])
            previous = json.loads(archive.read("monthly-job-peak-comparison.json"))
            self.assertEqual(previous["partitions"][0]["reference"]["cpt_plus_cps_seconds"], "164")
        revised = deepcopy(self.selection)
        member = revised["suites"][2]["members"][0]
        member.update(reader_start_local="2024-02-01T23:00:00", evidence="Synthetic restart ticket")
        revised["suites"][2]["name"] = "Restart"
        with self.archive(revised, name="restart") as archive:
            report = json.loads(archive.read(REPORT + ".json"))
            self.assertEqual([trip(row["totals"]) for row in report["suites"]],
                             [("76", "16", "92"), ("0", "0", "0"), ("60", "12", "72")])
            self.assertEqual(trip(report["lpar_totals"]["ALPHA"]["assigned"]), ("136", "28", "164"))
            self.assertEqual(report["lpar_totals"]["ALPHA"]["residual"]["fragments"], 0)

    def test_partial_counters_absent_hours_clock_and_unmapped_reconciliation(self):
        march = deepcopy(self.selection)
        march["endpoint_local"] = "2024-03-01T23:00:00"
        march["suites"] = [march["suites"][0]]
        march["suites"][0]["members"] = [march["suites"][0]["members"][1]]
        march["suites"][0]["members"][0]["reader_start_local"] = "2024-03-01T17:00:00"
        with self.archive(march, name="missing") as archive:
            report = json.loads(archive.read(REPORT + ".json"))
            self.assertEqual(report["suites"][0]["status"], "partial")
            self.assertEqual(trip(report["suites"][0]["totals"]), ("27", "6", None))
            beta = [hour for hour in report["lpar_hours"] if hour["lpar"] == "BETA"]
            self.assertEqual(beta[1]["issues"], ["no_smf30_intervals"])
            self.assertEqual(trip(beta[1]["totals"]["captured"]), (None, None, None))
            self.assertEqual(beta[2]["issues"], ["missing_smf30_timer"])
            self.assertEqual(trip(beta[2]["totals"]["assigned"]), ("11", "2", None))
        base = self.root / "unidentified"
        files = write_inputs(base)
        date = datetime(2024, 2, 1, 21, 20)
        fragment = job((None, None, "A001", "NOIDENT", "JOB00888", date.isoformat()), date, 10, 7, 2)
        fragment[304:312] = bytes(8)
        with files[0].open("ab") as out:
            out.write(fragment)
            out.write(job((None, None, "X001", "UNMAPPED", "JOB00777", date.isoformat()), date, 10, 11, 3))
        process, output = run_cli(base, files)
        self.assertEqual(process.returncode, 0, process.stderr)
        with ZipFile(output) as archive:
            report = json.loads(archive.read(REPORT + ".json"))
            alpha = report["lpar_totals"]["ALPHA"]
            self.assertEqual([trip(alpha[k]) for k in ("captured","assigned","residual","identified_residual","unidentified_residual")],
                             [("143","30","173"),("76","16","92"),("67","14","81"),("60","12","72"),("7","2","9")])
            self.assertEqual(report["outside_mapped_scope"], {"unmapped_sid": {"rows":1,"cpt_seconds":"11","srb_seconds":"3"}})
        bad_clock = self.root / "bad-clock"
        files = write_inputs(bad_clock, variant="job-clock")
        process, output = run_cli(bad_clock, files)
        self.assertEqual(process.returncode, 0, process.stderr)
        with ZipFile(output) as archive:
            report = json.loads(archive.read(REPORT + ".json"))
            alpha = report["lpar_totals"]["ALPHA"]
            self.assertEqual(trip(alpha["unverified_residual"]), ("136","28","164"))
            self.assertEqual(trip(alpha["assigned"]), (None,None,None))
            self.assertEqual(report["suites"][0]["members"][0]["status"], "unverified")
            self.assertEqual(trip(report["suites"][0]["totals"]), ("0","0",None))
            self.assertIn("tod_clock_mismatch", report["lpar_hours"][0]["issues"])

    def test_validation_duplicate_membership_disallows_precedence_and_outside_scope(self):
        for name in ("within", "overlap", "wrong-map", "outside", "duplicate-name", "zoned-reader"):
            with self.subTest(case=name):
                selection = deepcopy(self.selection)
                suites = selection["suites"]
                member = dict(suites[0]["members"][0], evidence="Second rule")
                expected = {
                    "within": "duplicate or overlapping Suite membership", "overlap": "duplicate or overlapping Suite membership",
                    "wrong-map": "SID map", "outside": "within the modeled site-local hours", "duplicate-name": "duplicate Suite name",
                    "zoned-reader": "Suite reader start must be a valid site-local timestamp"
                }[name]
                if name == "within":
                    suites[0]["members"].append(member)
                elif name == "overlap":
                    member["reader_start_local"] = "2024-02-01 17:00"
                    suites[1]["members"].append(member)
                elif name == "wrong-map":
                    suites[0]["members"][0]["sid"] = "A002"
                elif name == "outside":
                    selection["endpoint_local"] = "2024-01-02T00:00:00"
                elif name == "duplicate-name":
                    suites[1]["name"] = suites[0]["name"]
                else:
                    suites[0]["members"][0]["reader_start_local"] += "Z"
                process, output = run_cli(self.root, self.inputs, selection, name=name)
                self.assertEqual(process.returncode, 2)
                self.assertIn(expected, process.stderr)
                self.assertFalse(output.exists())
        process, output = run_cli(self.root, self.inputs, name="not-enabled", options=())
        self.assertIn("requires --peak-jobs and an explicit SID map", process.stderr)
        self.assertFalse(output.exists())
