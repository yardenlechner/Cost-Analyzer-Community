"""Independent published sample and full synthetic reference reconciliation."""
from datetime import timedelta
from hashlib import sha256
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from analyze import run
from cost_analyzer import build
from examples.make_monthly_reference_demo import write_inputs
from monthly_reference import compare
from test_product_export_browser import run_browser_page
from usage_period import Policy

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
CAPACITY = EX / "published-hours.csv"
ACTIVITY = EX / "presence.csv"
ZOS = EX / "published-reference-zos.json"
DB2 = EX / "published-reference-db2.json"


def example():
    return json.loads(ZOS.read_text()), json.loads((EX/"model.json").read_text())


def payload(document):
    return json.dumps(document).encode()


def observed(config, intervals=CAPACITY, activity=ACTIVITY):
    return run(intervals, config, activity, allow_unknown_activity=True, include_job_scope=True)


def cli(root, reference, target):
    return subprocess.run([sys.executable, str(ROOT/"monthly_reference.py"), str(CAPACITY),
                           "--model", str(EX/"model.json"), "--activity", str(ACTIVITY),
                           "--reference", str(reference), "--out", str(target),
                           "--html", str(root/"comparison.html")], cwd=root, text=True, capture_output=True)


class MonthlyReferenceTests(unittest.TestCase):
    def test_published_arithmetic_cli_reproduces_both_sample_peaks_without_claiming_the_month(self):
        for file, samples, outside, first, second in [(ZOS,5,0,"130","110"),(DB2,3,2,"75","70")]:
            with self.subTest(product=file.stem), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                target = root/"comparison.json"
                command = cli(root,file,target)
                self.assertEqual(command.returncode,0,command.stderr)
                out = json.loads(target.read_text())
                self.assertEqual(out["assessment"],"sample_match")
                self.assertEqual([p["reference"][0] for p in out["peaks"]],[first,second])
                self.assertTrue(all(p["match"] for p in out["peaks"]))
                self.assertEqual(out["counts"]["compared_values"],samples)
                self.assertEqual(out["counts"]["outside_comparison_range"],744-samples)
                self.assertEqual(out["counts"]["extra_workbench"],outside)
                self.assertEqual(out["reference_sha256"],sha256(file.read_bytes()).hexdigest())
                page = (root/"comparison.html").read_text()
                self.assertIn("Sample agreement does not verify a monthly peak or billing",page)
                self.assertNotIn("DEMO",page)

    def test_measured_amount_and_tied_hours_are_checked_independently(self):
        ref, config = example()
        output = observed(config)
        amount_only = copy.deepcopy(ref)
        amount_only["hours"][3]["msu"] = "130.0000000000000000000000000000000000000001"
        reconciled = compare(output,config,payload(amount_only))
        self.assertEqual(reconciled["assessment"],"sample_differences")
        self.assertEqual(reconciled["hours"][3]["delta_msu"],"-0.0000000000000000000000000000000000000001")
        self.assertFalse(reconciled["peaks"][0]["match"])
        self.assertEqual(reconciled["peaks"][0]["workbench"][1], reconciled["peaks"][0]["reference"][1])
        hour_only = copy.deepcopy(ref)
        hour_only["hours"][3]["msu"],hour_only["hours"][4]["msu"] = "110","130"
        shifted = compare(output,config,payload(hour_only))
        self.assertEqual(shifted["counts"]["differences"],2)
        self.assertEqual(shifted["peaks"][0]["workbench"][0],shifted["peaks"][0]["reference"][0])
        self.assertFalse(shifted["peaks"][0]["match"])
        self.assertFalse(shifted["peaks"][1]["match"])

    def test_reference_omission_extra_hour_and_unresolved_states_are_visible(self):
        ref, config = example()
        ref["hours"].pop(1)
        ref["hours"][-1]["hour"] = "2025-01-01T05:00:00"  # Moved off declared 00:00–05:00 sample only.
        ref["hours"][1].update(state="unknown",msu=None,lpars=None)
        report = compare(observed(config),config,payload(ref))
        self.assertEqual(report["assessment"],"sample_not_verifiable")
        self.assertEqual(report["counts"]["reference"],{"measured":2,"absent":2,"unknown":1})
        self.assertEqual(report["counts"]["extra_reference"],1)
        self.assertEqual(report["counts"]["differences"],2)
        self.assertIsNone(report["peaks"])
        self.assertEqual([item["status"] for item in report["hours"]],
                         ["value_match","missing_reference","state_mismatch","value_match","missing_reference","extra_reference"])
        self.assertIsNone(report["hours"][2]["delta_msu"])

    def test_missing_workbench_capacity_unknown_activity_and_membership_mismatch(self):
        ref, config = example()
        with tempfile.TemporaryDirectory() as name:
            area = Path(name)
            capacity, activity = area/"i.csv", area/"a.csv"
            capacity.write_text(CAPACITY.read_text().replace("CPC1,A,2025-01-01T01:00:00,75\n",""))
            activity.write_text(ACTIVITY.read_text().replace("CPC1,A,2025-01-01T02:00:00,zOS,1\n",""))
            series = observed(config,capacity,activity)
        ref["hours"][0]["lpars"] = ["A"]
        report = compare(series,config,payload(ref))
        self.assertIsNone(report["peaks"])
        self.assertEqual(report["hours"][0]["status"],"membership_mismatch")
        self.assertIsNone(report["hours"][0]["delta_msu"])
        self.assertEqual(report["hours"][1]["workbench"]["state"],"missing_capacity")
        self.assertEqual(report["hours"][2]["workbench"]["state"],"unknown_activity")

    def test_same_zero_with_different_eligible_lpars_is_not_equivalent(self):
        ref, config = example()
        ref["scope"]["product"] = "Db2"
        ref["hours"] = [dict(hour=f"2025-01-01T0{i}:00:00",state="measured",msu=str(v),
                             lpars=["A"] if i < 3 else []) for i,v in enumerate([70,75,50,0,0])]
        out = compare(observed(config),config,payload(ref))
        self.assertEqual(out["hours"][3]["status"],"value_match")
        self.assertEqual(out["hours"][3]["workbench"],{"state":"measured","msu":"0","lpars":[]})
        ref["hours"][3]["lpars"] = ["A"]
        out = compare(observed(config),config,payload(ref))
        self.assertEqual(out["hours"][3]["status"],"membership_mismatch")
        self.assertIsNone(out["peaks"])

    def test_excluded_is_resolved_coverage_but_never_a_measured_zero(self):
        ref, config = example()
        config["exclude89"] = [dict(cpc="CPC1", products=["zOS"], start="2025-01-01T03:00",
                                    resume="2025-01-01T04:00")]
        ref["scope"]["basis"] = "exclude89_product_r4ha"
        ref["hours"][3].update(state="excluded",msu=None,lpars=None)
        report = compare(observed(config),config,payload(ref))
        self.assertEqual(report["counts"]["workbench"],{"measured":4,"excluded":1})
        self.assertEqual(report["hours"][3]["status"],"excluded_match")
        self.assertIsNone(report["hours"][3]["reference"]["msu"])
        self.assertEqual(report["peaks"][0]["reference"],["110",["2025-01-01T04:00:00"]])
        ref["hours"][3].update(state="measured",msu="0",lpars=[])
        incompatible = compare(observed(config),config,payload(ref))
        self.assertEqual(incompatible["hours"][3]["status"],"state_mismatch")
        self.assertIsNone(incompatible["hours"][3]["delta_msu"])
        self.assertIsNone(incompatible["peaks"])

    def test_exclusion_outside_the_comparison_range_does_not_relabel_raw_sample(self):
        ref, config = example()
        config["exclude89"] = [dict(cpc="CPC1", products=["zOS"], start="2025-01-30T22:00",
                                    resume="2025-01-30T23:00")]
        result = compare(observed(config),config,payload(ref))
        self.assertEqual(result["assessment"],"sample_match")
        ref["scope"]["basis"] = "exclude89_product_r4ha"
        with self.assertRaisesRegex(ValueError,"expected raw_product_r4ha"):
            compare(observed(config),config,payload(ref))

    def test_reject_wrong_scope_window_and_schema_without_overwriting_outputs(self):
        ref, config = example()
        changes = [
            ("scope", {"usage_period":"bmc","usage_month":"2024-12"}, "usage-period basis"),
            ("scope", {"lpar_roster":["A","C"]}, "roster"),
            ("scope", {"cpc":"same value on another CPC"}, "CPC and product"),
            ("scope", {"product":"ZOS"}, "CPC and product"),
            ("scope", {"basis":"exclude89_product_r4ha"}, "MSU basis"),
            ("coverage", {"kind":"full_period"}, "exact usage-period bounds"),
        ]
        series = observed(config)
        for key, mutation, error in changes:
            with self.subTest(mutation=mutation):
                diff = copy.deepcopy(ref)
                diff[key].update(mutation)
                with self.assertRaisesRegex(ValueError,error):
                    compare(series,config,payload(diff))
        dupe = copy.deepcopy(ref)
        dupe["hours"].append(dupe["hours"][0])
        with self.assertRaisesRegex(ValueError,"duplicate reference hour"):
            compare(series,config,payload(dupe))
        with self.assertRaisesRegex(ValueError,"duplicate reference JSON key"):
            compare(series,config,payload(ref).replace(b'"scope": {',b'"scope": {}, "scope": {'))
        bad = copy.deepcopy(ref)
        bad["hours"][0]["msu"] = 100
        with self.assertRaisesRegex(ValueError,"decimal string"):
            compare(series,config,payload(bad))
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            target, source = root/"comparison.json",root/"invalid.json"
            target.write_text("previous result")
            source.write_bytes(payload(dupe))
            self.assertNotEqual(cli(root,source,target).returncode,0)
            self.assertEqual(target.read_text(),"previous result")
            self.assertFalse((root/"comparison.html").exists())

    def test_full_bmc_period_can_validate_both_levels_and_every_tie(self):
        start = Policy({"usage_period":"bmc"}).window("2024-02")
        config = dict(cpcs={"CPC1":["A","B"]}, products={"zOS":{}}, start=start.start.isoformat(),
                      end=start.end.isoformat(), interval_minutes=60, usage_period="bmc")
        ref, _ = example()
        ref["scope"].update(usage_period="bmc",usage_month="2024-02")
        ref["coverage"].update(kind="full_period",start_local=config["start"],end_local_exclusive=config["end"])
        ref["provenance"] = {"source":"Independent synthetic February fixture","alignment":"Same invented site-local day-2 window"}
        ref["hours"] = []
        intervals, activity = ["cpc,lpar,timestamp,r4ha"], ["cpc,lpar,hour,product,active"]
        for i in range(696):
            hour = (start.start + timedelta(hours=i)).isoformat()
            # Independent fixed schedule: 70 at first/last, 60 for the two middle assignments.
            total = 70 if i in (0,695) else 60 if i in (45,275) else 20
            ref["hours"].append(dict(hour=hour,state="measured",msu=str(total),lpars=["A","B"]))
            intervals.extend([f"CPC1,A,{hour},{total-10}", f"CPC1,B,{hour},10"])
            activity.extend([f"CPC1,{l},{hour},zOS,1" for l in ("A","B")])
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            (root/"i.csv").write_text("\n".join(intervals))
            (root/"a.csv").write_text("\n".join(activity))
            series=observed(config,root/"i.csv",root/"a.csv")
            full=compare(series,config,payload(ref))
            partial=copy.deepcopy(series)
            partial["hours"].pop()
            unresolved=compare(partial,config,payload(ref))
        self.assertEqual(full["assessment"],"full_period_match")
        self.assertEqual(full["counts"]["month_expected"],696)
        self.assertEqual(full["counts"]["compared_values"],696)
        self.assertEqual(full["peaks"][0]["reference"],["70",["2024-02-02T00:00:00","2024-03-01T23:00:00"]])
        self.assertEqual(full["peaks"][1]["reference"],["60",["2024-02-03T21:00:00","2024-02-13T11:00:00"]])
        self.assertEqual(unresolved["assessment"],"full_period_not_verifiable")
        self.assertEqual(unresolved["counts"]["workbench"]["outside_model"],1)
        self.assertIsNone(unresolved["peaks"])

    def test_ordinary_binary_cli_packages_reference_as_unpriced_optional_view(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            binary,config,mapping=write_inputs(root)
            target=root/"report.zip"
            run_cli = subprocess.run([sys.executable,str(ROOT/"cost_analyzer.py"),str(binary),
                                      "--out",str(target),"--model",str(config),"--map",str(mapping),
                                      "--activity",str(ACTIVITY),"--show-prices","--monthly-reference",str(ZOS)],
                                     cwd=root,text=True,capture_output=True)
            self.assertEqual(run_cli.returncode,0,run_cli.stderr)
            with ZipFile(target) as z:
                self.assertIsNone(z.testzip())
                actual = json.loads(z.read("monthly-reference.json"))
                self.assertEqual(actual["assessment"],"sample_match")
                self.assertEqual(json.loads(z.read("input-digests.json"))["monthly_reference_sha256"],
                                 sha256(ZOS.read_bytes()).hexdigest())
                self.assertIn(b'href="monthly-reference.html"',z.read("summary.html"))
                self.assertNotIn(b'DEMO',z.read("monthly-reference.html"))
                self.assertNotIn("charge",json.dumps(actual).lower())
            control=root/"without.zip"
            build([binary],control,config,mapping,ACTIVITY)
            with ZipFile(control) as z:
                self.assertNotIn("monthly-reference.json",z.namelist())
                self.assertNotIn(b'href="monthly-reference.html"',z.read("summary.html"))
            with self.assertRaisesRegex(ValueError,"collides with an input"):
                build([binary],ZOS,config,mapping,ACTIVITY,monthly_reference=ZOS)

    @unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_chromium_reaches_the_reconciliation_from_the_normal_monthly_report(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            binary,config,mapping=write_inputs(root)
            target=root/"report.zip"
            ref, _ = example()
            ref["hours"][-1]["msu"]="111.125"
            altered=root/"ref.json"
            altered.write_bytes(payload(ref))
            build([binary],target,config,mapping,ACTIVITY,monthly_reference=altered)
            with ZipFile(target) as z:
                summary=z.read("summary.html").decode()
                reference=z.read("monthly-reference.html").decode()

        entry = """<script>
        window.addEventListener('hashchange',()=>document.querySelector('#monthly a[href="monthly-reference.html"]').click(),{once:true});
        document.querySelector('[data-view=monthly]').click();
        </script>"""
        probe = """<script>
        navigator.sendBeacon('/result',JSON.stringify({
          summary:document.querySelector('.callout').textContent,
          data:Array.from(document.querySelectorAll('tr.finding td'),c=>c.textContent),
          home:document.querySelector('a').getAttribute('href'),
        }));
        </script>"""
        got=run_browser_page(summary+entry,os.environ["COST_ANALYZER_TEST_BROWSER"],
                             {"/monthly-reference.html":reference+probe})
        self.assertIn("summary",got,got)
        self.assertIn("Sample has differences",got["summary"])
        self.assertIn("Sample agreement does not verify",got["summary"])
        self.assertEqual(got["data"],["2025-01-01 04:00:00","Measured","110","A, B",
                                     "Measured","111.125","A, B","-1.125","Different MSU"])
        self.assertEqual(got["home"],"summary.html")
