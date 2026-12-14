"""Real native capture and normal CLI invariants for the independent activity series."""
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_monthly_container_activity_demo import PRODUCT, write_inputs

ROOT = Path(__file__).resolve().parent
AUDIT = "monthly-container-activity-max"
VALUE = "123.00000000000000000007"


class MonthlyContainerActivity(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.setup_inputs()

    def setup_inputs(self, variant="complete"):
        self.capture,self.model,self.mapping,self.activity,self.declarations,self.reductions,self.series = write_inputs(
            self.path,variant=variant)

    def run_cli(self, name="build", *, source=True, peaks=False, credits=True, check=True):
        output = self.path / (name + ".zip")
        ordinary = ["--container-commands",self.declarations]
        if credits:
            ordinary += ["--reductions",self.reductions]
        opt = ["--container-activity-r4ha",self.series] if source else []
        if peaks:
            opt += ["--monthly-container-peaks"]
        run = subprocess.run([sys.executable,ROOT/"cost_analyzer.py",self.capture,"--out",output,
                              "--model",self.model,"--map",self.mapping,"--activity",self.activity,
                              *ordinary,*opt],capture_output=True,text=True)
        if check:
            self.assertEqual(run.returncode,0,run.stderr)
            self.assertTrue(output.is_file())
        return output,run

    @staticmethod
    def read(output):
        with ZipFile(output) as z:
            return json.loads(z.read(AUDIT+".json"))

    @staticmethod
    def row(report,cpc,month="2024-01"):
        return next(r for r in report["rows"] if r["cpc"] == cpc and r["usage_month"] == month)

    def test_exact_ties_zero_same_alias_and_boundary(self):
        output,_ = self.run_cli()
        report = self.read(output)
        a,b = (self.row(report,cpc) for cpc in ("CPC-A","CPC-B"))
        self.assertEqual((a["lpar"],b["lpar"]),("SHARED","SHARED"))
        self.assertEqual((a["kind"],b["kind"]),("whole_lpar","collocated"))
        self.assertEqual(a["declared_native_cpc"],"3931-00001")
        self.assertEqual((a["usage_period"],a["billing_month"],a["period_end_exclusive"]),
                         ("bmc","2024-04","2024-02-02T00:00:00"))
        self.assertEqual((a["complete_max_r4ha_msu"],a["observed_max_r4ha_msu"]),(VALUE,VALUE))
        self.assertEqual(a["observed_max_hours"],[
            dict(hour_local=f"2024-01-02T0{hour}:00:00",hour_utc=f"2024-01-02T0{hour-2}:00:00+00:00")
            for hour in (8,9)])
        self.assertEqual((b["complete_max_r4ha_msu"],b["observed_hours"],len(b["observed_max_hours"])),("0",744,744))
        next_a = self.row(report,"CPC-A","2024-02")
        self.assertEqual((next_a["coverage"],next_a["outside_model_hours"],next_a["observed_max_r4ha_msu"],
                          next_a["complete_max_r4ha_msu"]),("partial",692,"0",None))
        self.assertEqual(report["outside_model_observations"][0]["source_activity_r4ha_msu"],"9999")

    def test_product_ties_reductions_raw_isolation_and_exact_replay(self):
        base,_ = self.run_cli("base",source=False,peaks=True)
        output,_ = self.run_cli(peaks=True)
        report = self.read(output)
        scope = next(s for s in report["peak_scopes"] if (s["cpc"],s["product"],s["usage_month"]) ==
                     ("CPC-A",PRODUCT,"2024-01"))
        first,second = scope["occurrences"][-2:]
        self.assertEqual([(r["hour"],r["hour_utc"],r["gross_peak_r4ha_msu"],
                           r["eligible"][0]["container_r4ha_reduction_msu"]) for r in (first,second)],[
                         ("2024-01-02T15:00:00","2024-01-02T13:00:00+00:00","160","1.25"),
                         ("2024-01-02T16:00:00","2024-01-02T14:00:00+00:00","160","3.5")])
        with ZipFile(output) as enhanced, ZipFile(base) as legacy:
            for name in ("capacity.json","adjustments.json","hourly-msu.json","monthly-container-peaks.json",
                         "monthly-container-peaks.csv"):
                self.assertEqual(enhanced.read(name), legacy.read(name),name)
            audit_names = (AUDIT+".json",AUDIT+".csv",AUDIT+".html")
            self.assertFalse(set(audit_names) & set(legacy.namelist()))
            saved = enhanced.read("container-activity-input.csv")
            self.assertEqual(saved,self.series.read_bytes())
            self.assertEqual(json.loads(enhanced.read("input-digests.json"))["container_activity_input_sha256"],
                             sha256(saved).hexdigest())
            self.assertEqual(report["input_sha256"],sha256(saved).hexdigest())
            archived = list(csv.DictReader(StringIO(enhanced.read(AUDIT+".csv").decode("utf-8-sig"))))
            self.assertTrue(any(r["record"]=="activity_max" and r["complete_max_r4ha_msu"]==VALUE for r in archived))
            self.assertTrue(any(r["record"]=="reduction_at_peak" and r["peak_hour_utc"]==
                                "2024-01-02T14:00:00+00:00" and r["container_r4ha_reduction_msu"]=="3.5" for r in archived))
            self.series = self.path/"replay.csv"
            self.series.write_bytes(saved)
            replay,_ = self.run_cli("replay",peaks=True)
            with ZipFile(replay) as zipped:
                for name in audit_names:
                    self.assertEqual(zipped.read(name),enhanced.read(name),name)

    def test_edited_name_changes_labels_not_activity_or_reduction_values(self):
        initial, _ = self.run_cli("before-rename", peaks=True)
        self.declarations.write_bytes(self.declarations.read_bytes().replace(b"Online, Central", b"Batch & Reports"))
        edited, _ = self.run_cli("after-rename", peaks=True)

        def unlabel(value):
            if isinstance(value, dict):
                return {k: unlabel(v) for k, v in value.items() if k not in {"solution_name", "declaration_source_sha256"}}
            if isinstance(value, list):
                return [unlabel(v) for v in value]
            return value

        with ZipFile(initial) as before, ZipFile(edited) as after:
            for filename in ("capacity.json", "adjustments.json", "hourly-msu.json", "container-activity-input.csv"):
                self.assertEqual(before.read(filename), after.read(filename), filename)
            for prefix in (AUDIT, "monthly-container-peaks"):
                old, new = (json.loads(z.read(prefix+".json")) for z in (before, after))
                self.assertEqual(unlabel(old), unlabel(new), prefix)
                exported = csv.DictReader(StringIO(after.read(prefix+".csv").decode("utf-8-sig")))
                named_rows = [(r["solution_id"],r["solution_name"]) for r in exported if r["solution_name"]]
                self.assertTrue(named_rows)
                self.assertEqual(set(named_rows), {("Whole-A", "Batch & Reports")})
            named = self.read(edited)
            self.assertEqual(self.row(named,"CPC-A")["solution_name"], "Batch & Reports")
            self.assertIsNone(self.row(named,"CPC-B")["solution_name"])

    def test_label_follows_validated_exact_id_into_other_declared_scope(self):
        model = json.loads(self.model.read_bytes())
        model["container_peak_detail"]["collocated"][0]["solution_id"] = "Whole-A"
        self.model.write_text(json.dumps(model), encoding="utf-8")
        self.series.write_bytes(self.series.read_bytes().replace(b",Tenant-B,", b",Whole-A,"))
        output, _ = self.run_cli("shared-solution", peaks=True)
        with ZipFile(output) as archive:
            activity = json.loads(archive.read(AUDIT+".json"))
            whole, collocated = [self.row(activity, cpc) for cpc in ("CPC-A", "CPC-B")]
            self.assertEqual([(row["solution_id"], row["solution_name"], row["kind"], row["complete_max_r4ha_msu"])
                              for row in (whole, collocated)], [
                ("Whole-A", "Online, Central", "whole_lpar", VALUE),
                ("Whole-A", "Online, Central", "collocated", "0")])
            peaks = json.loads(archive.read("monthly-container-peaks.json"))
            rows = [row for scope in peaks["scopes"] if scope["cpc"] == "CPC-B"
                    for peak in scope["occurrences"] for row in peak["rows"]]
            self.assertTrue(rows)
            self.assertEqual({(row["solution_id"],row["solution_name"],row["kind"]) for row in rows},
                             {("Whole-A", "Online, Central", "collocated")})

        model["container_peak_detail"]["collocated"][0]["solution_id"] = "Tenant-B"
        self.model.write_text(json.dumps(model), encoding="utf-8")
        with self.declarations.open("ab") as stream:
            stream.write(b'UPDATE CONTAINER,ID=Tenant-B,SET_NAME="Only collocated"\n')
        _, rejected = self.run_cli("collocated-only", check=False)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("no matching whole-LPAR CONTAINER declaration", rejected.stderr)

    def test_missing_and_wrong_clock_are_not_zero(self):
        self.setup_inputs("missing")
        text = self.series.read_text()
        self.series.write_text(text.replace("2024-01-02T08:00:00,2024-01-02T06:00:00+00:00",
                                            "2024-01-02T08:00:00,2024-01-02T05:00:00+00:00",1))
        output,_ = self.run_cli()
        report = self.read(output)
        a,b = (self.row(report,cpc) for cpc in ("CPC-A","CPC-B"))
        self.assertEqual(a["hour_statuses"]["conflicting_source_clock"],1)
        self.assertEqual(len(a["observed_max_hours"]),1)
        self.assertIsNone(a["complete_max_r4ha_msu"])
        self.assertEqual((b["observed_max_r4ha_msu"],b["missing_hours"],b["observed_hours"]),("0",1,743))
        self.assertIsNone(b["complete_max_r4ha_msu"])

    def test_solution_and_physical_handoff(self):
        for variant,cpc in (("membership","CPC-A"),("handoff","CPC-B")):
            with self.subTest(variant=variant):
                self.setup_inputs(variant)
                output,_ = self.run_cli(variant)
                row = self.row(self.read(output),cpc)
                self.assertIsNone(row["complete_max_r4ha_msu"])
                if variant == "membership":
                    self.assertEqual(row["scope_issues"],["conflicting_solution_membership"])
                    self.assertEqual(row["observed_max_r4ha_msu"],VALUE)
                else:
                    self.assertEqual(row["scope_issues"],["native_identity_changed"])
                    self.assertIsNone(row["observed_max_r4ha_msu"])

    def test_nonconcurrent_native_alias_reuse_withholds_both_maxima(self):
        self.setup_inputs("alias")
        output,_ = self.run_cli()
        report = self.read(output)
        cpc_b = [r for r in report["rows"] if r["cpc"] == "CPC-B" and r["usage_month"] == "2024-01"]
        self.assertEqual({r["lpar"] for r in cpc_b},{"SHARED","NEXT"})
        for row in cpc_b:
            self.assertEqual(row["coverage"],"identity_changed")
            self.assertIsNone(row["observed_max_r4ha_msu"])
            self.assertIsNone(row["complete_max_r4ha_msu"])
        self.assertEqual(self.row(report,"CPC-A")["complete_max_r4ha_msu"],VALUE)

    def test_activity_alone_does_not_infer_a_reduction(self):
        output,_ = self.run_cli(credits=False)
        report = self.read(output)
        self.assertFalse(report["reduction_input_supplied"])
        self.assertEqual(self.row(report,"CPC-A")["complete_max_r4ha_msu"],VALUE)
        self.assertTrue(all(r["container_r4ha_reduction_msu"] is None for s in report["peak_scopes"]
                            for occurrence in s["occurrences"] for r in occurrence["eligible"]))
        with ZipFile(output) as z:
            self.assertNotIn("monthly-container-peaks.json",z.namelist())
            self.assertNotIn("adjustments.json",z.namelist())

    def test_invalid_preserves_archive(self):
        output,_ = self.run_cli()
        good = output.read_bytes()
        original = self.series.read_text()
        header,first,*_ = original.splitlines()
        for bad,diagnostic in (
                (f"{header}\n{first}\n{first}\n","duplicate CPC/LPAR"),
                (original.replace("R4HA MSU","GP seconds",1),"unit must be exactly R4HA MSU"),
                (original.replace("CPC-A,SHARED","CPC-C,SHARED",1),"exact declared CPC/LPAR"),
                (original.replace(",0\n",",1e100000\n",1),"finite nonnegative plain decimal"),
                (original.replace("+00:00", "+01:00",1),"ISO UTC timestamp")):
            with self.subTest(diagnostic=diagnostic):
                self.series.write_text(bad)
                _,run = self.run_cli(check=False)
                self.assertEqual(run.returncode,2)
                self.assertIn(diagnostic,run.stderr)
                self.assertEqual(output.read_bytes(),good)
