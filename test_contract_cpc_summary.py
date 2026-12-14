"""Verify the actual CLI and selected CPC chart/exports against a binary oracle."""
from base64 import b64decode
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from contract_cpc_summary import csv_bytes
from examples.make_contract_cpc_summary_demo import write_inputs
from test_product_export_browser import run_browser_page

ROOT=Path(__file__).resolve().parent
PROJECTIONS=ROOT/"examples"/"demo-cpc-peak-projections.csv"
REPORT="contract-cpc-summary"


def command(inputs, out, *, enabled=True, projections=None, more=()):
    binary,model,mapping=inputs
    opts=["--contract-cpc-summary"] if enabled else []
    if projections is not None:
        opts.extend(["--cpc-peak-projections",str(projections)])
    return [sys.executable,str(ROOT/"cost_analyzer.py"),str(binary),"--model",str(model),
            "--map",str(mapping),"--out",str(out),*opts,*more]


def run(inputs, out, **kw):
    subprocess.run(command(inputs,out,**kw),check=True,capture_output=True)


def data(archive):
    return json.loads(archive.read(REPORT+".json"))


def by_month(report):
    return {(row["cpc"],row["billing_month"]):row for row in report["rows"]}


class ContractCpcSummaryTests(unittest.TestCase):
    def test_real_cli_noncoincident_peaks_projection_zero_and_unmodified_efficiency(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_inputs(root)
            baseline,report=root/"base.zip",root/"report.zip"
            opts=["--monthly-usage-efficiency"]
            run(inputs,baseline,enabled=False,more=opts)
            run(inputs,report,projections=PROJECTIONS,more=opts)
            with ZipFile(baseline) as old, ZipFile(report) as new:
                self.assertFalse(any(name.startswith(REPORT) for name in old.namelist()))
                self.assertEqual(set(new.namelist())-set(old.namelist()),{REPORT+x for x in (".json",".csv",".html")})
                for name in set(old.namelist())-{"summary.html","input-digests.json"}:
                    self.assertEqual(old.read(name),new.read(name),name)
                self.assertIn(b'href="contract-cpc-summary.html"',new.read("summary.html"))
                self.assertEqual(json.loads(new.read("input-digests.json"))["cpc_peak_projections_sha256"],
                                 sha256(PROJECTIONS.read_bytes()).hexdigest())
                efficiency=json.loads(new.read("monthly-usage-efficiency.json"))["rows"]
                self.assertTrue(all(row["dispatch_hours"]==0 for row in efficiency))
                trend=data(new)
                self.assertEqual(new.read(REPORT+".csv"),csv_bytes(trend))
            self.assertEqual(trend["cpcs"],["CPC-A","CPC-B","CPC-C"])
            self.assertEqual(len(trend["rows"]),9)
            rows=by_month(trend)
            a,b,c=(rows[key,"2024-04"] for key in trend["cpcs"])
            self.assertEqual((a["observed_peak_r4ha_msu_per_hour"],a["projected_peak_r4ha_msu_per_hour"],
                              a["usage_month"],a["billing_month"],a["expected_hours"]),("100","111","2024-01","2024-04",744))
            self.assertEqual(a["observed_peak_hours_local"],["2024-02-01T23:00:00"])
            self.assertEqual(a["observed_peak_hours_utc"],["2024-02-01T21:00:00+00:00"])
            self.assertEqual((b["observed_peak_r4ha_msu_per_hour"],b["projected_peak_r4ha_msu_per_hour"]),("125","0"))
            self.assertEqual(b["observed_peak_hours_local"],["2024-01-03T12:00:00"])
            self.assertEqual((c["observed_status"],c["observed_peak_r4ha_msu_per_hour"],
                              len(c["observed_peak_hours_local"])),("complete","0",744))
            future=rows["CPC-A","2024-06"]
            self.assertEqual((future["observed_status"],future["observed_peak_r4ha_msu_per_hour"],
                              future["projected_peak_r4ha_msu_per_hour"]),
                             ("outside_capture",None,"175.1250000000000000000000001"))

    def test_partial_scope_conflict_and_unmapped_audit(self):
        expected={
            "gap":("partial","37",695,"42.5"),
            "clock":("unverified_scope",None,0,"42.5"),
            "unmapped":("complete",None,696,None),
        }
        with TemporaryDirectory() as temp:
            root=Path(temp)
            for variant,(status,sample,hours,forecast) in expected.items():
                with self.subTest(variant=variant):
                    inputs=write_inputs(root/variant,variant=variant)
                    out=root/(variant+".zip")
                    run(inputs,out,projections=None if variant=="unmapped" else PROJECTIONS)
                    with ZipFile(out) as archive:
                        all_rows=by_month(data(archive))
                        chart=archive.read(REPORT+".html").decode()
                    row=all_rows["CPC-A",None if variant=="unmapped" else "2024-05"]
                    self.assertEqual((row["observed_status"],row["partial_sample_peak_r4ha_msu_per_hour"],
                                      row["raw_r4ha_hours"],row["projected_peak_r4ha_msu_per_hour"]),
                                     (status,sample,hours,forecast))
                    self.assertEqual(all_rows["CPC-B","2024-04"]["observed_peak_r4ha_msu_per_hour"],"125")
                    if variant=="unmapped":
                        self.assertEqual((row["row_kind"],row["observed_peak_r4ha_msu_per_hour"]),("unmapped_usage","40"))
                        self.assertNotIn(("CPC-A","2024-05"),all_rows)
                        self.assertIn("Observed usage without a billing mapping",chart)
                    else:
                        self.assertIsNone(row["observed_peak_r4ha_msu_per_hour"])
                        self.assertEqual(row["observed_peak_hours_local"],[])
                        self.assertNotIn('data-peak-row="cpc-billing-0-1" aria-label="2024-05 · Observed raw peak',chart)

    def test_mismatched_billing_mapping_bad_projections_and_input_protection(self):
        header="cpc,usage_month,billing_month,projected_peak_r4ha_msu_per_hour\n"
        valid="CPC-A,2024-01,2024-04,0\n"
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_inputs(root)
            out,proj=root/"report.zip",root/"projection.csv"
            out.write_bytes(b"old")
            def fail(error,**kwargs):
                result=subprocess.run(command(inputs,out,**kwargs),capture_output=True)
                self.assertEqual(result.returncode,2,result)
                self.assertIn(error.encode(),result.stderr)
                self.assertEqual(out.read_bytes(),b"old")
            for text,error in [
                (valid*2,"duplicate CPC projection"),("NO-CPC,2024-01,2024-04,1\n","CPC must be configured"),
                ("CPC-A,2024-01,2024-05,12\n","must match the explicit"),("CPC-A,2024-01,2024-04,-2\n","nonnegative"),
                ("CPC-A,2024-01,2024-04,\n","nonnegative"),("CPC-A,2024-01,2024-04\n","incomplete or ambiguous"),
            ]:
                proj.write_text(header+text)
                fail(error,projections=proj)
            proj.write_text(header+valid)
            fail("requires --contract-cpc-summary",enabled=False,projections=proj)
            collision=subprocess.run(command(inputs,proj,projections=proj),capture_output=True)
            self.assertEqual(collision.returncode,2)
            self.assertIn(b"output collides with an input",collision.stderr)
            cfg=inputs[1]
            model=json.loads(cfg.read_text())
            model["billing_months"]["2024-02"]="2024-04"
            cfg.write_text(json.dumps(model))
            fail("maps to more than one usage month")
            model["billing_months"]["2024-02"]="2024-05"
            cfg.write_text(json.dumps(model).replace('"2024-01": "2024-04"', '"2024-01": "2024-03", "2024-01": "2024-04"'))
            fail("duplicate JSON key '2024-01'")
            legacy=root/"legacy.zip"
            run(inputs,legacy,enabled=False)
            with ZipFile(legacy) as archive:
                self.assertNotIn(REPORT+".csv",archive.namelist())

    def test_native_machine_change_keeps_peaks_but_does_not_join_the_observed_line(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_inputs(root,variant="move")
            out=root/"report.zip"
            run(inputs,out)
            with ZipFile(out) as archive:
                rows=by_month(data(archive))
                page=archive.read(REPORT+".html").decode()
            a,b=(rows["CPC-A",month] for month in ("2024-04","2024-05"))
            self.assertEqual((a["observed_peak_r4ha_msu_per_hour"],b["observed_peak_r4ha_msu_per_hour"]),("100","40"))
            self.assertNotEqual(a["physical_cpc"],b["physical_cpc"])
            scope=page.split('id="cpc-trend-0"',1)[1].split("</section>",1)[0]
            self.assertNotIn('class="observed-segment"',scope)
            self.assertEqual(scope.count('class="observed-point"'),2)
            self.assertIn("Different verified physical CPCs",scope)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_selected_three_two_one_and_empty_cpcs_produce_exact_downloads(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_inputs(root)
            out=root/"report.zip"
            run(inputs,out,projections=PROJECTIONS)
            with ZipFile(out) as z:
                landing=z.read("summary.html").decode()
                chart=z.read(REPORT+".html").decode()
                trend=data(z)
                expected=z.read(REPORT+".csv")
        start="""<script>document.querySelector('a[href="contract-cpc-summary.html"]').click()</script>"""
        probe="""<script>
        (async()=>{
          const $=id=>document.getElementById(id);
          const box=[...document.querySelectorAll('[data-cpc-choice]')];
          const headings=()=>[...document.querySelectorAll('[data-cpc-panel]:not([hidden]) h2')].map(x=>x.textContent);
          const selected=$('contract-cpc-selected-csv');
          const csv=async()=>btoa(String.fromCharCode(...new Uint8Array(await (await fetch(selected.href)).arrayBuffer())));
          const all=await csv(), allNames=headings();
          box[2].click();
          const two=await csv(), twoNames=headings();
          const a=document.querySelector('#cpc-trend-0 .observed-point');
          const b=document.querySelector('#cpc-trend-1 .observed-point');
          a.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
          const focus=document.activeElement.id;
          const aY=Number(a.querySelector('circle').getAttribute('cy')),bY=Number(b.querySelector('circle').getAttribute('cy'));
          const projectedZero=[...document.querySelectorAll('#cpc-trend-1 .projected-point')].some(x=>x.textContent.includes('· 0 MSU/h'));
          const projectedGap=document.querySelectorAll('#cpc-trend-1 .projected-segment').length;
          box[0].click();
          const one=await csv(), oneNames=headings();
          $('contract-cpc-select-none').click();
          const noDownload=selected.hidden&&!selected.getAttribute('href'), none=headings();
          $('contract-cpc-select-all').click();
          const reset=headings();
          await fetch('/result',{method:'POST',body:JSON.stringify({all,allNames,two,twoNames,focus,aY,bY,projectedZero,
            projectedGap,one,oneNames,noDownload,none,reset})});
        })();
        </script>"""
        outcome=run_browser_page(landing+start,os.environ["COST_ANALYZER_TEST_BROWSER"],{f"/{REPORT}.html":chart+probe})
        self.assertIn("allNames",outcome,outcome.keys())
        self.assertEqual(outcome["allNames"],trend["cpcs"])
        self.assertEqual(outcome["twoNames"],["CPC-A","CPC-B"])
        self.assertEqual(outcome["oneNames"],["CPC-B"])
        self.assertEqual(outcome["focus"],"cpc-billing-0-0")
        self.assertGreater(outcome["aY"],outcome["bY"])
        self.assertTrue(outcome["projectedZero"])
        self.assertEqual(outcome["projectedGap"],0)
        self.assertTrue(outcome["noDownload"])
        self.assertEqual(outcome["none"],[])
        self.assertEqual(outcome["reset"],trend["cpcs"])
        self.assertEqual(b64decode(outcome["all"]),expected)
        subset=dict(trend,rows=[row for row in trend["rows"] if row["cpc"] in {"CPC-A","CPC-B"}])
        self.assertEqual(b64decode(outcome["two"]),csv_bytes(subset))
        self.assertEqual(b64decode(outcome["one"]),csv_bytes(trend,"CPC-B"))
