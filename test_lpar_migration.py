"""Binary and report acceptance for whole-LPAR cross-CPC modeled moves."""
import base64
import csv
from fractions import Fraction
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_lpar_migration import INACTIVE, LPAR, RESIDENT, SOURCE, SOURCE_PRODUCT, TARGET, TARGET_PRODUCT, write_inputs
from test_product_export_browser import run_browser_page


ROOT = Path(__file__).resolve().parent


def command(inputs, output, *, with_plan=True, with_mapping=True):
    capture, config, mapping, plan = inputs
    args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(capture), "--model", str(config), "--out", str(output),
            "--show-prices"]
    if with_mapping:
        args += ["--map",str(mapping)]
    if with_plan:
        args += ["--lpar-migration",str(plan)]
    return subprocess.run(args,capture_output=True,text=True)


def report(path, *, gap=None, edit=lambda config,plan: None, name="report", with_plan=True):
    inputs = write_inputs(path, gap=gap)
    _, config, _, plan = inputs
    model, scenario = json.loads(config.read_text()), json.loads(plan.read_text())
    edit(model,scenario)
    config.write_text(json.dumps(model), encoding="utf-8")
    plan.write_text(json.dumps(scenario), encoding="utf-8")
    output = path / f"{name}.zip"
    proc = command(inputs,output,with_plan=with_plan)
    if proc.returncode:
        raise AssertionError(proc.stderr)
    return ZipFile(output)


def read(archive):
    return json.loads(archive.read("lpar-migration.json"))


def comparisons(data):
    return {(item["cpc"],item["product"]):item for item in data["comparisons"]}


class LparMigrationTests(unittest.TestCase):
    def test_binary_move_conserves_whole_partition_and_rebuilds_product_membership(self):
        with TemporaryDirectory() as temp, report(Path(temp)) as migrated, report(Path(temp),name="legacy",with_plan=False) as old:
            data = read(migrated)
            self.assertEqual(data["baseline_rosters"],{SOURCE:[LPAR],TARGET:[RESIDENT]})
            self.assertEqual(data["modeled_rosters_after_effective"],{SOURCE:[],TARGET:[LPAR,RESIDENT]})
            self.assertTrue(data["placement_evidence_complete"])
            self.assertFalse(data["all_moved_demand_admitted"])
            self.assertEqual(data["known_moved_million_su"],dict(known_demand="160",admitted="100",unplaced="60",unresolved="0"))
            peak_hour = data["hours"][3]
            self.assertEqual(peak_hour["hour_utc"],"2025-01-10T09:00:00+00:00")
            self.assertEqual([peak_hour[k] for k in
                             ("source_demand_million_su","destination_residents_million_su","destination_headroom_million_su",
                              "admitted_million_su","unplaced_million_su","affected_cpcs_baseline_million_su",
                              "affected_cpcs_modeled_million_su","affected_cpcs_residual_million_su")],
                             ["120","120","60","60","60","240","180","0"])
            self.assertEqual(peak_hour["placement_status"],["capacity_shortfall"])
            self.assertTrue(all(row["affected_cpcs_residual_million_su"] == "0" for row in data["hours"]))
            self.assertTrue(all(row["known_accounting_residual_million_su"] == "0" for row in data["hours"][3:]))
            evidence = peak_hour["captured_members"][0]
            self.assertEqual((evidence["lpar"],evidence["writer"]["sid"]), (LPAR,"DM01"))
            self.assertEqual({item["workload"]:item["million_su"] for item in evidence["workloads"]},
                             {"BATCH":"80","ONLINE":"40"})

            lookup = comparisons(data)
            cpc_src, cpc_dst = lookup[SOURCE,None],lookup[TARGET,None]
            self.assertEqual([cpc_src[key]["msu_per_hour"] for key in ("baseline_observed_peak","modeled_observed_peak")],["80","50"])
            self.assertEqual([cpc_dst[key]["msu_per_hour"] for key in ("baseline_observed_peak","modeled_observed_peak")],["80","95"])
            self.assertEqual(cpc_src["windows"][0]["modeled_members"],[])
            self.assertEqual(cpc_src["windows"][0]["modeled_contributors_in_window"],[LPAR])
            self.assertEqual(cpc_src["windows"][0]["modeled_msu_per_hour"],"50")
            self.assertEqual(cpc_dst["windows"][0]["modeled_members"],[LPAR,RESIDENT])
            source_product,target_product = lookup[SOURCE,SOURCE_PRODUCT],lookup[TARGET,TARGET_PRODUCT]
            self.assertEqual((source_product["windows"][0]["baseline_members"],source_product["windows"][0]["modeled_members"]),([LPAR],[]))
            self.assertEqual((target_product["windows"][0]["baseline_members"],target_product["windows"][0]["modeled_members"]),([RESIDENT],[LPAR,RESIDENT]))
            self.assertEqual(source_product["modeled_observed_peak"],{"msu_per_hour":"0","end_exclusive_utc":[]})
            self.assertEqual(target_product["windows"][0]["modeled_msu_per_hour"],"95")
            self.assertEqual(lookup[TARGET,INACTIVE]["baseline_observed_peak"],{"msu_per_hour":"0","end_exclusive_utc":[]})
            self.assertEqual(cpc_dst["windows"][0]["endpoint_usage_month"],"2025-01")
            for key in ("capacity.json","hourly-msu.json","activity.csv","jobs.csv","counts.json","input-digests.json"):
                self.assertEqual(migrated.read(key),old.read(key),key)
            self.assertFalse(any(name.startswith("lpar-migration") for name in old.namelist()))
            self.assertIn(b"lpar-migration.html",migrated.read("summary.html"))
            page = migrated.read("lpar-migration.html")
            for key, mime in (("csv",b"text/csv"),("input.json",b"application/json")):
                match = re.search(rb'data:'+mime+rb';charset=utf-8;base64,([A-Za-z0-9+/=]+)', page)[1]
                connector = "." if key=="csv" else "-"
                self.assertEqual(base64.b64decode(match),migrated.read("lpar-migration"+connector+key))
            self.assertFalse(any("charge" in name or "currency" in name
                                 for name in json.loads(migrated.read("lpar-migration.json"))))

    def test_partial_capture_and_missing_destination_do_not_turn_into_zero_or_shortfall(self):
        for gap, hour, known, status in (("source",4,"10","source_demand_incomplete"),
                                         ("destination",5,"10","destination_resident_demand_incomplete")):
            with self.subTest(gap=gap), TemporaryDirectory() as temp, report(Path(temp),gap=gap) as archive:
                data = read(archive)
                row = data["hours"][hour]
                self.assertIn(status,row["placement_status"])
                self.assertIsNone(row["admitted_million_su"])
                self.assertIsNone(row["unplaced_million_su"])
                self.assertIsNone(row["affected_cpcs_residual_million_su"])
                self.assertEqual(row["known_unresolved_million_su"],known)
                self.assertEqual(row["known_accounting_residual_million_su"],"0")
                self.assertFalse(data["placement_evidence_complete"])
                self.assertIsNone(data["all_moved_demand_admitted"])
                totals = data["known_moved_million_su"]
                self.assertEqual(Fraction(totals["known_demand"]),sum(Fraction(totals[key]) for key in ("admitted","unplaced","unresolved")))
                results = comparisons(data)
                self.assertLess(results[TARGET,None]["modeled_rankable_windows"],results[TARGET,None]["expected_windows"])
                if gap=="source":
                    self.assertIsNone(row["source_demand_million_su"])
                    self.assertEqual(row["source_demand_status"],"unmeasured_workload")
                    self.assertEqual(results[SOURCE,None]["modeled_rankable_windows"], results[SOURCE,None]["expected_windows"])
                else:
                    self.assertIsNone(row["destination_residents_million_su"])
                    self.assertEqual(row["captured_members"][1]["status"],"missing_72_3")

    def test_decimal_ceiling_and_explicit_empty_licensing(self):
        def edit(model,plan):
            plan["placement"]["destination_hourly_ceiling_million_su"] = "169.012345678901"
            plan["licensing"]["destination_products"] = []
        with TemporaryDirectory() as temp, report(Path(temp),edit=edit) as archive:
            data = read(archive)
            hour = data["hours"][3]
            self.assertEqual((hour["admitted_million_su"],hour["unplaced_million_su"]),("49.012345678901","70.987654321099"))
            target = comparisons(data)[TARGET,TARGET_PRODUCT]["windows"][0]
            self.assertEqual(target["modeled_members"],[RESIDENT])
            self.assertEqual(target["modeled_msu_per_hour"],"80")
            csv_row = list(csv.DictReader(io.StringIO(archive.read("lpar-migration.csv").decode("utf-8-sig"))))[3]
            self.assertEqual(csv_row["unplaced_million_su"],"70.987654321099")

    def test_resident_over_ceiling_is_not_removed_and_fully_admitted_case_is_known(self):
        for ceiling, admitted, unplaced, over in (("50","0","120",True),("300","120","0",False)):
            def edit(model,plan):
                plan["placement"]["destination_hourly_ceiling_million_su"] = ceiling
            with self.subTest(ceiling=ceiling), TemporaryDirectory() as temp, report(Path(temp),edit=edit) as archive:
                data = read(archive)
                hour = data["hours"][3]
                self.assertEqual(hour["admitted_million_su"],admitted)
                self.assertEqual(hour["unplaced_million_su"],unplaced)
                self.assertEqual("resident_over_ceiling" in hour["placement_status"],over)
                self.assertEqual(hour["destination_residents_million_su"],"120")
                self.assertEqual(hour["affected_cpcs_modeled_million_su"],"120" if over else "240")
                self.assertEqual(data["all_moved_demand_admitted"],not over)

    def test_misaligned_local_clock_leaves_usage_and_product_unknown_without_hiding_cpc(self):
        def misalign(model,plan):
            model["usage_period"] = "bmc"
            model["planning_bounds_utc"] = {"start":"2025-01-10T05:00:00Z","end":"2025-01-10T13:00:00Z"}
        with TemporaryDirectory() as temp, report(Path(temp),edit=misalign) as archive:
            data = read(archive)
            results = comparisons(data)
            self.assertGreater(results[TARGET,None]["modeled_rankable_windows"],0)
            self.assertTrue(all(w["endpoint_usage_month"] is None and w["endpoint_hour_local"] is None
                                for w in results[TARGET,None]["windows"]))
            self.assertTrue(all(w["modeled_members"] is None for w in results[TARGET,TARGET_PRODUCT]["windows"]))

    def test_bound_replay_and_invalid_inputs_fail_without_output(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)
            inputs=write_inputs(path)
            original=path/"original.zip"
            proc=command(inputs,original)
            self.assertEqual(proc.returncode,0,proc.stderr)
            _,_,_,plan=inputs
            initial=json.loads(plan.read_text())
            with ZipFile(original) as archive:
                replay=archive.read("lpar-migration-input.json")
                original_data=archive.read("lpar-migration.json")
            plan.write_bytes(replay)
            rerun=path/"rerun.zip"
            self.assertEqual(command(inputs,rerun).returncode,0)
            with ZipFile(rerun) as archive:
                self.assertEqual(archive.read("lpar-migration.json"),original_data)
            new=path/"invalid.zip"
            tampered=json.loads(replay)
            tampered["placement"]["destination_hourly_ceiling_million_su"]="999"
            plan.write_text(json.dumps(tampered))
            self.assertIn("replay does not match",command(inputs,new).stderr)
            initial["move"]["destination_cpc"]=SOURCE
            plan.write_text(json.dumps(initial))
            self.assertIn("different configured CPC",command(inputs,new).stderr)
            self.assertIn("explicit SID map",command(inputs,new,with_mapping=False).stderr)
            self.assertFalse(new.exists())

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires Chromium")
    def test_browser_navigates_from_capacity_to_admission_and_peaks(self):
        with TemporaryDirectory() as temp, report(Path(temp)) as archive:
            source=archive.read("summary.html").decode()
            target=archive.read("lpar-migration.html").decode()
        follow="""<script>document.querySelector('a[href="lpar-migration.html"]').click()</script>"""
        probe="""<script>
const cells=row=>[...row.cells].map(c=>c.textContent);
const result={totals:cells(document.querySelector('#migration-totals tbody tr')),
             peaks:cells(document.querySelector('#migration-peaks tbody tr')),
             hour:cells(document.querySelector('#migration-hours tbody').rows[3]),
             status:document.querySelector('#migration-outcome').textContent,
             downloads:[...document.querySelectorAll('a[download]')].map(a=>a.download)};
fetch('/result',{method:'POST',body:JSON.stringify(result)});
</script>"""
        got=run_browser_page(source+follow,os.environ["COST_ANALYZER_TEST_BROWSER"],{"/lpar-migration.html":target+probe})
        self.assertIn("totals",got,got)
        self.assertEqual(got["totals"],["160","100","60","0"])
        self.assertEqual(got["peaks"],[SOURCE,"CPC total","80","50","5 / 5","5 / 5"])
        self.assertEqual(got["hour"][5:],["60","60","0","240","180","0"])
        self.assertIn("does not fit",got["status"])
        self.assertEqual(got["downloads"],["lpar-migration.csv","lpar-migration-input.json"])
