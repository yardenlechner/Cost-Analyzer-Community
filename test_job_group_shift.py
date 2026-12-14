"""Normal CLI acceptance for the same-LPAR Job/STC group shift."""
import csv
from fractions import Fraction
from io import StringIO
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_job_group_plan import BATCH, READER, job, write_inputs
from examples.make_product_jobs import A, B, PRODUCT
from job_group_plan import HOUR_TICKS
from make_demo import ebcdic
from smf70 import parse_record
from test_job_group_plan import EXPORT, FIXTURE, command, filtered_capture, peak_row, report
from smf72 import parse_record as parse_workload

SHIFT = FIXTURE[0].with_name("job-group-shift.json")
PLACEMENT = "job-group-shift-placement.csv"
UTC = "+00:00"


def stamp(hh):
    return f"2025-01-10T{hh:02d}:00:00{UTC}"


def row(result, hour, workload):
    return next(item for item in result["workload_hours"] if (item["lpar"],item["hour_utc"],item["workload"]) ==
                (A,stamp(hour),workload))


class JobGroupShift(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def request(self, hours, *, membership="fixed", capture=FIXTURE[0]):
        plan = self.directory / "request.json"
        data = json.loads(SHIFT.read_bytes())
        data["shift"].update(hours=hours,product_membership=membership)
        plan.write_text(json.dumps(data))
        return report(self.directory/"comparison.zip",plan=plan,capture=capture)

    def test_fixture_collision_exact_totals_and_independent_peak_membership(self):
        write_inputs(self.directory/"generated")
        self.assertEqual((self.directory/"generated"/SHIFT.name).read_bytes(),SHIFT.read_bytes())
        output = self.directory/"shift.zip"
        result = report(output,plan=SHIFT,prices=True)
        self.assertEqual(result["status"],"shifted")
        self.assertEqual(result["money_status"],"not_evaluated")
        self.assertEqual(result["capture_quality"]["exact_duplicates"],1)
        self.assertEqual(result["capture_quality"]["same_name_other_run_rows_in_capture"],1)
        self.assertEqual(result["placement"]["original_outside_horizon_intervals"],2)
        self.assertEqual((result["shifted_from_source_million_su"],result["shifted_within_lpar_million_su"]),("40","40"))
        self.assertEqual(tuple(row(result,9,"BATCH")[key] for key in (
            "baseline_million_su","selected_shift_out_million_su","selected_shift_in_million_su",
            "unshifted_million_su","scenario_million_su")),("160","24","6","136","142"))
        self.assertEqual((row(result,10,"BATCH")["baseline_million_su"],row(result,10,"BATCH")["scenario_million_su"]),
                         ("0","24"))
        for item in result["workload_hours"]:
            baseline,outgoing,incoming,residual,scenario = (Fraction(item[key]) for key in (
                "baseline_million_su","selected_shift_out_million_su","selected_shift_in_million_su",
                "unshifted_million_su","scenario_million_su"))
            self.assertEqual(baseline-outgoing,residual)
            self.assertEqual(residual+incoming,scenario)
            if item["lpar"] == B:
                self.assertEqual(scenario,baseline)
        self.assertEqual(sum(Fraction(x["baseline_million_su"]) for x in result["lpar_hours"]),
                         sum(Fraction(x["scenario_million_su"]) for x in result["lpar_hours"]))
        for scope,name,before,after,end in (("LPAR",A,"110","102.5",11),("LPAR",B,"80","80",10),
                                          ("CPC",None,"190","181.5",10),("Product",PRODUCT,"110","101.5",10)):
            peak = peak_row(result,scope,name)
            self.assertEqual((peak["baseline_peak"]["msu"],peak["scenario_peak"]["msu"]),(before,after))
            self.assertEqual(peak["scenario_peak"]["window_ends_exclusive_utc"],[stamp(end)])
            self.assertEqual(len(peak["windows"]),5)
        with ZipFile(output) as z:
            pieces = list(csv.DictReader(StringIO(z.read(PLACEMENT).decode("utf-8-sig"))))
            self.assertEqual([p["observed_million_su"] for p in pieces],["6","24","10"])
            self.assertEqual([p["applied_shift_million_su"] for p in pieces],["6","24","10"])
            self.assertEqual({int(p["shifted_start_tod_ticks"])-int(p["start_tod_ticks"]) for p in pieces},{HOUR_TICKS})
            self.assertEqual(pieces[0]["shifted_end_tod_ticks_exclusive"],pieces[1]["shifted_start_tod_ticks"])
            self.assertIn(b"Job/STC group shift",z.read("summary.html"))
            self.assertNotIn(b"DEMO/MSU",z.read(EXPORT+".html"))

    def test_negative_and_outside_both_ends(self):
        earlier = self.request(-2)
        self.assertEqual(earlier["status"],"shifted")
        self.assertEqual(row(earlier,6,"BATCH")["scenario_million_su"],"6")
        self.assertEqual(row(earlier,7,"ONLINE")["scenario_million_su"],"50")
        self.assertEqual(peak_row(earlier,"LPAR",A)["baseline_peak"],peak_row(earlier,"LPAR",A)["scenario_peak"])
        for hours,outside,inside in ((-3,"6","34"),(5,"34","6")):
            with self.subTest(hours=hours):
                unavailable = self.request(hours)
                self.assertEqual(unavailable["status"],"blocked")
                self.assertEqual(unavailable["placement"]["known_outside_horizon_million_su"],outside)
                self.assertEqual(unavailable["placement"]["known_eligible_million_su"],inside)
                self.assertIsNone(unavailable["shifted_from_source_million_su"])
                self.assertTrue(all(w["scenario_million_su"] is None for w in unavailable["workload_hours"]))
                self.assertTrue(all(p["scenario_peak"] is None for p in unavailable["peaks"]))
                self.assertEqual(peak_row(unavailable,"LPAR",A)["baseline_peak"]["msu"],"110")
                self.assertTrue(any("shift_target:outside_horizon" in j["issues"] for j in unavailable["jobs"]))

    def test_missing_receiving_workload_and_positive_native_handoff(self):
        def no_batch(row):
            item = parse_workload(row)[0] if row[5] == 72 else None
            if item and (item["sid"],item["class_type"],item["workload"]) == ("DM01","service","BATCH") and "T12:" in item["interval_start_local"]:
                return None
            return row
        def new_serial(record):
            if record[5] == 70 and record[14:18] == ebcdic("DM01",4) and parse_record(record).start.hour == 12:
                data = bytearray(record)
                cpu = struct.unpack_from(">I",data,36)[0]
                data[cpu+78:cpu+94] = ebcdic("0000000000000009",16)
                return data
            return record
        for mutate,reason in ((no_batch,"missing_service_period"),(new_serial,"native_partition_changed")):
            with self.subTest(reason=reason):
                binary = filtered_capture(self.directory/"mutated.rdw",mutate)
                result = self.request(1,capture=binary)
                self.assertEqual(result["status"],"blocked")
                self.assertEqual(result["placement"]["known_unresolved_receiving_million_su"],"24" if mutate is no_batch else "34")
                self.assertEqual(result["placement"]["known_outside_horizon_million_su"],"0")
                self.assertTrue(any("shift_target:"+reason in j["issues"] for j in result["jobs"]))
                self.assertIsNone(row(result,10,"BATCH")["scenario_million_su"])

    def test_partial_original_interval_and_asserted_product_membership(self):
        partial = self.directory/"partial.rdw"
        partial.write_bytes(FIXTURE[0].read_bytes() + job(BATCH,READER.replace(hour=7,minute=55),10,10,0))
        result = self.request(1,capture=partial)
        self.assertEqual(result["status"],"blocked")
        self.assertIn("source_interval_crosses_horizon",result["jobs"][0]["issues"])
        unverified = self.request(1,membership="unverified")
        self.assertEqual(unverified["status"],"shifted")
        self.assertIsNotNone(peak_row(unverified,"LPAR",A)["scenario_peak"])
        self.assertIsNone(peak_row(unverified,"Product",PRODUCT)["scenario_peak"])

    def test_replay_baseline_and_legacy_artifact_isolation(self):
        out = self.directory/"shift.zip"
        result = report(out,plan=SHIFT)
        baseline = self.directory/"baseline.zip"
        subprocess.run(command(baseline)[:-6]+["--out",str(baseline)],capture_output=True,check=True)
        with ZipFile(out) as shifted, ZipFile(baseline) as normal:
            for name in ("capacity.json","hourly-msu.json","activity.csv","jobs.csv","product-audit.csv"):
                self.assertEqual(shifted.read(name),normal.read(name),name)
            bound = self.directory/"bound.json"
            bound.write_bytes(shifted.read(EXPORT+"-input.json"))
            replay = self.directory/"replay.zip"
            self.assertEqual(report(replay,plan=bound),result)
            with ZipFile(replay) as copy:
                for name in (PLACEMENT,EXPORT+".csv",EXPORT+".json",EXPORT+"-input.json"):
                    self.assertEqual(shifted.read(name),copy.read(name),name)
        edited = json.loads(bound.read_bytes())
        edited["shift"]["hours"] = 2
        bound.write_text(json.dumps(edited))
        failed = subprocess.run(command(replay,plan=bound),capture_output=True,text=True)
        self.assertEqual(failed.returncode,2)
        self.assertIn("does not match the original shift",failed.stderr)
        self.assertEqual(report(out,plan=SHIFT),result)

    def test_unusable_offset_and_mixed_operations(self):
        output = self.directory/"never.zip"
        path = self.directory/"invalid.json"
        for value in (0,True,1.5,"1",10**20):
            with self.subTest(hours=value):
                plan = json.loads(SHIFT.read_bytes())
                plan["shift"]["hours"] = value
                path.write_text(json.dumps(plan))
                run = subprocess.run(command(output,plan=path),capture_output=True,text=True)
                self.assertEqual(run.returncode,2)
                self.assertIn("shift hours",run.stderr)
                self.assertFalse(output.exists())
        plan["move"] = json.loads(FIXTURE[4].read_bytes())["move"]
        path.write_text(json.dumps(plan))
        run = subprocess.run(command(output,plan=path),capture_output=True,text=True)
        self.assertEqual(run.returncode,2)
        self.assertIn("exactly one of move, scale or shift",run.stderr)
