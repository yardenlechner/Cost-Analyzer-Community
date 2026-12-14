"""Exercise real CLI builds and replay from the synthetic paired 70/72 example."""
import ast
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_lpar_migration import write_inputs, SOURCE, TARGET, SOURCE_PRODUCT, TARGET_PRODUCT, INACTIVE
from lpar_clone import CSV_COLUMNS

PROJECT = Path(__file__).resolve().parents[1]
PLAN = PROJECT / "examples/lpar-clone-plan.json"
JSON_REPORT = "lpar-clone.json"
REPLAY = "lpar-clone-input.json"


class LPARClone(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.inputs = write_inputs(self.root)

    def build(self, request=PLAN, *, inputs=None, expected_error=None, extra=()):
        capture, model, mapping, _ = inputs or self.inputs
        output = self.root/"out.zip"
        command = [sys.executable, "cost_analyzer.py", str(capture), "--model", str(model), "--map", str(mapping),
                   "--out", str(output), *extra]
        if request is not None:
            command.extend(("--lpar-clone", str(request)))
        before = output.read_bytes() if output.exists() else None
        proc = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True)
        if expected_error is not None:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(expected_error, proc.stderr)
            self.assertEqual(output.read_bytes() if output.exists() else None, before)
            return None
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with ZipFile(output) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def edit(self, callback, path=None):
        path = path or self.root/"plan.json"
        request = json.loads(PLAN.read_bytes())
        callback(request)
        path.write_text(json.dumps(request), encoding="utf-8")
        return path

    def summaries(self, report):
        return {(row["cpc"], row["product"]): row for row in report["comparisons"]}

    def test_cli_exact_copy_source_unchanged_and_replay(self):
        baseline = self.build(None)
        with_clone = self.build(extra=("--show-prices",))
        replay_archive = self.build()
        for name in baseline.keys() - {"summary.html"}:
            self.assertTrue(replay_archive[name] == baseline[name], name)
        self.assertNotIn(b'href="lpar-clone.html"', baseline["summary.html"])
        self.assertIn(b'href="lpar-clone.html"', replay_archive["summary.html"])
        self.assertEqual([name for name in replay_archive if name not in baseline],
                         ["lpar-clone-input.json", "lpar-clone.csv", "lpar-clone.html", "lpar-clone.json"])
        self.assertEqual(with_clone[JSON_REPORT], replay_archive[JSON_REPORT])
        report = json.loads(replay_archive[JSON_REPORT])
        self.assertTrue(report["source_preserved"])
        self.assertEqual(report["baseline_rosters"], {SOURCE: ["DEMOA1"], TARGET: ["DEMOA2"]})
        self.assertEqual(report["modeled_rosters_after_effective"], {SOURCE: ["DEMOA1"], TARGET: ["DEMOA2", "DEMOCLON"]})
        self.assertEqual((report["complete_clone_hours"], report["expected_clone_hours"]), (5, 5))
        self.assertEqual(report["additional_million_su"], "160")
        rows = report["hours"]
        self.assertEqual([row["additional_million_su"] for row in rows], ["0", "0", "0", "120", "10", "10", "10", "10"])
        self.assertTrue(all(row["source_million_su"] == row["source_modeled_million_su"] for row in rows))
        self.assertEqual([rows[3][name] for name in ("source_million_su", "target_baseline_million_su",
                         "target_modeled_million_su", "affected_cpcs_delta_million_su")], ["120", "120", "240", "120"])
        self.assertEqual({row["workload"]: row["clone_million_su"] for row in rows[3]["source_workloads"]},
                         {"BATCH": "80", "ONLINE": "40"})
        summaries = self.summaries(report)
        for scope in (None, SOURCE_PRODUCT):
            same = summaries[SOURCE, scope]
            self.assertEqual(same["baseline_observed_peak"], same["modeled_observed_peak"])
        different = summaries[TARGET, TARGET_PRODUCT]
        crossing = different["windows"][0]
        self.assertEqual((crossing["baseline_msu_per_hour"], crossing["modeled_msu_per_hour"]), ("80", "110"))
        self.assertEqual(crossing["modeled_members"], ["DEMOA2", "DEMOCLON"])
        self.assertEqual(crossing["end_exclusive_utc"], "2025-01-10T10:00:00+00:00")
        self.assertEqual(crossing["endpoint_usage_month"], "2025-01")
        for scope in (SOURCE_PRODUCT, INACTIVE):
            self.assertEqual(summaries[TARGET, scope]["modeled_observed_peak"], {"msu_per_hour": "0", "end_exclusive_utc": []})
        csv_rows = csv.DictReader(io.StringIO(replay_archive["lpar-clone.csv"].decode("utf-8-sig")))
        self.assertEqual(tuple(csv_rows.fieldnames), CSV_COLUMNS)
        self.assertEqual([row["additional_million_su"] for row in csv_rows], [row["additional_million_su"] for row in rows])

        bound = self.root/REPLAY
        bound.write_bytes(replay_archive[REPLAY])
        repeated = self.build(bound)
        for name in (REPLAY, JSON_REPORT, "lpar-clone.csv", "lpar-clone.html"):
            self.assertEqual(repeated[name], replay_archive[name])
        changed = json.loads(bound.read_bytes())
        changed["licensing"]["target_products"] = []
        bound.write_text(json.dumps(changed))
        self.build(bound, expected_error="replay does not match")
        bound.write_bytes(replay_archive[REPLAY])
        tampered = write_inputs(self.root/"tampered", gap="source")
        self.build(bound, inputs=tampered, expected_error="replay does not match")

    def test_clone_and_migration_are_independent_views(self):
        clone_only = self.build()
        migration_args = ("--lpar-migration", str(self.inputs[3]))
        migration_only = self.build(None, extra=migration_args)
        both = self.build(extra=migration_args)
        self.assertEqual(both[JSON_REPORT], clone_only[JSON_REPORT])
        self.assertEqual(both["lpar-migration.json"], migration_only["lpar-migration.json"])
        self.assertIn(b'href="lpar-migration.html"', both["summary.html"])
        self.assertIn(b'href="lpar-clone.html"', both["summary.html"])

    def test_same_cpc_counts_original_once_and_does_not_inherit_products(self):
        path = self.edit(lambda plan: (plan["clone"]["target"].update(cpc=SOURCE),
                                       plan["licensing"].update(target_products=[])))
        report = json.loads(self.build(path)[JSON_REPORT])
        row = report["hours"][3]
        self.assertEqual(report["modeled_rosters_after_effective"], {SOURCE:["DEMOA1", "DEMOCLON"]})
        self.assertEqual((row["affected_cpcs_baseline_million_su"], row["affected_cpcs_modeled_million_su"],
                          row["affected_cpcs_delta_million_su"]), ("120", "240", "120"))
        summaries = self.summaries(report)
        self.assertEqual(summaries[SOURCE, None]["modeled_observed_peak"]["msu_per_hour"], "110")
        product = summaries[SOURCE, SOURCE_PRODUCT]
        self.assertEqual(product["baseline_observed_peak"], product["modeled_observed_peak"])
        self.assertEqual(product["windows"][0]["modeled_members"], ["DEMOA1"])

    def test_source_unknown_is_not_measured_zero_target_gap_does_not_erase_copy(self):
        stored = write_inputs(self.root/"partial", gap="source")
        report = json.loads(self.build(inputs=stored)[JSON_REPORT])
        hour = report["hours"][4]
        self.assertIsNone(report["additional_million_su"])
        self.assertEqual((report["known_additional_million_su"], report["complete_clone_hours"]), ("160", 4))
        self.assertEqual((hour["known_source_million_su"], hour["known_additional_million_su"]), ("10", "10"))
        self.assertIsNone(hour["target_modeled_million_su"])
        by_name = {row["workload"]: row for row in hour["source_workloads"]}
        self.assertEqual(by_name["BATCH"]["status"], "unmeasured")
        self.assertIsNone(by_name["BATCH"]["clone_million_su"])
        self.assertEqual(by_name["ONLINE"]["clone_million_su"], "10")
        self.assertEqual(report["hours"][5]["source_workloads"][0]["clone_million_su"], "0")
        target = self.summaries(report)[TARGET, None]
        self.assertEqual((target["baseline_rankable_windows"], target["modeled_rankable_windows"]), (5, 1))
        stored = write_inputs(self.root/"resident-gap", gap="destination")
        report = json.loads(self.build(inputs=stored)[JSON_REPORT])
        hour = report["hours"][5]
        self.assertEqual(report["additional_million_su"], "160")
        self.assertEqual(hour["additional_million_su"], "10")
        self.assertIsNone(hour["target_baseline_million_su"])
        self.assertIsNone(hour["target_modeled_million_su"])

    def test_invalid_or_reused_names_fail_without_replacing_output(self):
        self.build()
        changes = [
            (lambda plan: plan["clone"]["target"].update(lpar="DEMOA1"), "already exists"),
            (lambda plan: plan["clone"]["target"].update(lpar="DEMOA2"), "already exists"),
            (lambda plan: plan["clone"]["target"].update(lpar="notValid"), "uppercase"),
            (lambda plan: plan["clone"]["target"].update(cpc="unconfigured"), "configured target"),
            (lambda plan: plan["clone"].update(effective_hour_utc="2025-01-10T09:15:00Z"), "hour"),
            (lambda plan: plan["clone"].update(effective_hour_utc="2025-01-10T14:00:00Z"), "outside"),
            (lambda plan: plan["licensing"].update(target_products=["unknown"]), "configured target products"),
            (lambda plan: plan["licensing"].update(target_products=[TARGET_PRODUCT]*2), "distinct"),
        ]
        for edit, error in changes:
            with self.subTest(error=error):
                self.build(self.edit(edit), expected_error=error)
        capture, model, mapping, original = self.inputs
        mapping.write_text(mapping.read_text() + f"OTHER,{TARGET},DEMOCLON\n")
        self.build(inputs=self.inputs, expected_error="already exists")
        mapping.write_text(f"sid,cpc,lpar\nDM02,{TARGET},DEMOA2\n")
        self.build(inputs=(capture, model, mapping, original), expected_error="not identified")
        request = self.root/"dup.json"
        request.write_text(PLAN.read_text().replace('"target":', '"target": {}, "target":'))
        self.build(request, expected_error="duplicate LPAR clone JSON key")

    def test_supported_python_syntax(self):
        for name in ("lpar_clone.py", "lpar_clone_view.py"):
            ast.parse((PROJECT/name).read_text(), feature_version=(3, 10))
