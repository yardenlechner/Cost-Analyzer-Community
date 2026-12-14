"""Normal archive results for governed site reductions and measured Tenant evidence."""
import csv
import io
import json
from pathlib import Path
import subprocess
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_monthly_container_peaks_demo import write_inputs
from examples.make_product_jobs import A, B, CPC, PRODUCT
from monthly_container_peaks import CSV_FIELDS, csv_bytes
from smf70 import iter_records, parse_record

ROOT = Path(__file__).resolve().parent
MAP = ROOT / "examples/tenant-report-classes-map.csv"
PREFIX = "monthly-container-peaks"


class MonthlyContainerPeaks(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.smf, self.model, self.commands, self.credits = write_inputs(self.root)

    def run_cli(self, title, *, enabled=True, derive=True, commands=True, credits=True):
        output = self.root / f"{title}.zip"
        args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(self.smf), "--model", str(self.model),
                "--map", str(MAP), "--out", str(output)]
        if enabled:
            args += ["--monthly-container-peaks"]
        if derive:
            args += ["--derive-profiles"]
        if commands:
            args += ["--container-commands", str(self.commands)]
        if credits:
            args += ["--reductions", str(self.credits)]
        completed = subprocess.run(args, text=True, capture_output=True)
        return completed, output

    def report(self, **args):
        completed, output = self.run_cli("report", **args)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        with ZipFile(output) as report:
            return json.loads(report.read(PREFIX+".json"))

    def test_tied_eligible_scope_numeric_units_and_legacy_archive(self):
        old, baseline = self.run_cli("off", enabled=False)
        new, enhanced = self.run_cli("on")
        self.assertEqual(old.returncode, 0, old.stderr)
        self.assertEqual(new.returncode, 0, new.stderr)
        with ZipFile(baseline) as prior, ZipFile(enhanced) as later:
            self.assertEqual(set(later.namelist()) - set(prior.namelist()), {PREFIX+".json", PREFIX+".csv"})
            for name in set(prior.namelist()) - {"summary.html"}:
                self.assertEqual(prior.read(name), later.read(name), name)
            report = json.loads(later.read(PREFIX+".json"))
            encoded = later.read(PREFIX+".csv")
            self.assertEqual(encoded, csv_bytes(report))
            csv_rows = list(csv.DictReader(io.StringIO(encoded.decode("utf-8-sig"))))
            self.assertEqual(list(csv_rows[0]), list(CSV_FIELDS))
            self.assertIn(b'id="monthlyContainerPeaks"', later.read("summary.html"))
            self.assertNotIn(b'id="monthlyContainerPeaks"', prior.read("summary.html"))
        scope = next(s for s in report["scopes"] if s["product"] == PRODUCT)
        self.assertEqual((scope["usage_period"], scope["usage_month"], scope["billing_month"],
                          scope["covered_hours"], scope["expected_hours"], scope["outside_model_hours"]),
                         ("bmc", "2025-01", "2025-03", 8, 744, 736))
        ten, eleven = scope["occurrences"]
        self.assertEqual([ten["hour"], eleven["hour"]], ["2025-01-10T10:00:00", "2025-01-10T11:00:00"])
        self.assertEqual((ten["peak_r4ha_msu"], eleven["peak_r4ha_msu"]), ("69.75", "69.75"))
        first, = ten["rows"]
        other_a, other_b = eleven["rows"]
        self.assertEqual((first["lpar"], first["solution_id"], first["kind"], first["declaration_identity_status"]),
                         (A, "Whole-Site-A", "whole_lpar", "corroborated"))
        self.assertEqual((first["raw_lpar_r4ha_msu"], first["container_r4ha_reduction_msu"],
                          first["combined_status"], first["combined_reduction_msu"], first["missing_components"]),
                         ("69.75", "0", "partial", None, ["zCAP"]))
        self.assertEqual((other_a["container_status"], other_a["container_r4ha_reduction_msu"],
                          other_a["missing_components"]), ("missing_reduction", None, ["Container"]))
        self.assertEqual((other_b["lpar"], other_b["kind"], other_b["solution_id"], other_b["raw_lpar_r4ha_msu"],
                          other_b["container_r4ha_reduction_msu"], other_b["combined_reduction_msu"]),
                         (B, "collocated", "Tenant-Site-B", "1", "0.125", "0.875"))
        aux, partial, missing = other_b["tenant_observations"]
        self.assertEqual((aux["observation_status"], aux["hour_utc"], aux["gp_seconds"], aux["million_su"]),
                         ("measured", "2025-01-10T09:00:00+00:00", "80", "12"))
        self.assertEqual((partial["observation_status"], partial["measured_intervals"], partial["expected_intervals"],
                          partial["gp_seconds"], partial["known_gp_seconds"]), ("partial", 3, 4, None, "6"))
        self.assertEqual((missing["observation_status"], missing["gp_seconds"]), ("missing", None))
        subset = [row for row in csv_rows if row["product"] == PRODUCT and row["hour"] == eleven["hour"]]
        self.assertEqual([row["record"] for row in subset], ["peak", "lpar", "lpar", "tenant", "tenant", "tenant"])
        self.assertEqual([row["container_r4ha_reduction_msu"] for row in subset], ["", "", "0.125", "", "", ""])
        b_only = next(s for s in report["scopes"] if s["product"] == "B-ONLY")["occurrences"][0]["rows"][0]
        self.assertEqual((b_only["container_status"], b_only["container_r4ha_reduction_msu"],
                          b_only["ineligible_source_container_msu"], b_only["combined_reduction_msu"]),
                         ("component_not_eligible", None, "10", "2"))
        inactive = next(s for s in report["scopes"] if s["product"] == "NEVER")
        self.assertTrue(all(item["occurrence_status"] == "known_inactive" and item["peak_r4ha_msu"] == "0"
                            and not item["rows"] for item in inactive["occurrences"]))

    def test_positive_writer_clock_conflict_bars_same_hour_amounts_not_other_tie(self):
        original = self.smf
        self.smf = self.root / "clock-conflict.rdw"
        with original.open("rb") as source, self.smf.open("wb") as out:
            for raw in iter_records(source):
                row = bytearray(raw)
                if row[5] == 70:
                    sample = parse_record(row)
                    if sample.sid == "DM01" and (sample.start.hour, sample.start.minute) == (11, 0):
                        product = struct.unpack_from(">I", row, 28)[0]
                        struct.pack_into(">q", row, product + 60, 3600 * 1_000_000 * 4096)
                out.write(row)
        report = self.report(derive=False)
        scope = next(s for s in report["scopes"] if s["product"] == PRODUCT)
        self.assertGreaterEqual(scope["site_clock_conflict_hours"], 1)
        ten, eleven = scope["occurrences"]
        self.assertEqual((ten["clock_status"], ten["rows"][0]["container_r4ha_reduction_msu"]), ("site_local", "0"))
        self.assertEqual((eleven["clock_status"], eleven["peak_r4ha_msu"]), ("conflicting_site_hour", "69.75"))
        b = eleven["rows"][1]
        self.assertEqual((b["container_status"], b["container_r4ha_reduction_msu"], b["combined_reduction_msu"]),
                         ("conflicting_site_hour", None, None))
        self.assertTrue(all(t["observation_status"] == "conflicting_site_hour" for t in b["tenant_observations"]))

    def test_no_capture_no_credit_and_invalid_mapping(self):
        report = self.report(derive=False, credits=False)
        b = next(s for s in report["scopes"] if s["product"] == PRODUCT)["occurrences"][1]["rows"][1]
        self.assertEqual((b["container_status"], b["container_r4ha_reduction_msu"], b["combined_status"]),
                         ("missing_reduction", None, "missing_reduction"))
        self.assertTrue(all(t["observation_status"] == "no_tenant_capture" for t in b["tenant_observations"]))
        model = json.loads(self.model.read_bytes())
        rows = model["container_peak_detail"]["collocated"]
        for case, extra, message in [
            ("duplicate", rows[0], "duplicate Tenant mapping"),
            ("overlap", dict(rows[0], lpar=A), "overlapping container assignments"),
            ("alternate", dict(rows[0], solution_id="Alternative"), "overlapping container assignments"),
            ("unknown", dict(rows[0], cpc="OTHER"), "unknown exact CPC/LPAR"),
        ]:
            with self.subTest(case=case):
                model["container_peak_detail"]["collocated"] = [*rows, extra]
                self.model.write_text(json.dumps(model), encoding="utf-8")
                completed, path = self.run_cli(case)
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertIn(message, completed.stderr)
                self.assertFalse(path.exists())

    def test_native_image_and_machine_disagreement_are_not_credits(self):
        model = json.loads(self.model.read_bytes())
        for native_cpc, image in [("3931-00001", "OTHER"), ("3931-00002", A)]:
            with self.subTest(native_cpc=native_cpc, image=image):
                model["container_command_map"] = {"cpcs": {native_cpc: CPC}, "lpars": {CPC: {image: A}}}
                self.model.write_text(json.dumps(model), encoding="utf-8")
                self.commands.write_text(f"CONTAINER CPC={native_cpc},IMAGE_ID={image},ID=Whole-Site-A\n", encoding="ascii")
                report = self.report()
                first = next(s for s in report["scopes"] if s["product"] == PRODUCT)["occurrences"][0]["rows"][0]
                self.assertEqual((first["declaration_identity_status"], first["container_status"],
                                  first["container_r4ha_reduction_msu"], first["raw_lpar_r4ha_msu"]),
                                 ("native_declaration_conflict", "native_declaration_conflict", None, "69.75"))

    def test_exact_overcredit_withholds_archive(self):
        with self.credits.open("a", encoding="utf-8") as out:
            out.write(f"{CPC},{A},2025-01-10T10:00:00,zCAP,67.75000000000000000000000000000001\n")
        completed, path = self.run_cli("overcredit")
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("combined reductions exceed raw LAC", completed.stderr)
        self.assertFalse(path.exists())
