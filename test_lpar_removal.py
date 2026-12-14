"""Real report builds for timed removal, capture isolation and bound replay."""
import csv
from datetime import datetime, timedelta
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_lpar_removal import A, B, CPC, OTHER, OTHER_LPAR, RETAINED, SELECTED, SHARED, write_inputs
from lpar_removal import CSV_COLUMNS

ROOT = Path(__file__).resolve().parent
PLAN = ROOT/"examples/lpar-removal-plan.json"
REPORT = "lpar-removal.json"


class LPARRemoval(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.inputs = write_inputs(self.root)
        self.archive = self.root/"report.zip"

    def call(self, rule=PLAN, *, inputs=None, extras=(), error=None, with_map=True):
        capture, model, mapping = inputs or self.inputs
        before = self.archive.read_bytes() if self.archive.exists() else None
        args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(capture), "--model", str(model),
                "--out", str(self.archive), *extras]
        if with_map:
            args.extend(("--map", str(mapping)))
        if rule is not None:
            args.extend(("--lpar-removal", str(rule)))
        result=subprocess.run(args,capture_output=True,text=True)
        if error is not None:
            self.assertNotEqual(result.returncode,0)
            self.assertIn(error,result.stderr)
            self.assertEqual(self.archive.read_bytes() if self.archive.exists() else None,before)
            return None
        self.assertEqual(result.returncode,0,result.stderr)
        with ZipFile(self.archive) as archive:
            return {name:archive.read(name) for name in archive.namelist()}

    def request(self, modify):
        rule=json.loads(PLAN.read_bytes())
        modify(rule["removal"])
        path=self.root/"request.json"
        path.write_text(json.dumps(rule),encoding="utf-8")
        return path

    def scopes(self, report):
        self.assertTrue(all(row["cpc"]==report["removal"]["source"]["cpc"] for row in report["comparisons"]))
        return {row["product"]:row for row in report["comparisons"]}

    def test_real_cli_uses_original_factor_preserves_capture_and_exact_downloads(self):
        baseline=self.call(None)
        scenario=self.call()
        self.assertEqual(set(scenario)-set(baseline),{"lpar-removal.csv","lpar-removal.html","lpar-removal.json","lpar-removal-input.json"})
        for name in set(baseline)-{"summary.html"}:
            self.assertTrue(baseline[name]==scenario[name],name)
        self.assertIn(b'href="lpar-removal.html"',scenario["summary.html"])
        self.assertNotIn(b'href="lpar-removal.html"',baseline["summary.html"])
        report=json.loads(scenario[REPORT])
        self.assertEqual(report["baseline_roster"],[A,B])
        self.assertEqual(report["modeled_roster_after_effective"],[B])
        self.assertEqual(report["unaffected_cpcs"],[OTHER])
        self.assertEqual(report["total_removed_million_su"],"160")
        self.assertEqual((report["complete_removal_hours"],report["expected_removal_hours"]), (5,5))
        rows=report["hours"]
        self.assertEqual([row["selected_source_million_su"] for row in rows],["40","40","120","120","10","10","10","10"])
        self.assertEqual([row["retained_million_su"] for row in rows],["10","10","20","20","85","85","85","85"])
        self.assertEqual([row["removed_million_su"] for row in rows],["0","0","0","120","10","10","10","10"])
        self.assertEqual([row["baseline_less_modeled_million_su"] for row in rows],[row["removed_million_su"] for row in rows])
        scopes=self.scopes(report)
        for p in (None,SHARED):
            scope=scopes[p]
            self.assertEqual(scope["baseline_observed_peak"],dict(msu_per_hour="117.5",end_exclusive_utc=["2025-01-10T12:00:00+00:00"]))
            self.assertEqual(scope["modeled_observed_peak"],dict(msu_per_hour="85",end_exclusive_utc=["2025-01-10T14:00:00+00:00"]))
            crossing=scope["windows"][0]
            self.assertEqual([crossing[k] for k in ("baseline_msu_per_hour","modeled_msu_per_hour",
                              "modeled_endpoint_members","modeled_contributors_in_window")],["95","65",[B],[A,B]])
        selected=scopes[SELECTED]
        self.assertEqual(selected["modeled_observed_peak"]["msu_per_hour"],"50")
        self.assertFalse(selected["windows"][0]["modeled_endpoint_members"])
        self.assertEqual(selected["windows"][0]["modeled_contributors_in_window"],[A])
        self.assertEqual(selected["windows"][-1]["modeled_msu_per_hour"],"0")
        unchanged=scopes[RETAINED]
        self.assertEqual(unchanged["modeled_observed_peak"],unchanged["baseline_observed_peak"])
        exported=list(csv.DictReader(StringIO(scenario["lpar-removal.csv"].decode("utf-8-sig"))))
        self.assertEqual(tuple(exported[0]),CSV_COLUMNS)
        self.assertEqual([row["modeled_cpc_million_su"] for row in exported],[row["modeled_cpc_million_su"] for row in rows])
        self.assertEqual(scenario[REPORT],self.call(extras=("--show-prices",))[REPORT])

    def test_last_lpar_zero_and_late_effect_preserves_finished_windows(self):
        plan=self.request(lambda rule:rule.update(source=dict(cpc=OTHER,lpar=OTHER_LPAR),
                                                  effective_hour_utc="2025-01-10T08:00:00Z"))
        report=json.loads(self.call(plan)[REPORT])
        self.assertEqual(report["modeled_roster_after_effective"],[])
        self.assertEqual(report["hours"][2]["modeled_cpc_million_su"],"0")
        self.assertEqual(report["hours"][2]["retained_status"],"empty_roster")
        scopes=self.scopes(report)
        for p in (None,"OTHER-ONLY"):
            self.assertEqual(scopes[p]["windows"][0]["modeled_contributors_in_window"],[OTHER_LPAR])
            self.assertEqual(scopes[p]["windows"][0]["modeled_msu_per_hour"],"20")
            self.assertEqual(scopes[p]["windows"][-1]["modeled_msu_per_hour"],"0")
        plan=self.request(lambda rule:rule.update(source=dict(cpc=OTHER,lpar=OTHER_LPAR),
                                                  effective_hour_utc="2025-01-10T06:00:00Z"))
        report=json.loads(self.call(plan)[REPORT])
        for p in (None,"OTHER-ONLY"):
            scope=self.scopes(report)[p]
            self.assertEqual(scope["modeled_observed_peak"],{"msu_per_hour":"0","end_exclusive_utc":[]})
        plan=self.request(lambda rule:rule.update(effective_hour_utc="2025-01-10T11:00:00Z"))
        report=json.loads(self.call(plan)[REPORT])
        for p in (None,SHARED,SELECTED,RETAINED):
            row=self.scopes(report)[p]["windows"][0]
            self.assertEqual(row["baseline_msu_per_hour"],row["modeled_msu_per_hour"])
            self.assertEqual(row["baseline_members"],row["modeled_endpoint_members"])

    def test_selected_unknown_after_removal_is_not_zero_and_does_not_hide_retained(self):
        inputs=write_inputs(self.root/"source-late",gap="selected-after")
        report=json.loads(self.call(inputs=inputs)[REPORT])
        row=report["hours"][4]
        self.assertEqual((row["known_removed_million_su"],row["removed_million_su"],row["baseline_cpc_million_su"],
                          row["modeled_cpc_million_su"]),("10",None,None,"85"))
        self.assertIsNone(report["total_removed_million_su"])
        self.assertEqual(report["known_removed_million_su"],"160")
        self.assertEqual(report["complete_removal_hours"],4)
        self.assertEqual(self.scopes(report)[SHARED]["modeled_rankable_windows"],5)
        capture=write_inputs(self.root/"source-early",gap="selected-before")
        report=json.loads(self.call(inputs=capture)[REPORT])
        self.assertIsNone(self.scopes(report)[SHARED]["windows"][0]["modeled_msu_per_hour"])
        self.assertEqual(self.scopes(report)[SHARED]["windows"][-1]["modeled_msu_per_hour"],"85")
        capture=write_inputs(self.root/"resident-gap",gap="resident-after")
        report=json.loads(self.call(inputs=capture)[REPORT])
        row=report["hours"][5]
        self.assertEqual(row["removed_million_su"],"10")
        self.assertIsNone(row["modeled_cpc_million_su"])
        self.assertEqual(self.scopes(report)[SELECTED]["windows"][0]["modeled_msu_per_hour"],"50")

    def test_product_historical_anchor_uses_last_pre_removal_hour_and_exact_activity_binding(self):
        raw,base,mapping=self.inputs
        model=json.loads(base.read_bytes())
        model["products"]={SELECTED:{}}
        exact_model=self.root/"manual.json"
        exact_model.write_text(json.dumps(model))
        activity=self.root/"manual.csv"
        with activity.open("w",newline="",encoding="utf-8") as stream:
            writer=csv.writer(stream)
            writer.writerow(("cpc","lpar","hour","product","active"))
            local=datetime(2025,1,10,8)
            for index in range(8):
                when=(local+timedelta(hours=index)).isoformat()
                for cpc,partitions in model["cpcs"].items():
                    for member in partitions:
                        writer.writerow((cpc,member,when,SELECTED,int(member==A and index>=3)))
        inputs=(raw,exact_model,mapping)
        result=self.call(inputs=inputs,extras=("--activity",str(activity)))
        report=json.loads(result[REPORT])
        crossing=self.scopes(report)[SELECTED]["windows"][0]
        self.assertEqual((crossing["baseline_msu_per_hour"],crossing["modeled_msu_per_hour"]),("80","0"))
        self.assertEqual(crossing["selected_history_status"],"not_eligible")
        bound=self.root/"bound.json"
        bound.write_bytes(result["lpar-removal-input.json"])
        digest=json.loads(bound.read_bytes())["binding"]
        self.assertEqual(digest["activity_sha256"],sha256(activity.read_bytes()).hexdigest())
        self.assertEqual(digest["map_sha256"],sha256(mapping.read_bytes()).hexdigest())
        self.assertEqual(self.call(bound,inputs=inputs,extras=("--activity",str(activity)))[REPORT],result[REPORT])
        data=activity.read_text()
        activity.write_text(data.replace("2025-01-10T10:00:00,SELECTED-ONLY,0","2025-01-10T10:00:00,SELECTED-ONLY,1",1))
        self.call(bound,inputs=inputs,extras=("--activity",str(activity)),error="replay does not match")
        modeled=json.loads(self.call(inputs=inputs,extras=("--activity",str(activity)))[REPORT])
        self.assertEqual(self.scopes(modeled)[SELECTED]["windows"][0]["modeled_msu_per_hour"],"50")

    def test_removal_does_not_compose_with_a_clone_plan(self):
        clone=json.loads((ROOT/"examples/lpar-clone-plan.json").read_bytes())
        clone["licensing"]["target_products"]=["OTHER-ONLY"]
        clone_path=self.root/"clone.json"
        clone_path.write_text(json.dumps(clone))
        baseline=self.call(None,extras=("--lpar-clone",str(clone_path)))
        removed=self.call()
        together=self.call(extras=("--lpar-clone",str(clone_path)))
        for suffix in (".json",".csv",".html","-input.json"):
            self.assertEqual(baseline["lpar-clone"+suffix],together["lpar-clone"+suffix])
            self.assertEqual(removed["lpar-removal"+suffix],together["lpar-removal"+suffix])

    def test_replay_and_bad_scopes_are_atomic(self):
        result=self.call()
        bound=self.root/"bound.json"
        bound.write_bytes(result["lpar-removal-input.json"])
        again=self.call(bound)
        for path in set(result)-{"summary.html"}:
            self.assertTrue(again[path]==result[path],path)
        bound_request=json.loads(bound.read_bytes())
        bound_request["removal"]["effective_hour_utc"]="2025-01-10T10:00:00+01:00"
        bound.write_text(json.dumps(bound_request))
        self.assertEqual(self.call(bound)[REPORT],result[REPORT])
        invalids=[
            (lambda rule:rule.update(source=dict(cpc=CPC,lpar=OTHER_LPAR)),"exact configured CPC"),
            (lambda rule:rule.update(source=dict(cpc=OTHER,lpar=A)),"exact configured CPC"),
            (lambda rule:rule.update(effective_hour_utc="2025-01-10T06:30:00Z"),"hour"),
            (lambda rule:rule.update(effective_hour_utc="2025-01-10T14:00:00Z"),"outside"),
        ]
        for edit,error in invalids:
            self.call(self.request(edit),error=error)
        self.call(with_map=False,error="explicit SID map")
        duplicate=self.root/"duplicate.json"
        duplicate.write_text(PLAN.read_text().replace('"cpc":', '"cpc": "bad", "cpc":'))
        self.call(duplicate,error="duplicate LPAR removal JSON key")
        self.call(bound,inputs=write_inputs(self.root/"tampered",gap="selected-after"),error="replay does not match")
        raw,config,mapping=self.inputs
        mapping.write_text(mapping.read_text().replace(f"DM01,{CPC},{A}\n",""))
        self.call(inputs=(raw,config,mapping),error="not identified in the explicit SID map")
