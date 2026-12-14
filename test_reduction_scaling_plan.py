"""End-to-end reduction scaling, replay binding and exact adjusted evidence."""
from base64 import b64decode
import csv
from datetime import timedelta
from io import StringIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_usage_period_demo import START, write_inputs as usage_inputs
from make_demo import SYSTEMS, ebcdic
import smf70
from test_product_export_browser import run_browser_page

ROOT=Path(__file__).resolve().parent
EX=ROOT/"examples"
BASE=[EX/"synthetic70.rdw",EX/"evidence89.rdw"]
MODEL=EX/"reductions-model.json"
CREDITS=EX/"reductions.csv"
SIDS=EX/"synthetic70-map.csv"
PLAN=EX/"demo-reduction-scaling-plan.json"
ZCAP=EX/"demo-reduction-scaling-zcap.json"
PREFIX="reduction-scaling"


def command(out, *, plan=PLAN, credits=CREDITS, model=MODEL, mapping=SIDS, inputs=BASE):
    flags=[] if plan is None else ["--reduction-scaling-plan",str(plan)]
    if credits is not None:
        flags+=["--reductions",str(credits)]
    return [sys.executable,str(ROOT/"cost_analyzer.py"),*map(str,inputs),"--model",str(model),
            "--map",str(mapping),"--out",str(out),*flags]


def run(out, **kw):
    subprocess.run(command(out,**kw),capture_output=True,check=True)


def opened(archive):
    return json.loads(archive.read(PREFIX+".json"))


def keyed(rows,*keys):
    return {tuple(row[key] for key in keys):row for row in rows}


def parsed(raw):
    return list(csv.DictReader(StringIO(raw.decode("utf-8-sig"))))


class ReductionScalingTests(unittest.TestCase):
    def test_normal_archive_negative_positive_identity_and_byte_unchanged_baseline(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            baseline,modeled=root/"base.zip",root/"modeled.zip"
            run(baseline,plan=None)
            run(modeled)
            with ZipFile(baseline) as plain, ZipFile(modeled) as changed:
                add={PREFIX+ext for ext in (".json",".csv",".html","-plan.json","-effective.csv")}
                self.assertEqual(set(changed.namelist())-set(plain.namelist()),add)
                for member in set(plain.namelist())-{"input-digests.json","summary.html"}:
                    self.assertEqual(plain.read(member),changed.read(member),member)
                self.assertIn(b'href="reduction-scaling.html"',changed.read("summary.html"))
                ret=opened(changed)
                comp=keyed(parsed(changed.read(PREFIX+"-effective.csv")),"cpc","lpar","hour","component")
            before=keyed(parsed(CREDITS.read_bytes()),"cpc","lpar","hour","component")
            target=("CPC-A","DEMOA1","2025-01-10T10:00:00","Mobile")
            self.assertEqual(comp[target]["reduction_msu"],"7")
            self.assertEqual({k:v for k,v in before.items() if k!=target},{k:v for k,v in comp.items() if k!=target})
            p=keyed(ret["peaks"],"cpc","product")
            cpc=p["CPC-A",None]
            self.assertEqual((cpc["gross_msu"],cpc["baseline_adjusted_msu"],cpc["modeled_adjusted_msu"],
                              cpc["modeled_minus_baseline_msu"],cpc["full_usage_month"]),("155","140","143","3",False))
            self.assertEqual(cpc["baseline_peak_hours"],["2025-01-10T09:00:00","2025-01-10T11:00:00"])
            self.assertEqual(cpc["modeled_peak_hours"],["2025-01-10T10:00:00"])
            self.assertEqual(p["CPC-A","DEMO-REGISTERED"]["modeled_adjusted_msu"],"148")
            self.assertEqual(p["CPC-A","DEMO-DECLARED"]["modeled_minus_baseline_msu"],"0")
            self.assertEqual(p["CPC-B",None]["modeled_minus_baseline_msu"],"0")
            run(modeled,plan=ZCAP)
            with ZipFile(modeled) as result:
                rows=keyed(opened(result)["peaks"],"cpc","product")
            self.assertEqual(rows["CPC-A",None]["modeled_adjusted_msu"],"135")
            self.assertEqual(rows["CPC-A","DEMO-REGISTERED"]["modeled_minus_baseline_msu"],"0")
            identity=root/"identity.json"
            identity.write_text(json.dumps(dict(json.loads(PLAN.read_text()),percent="0")))
            run(modeled,plan=identity)
            with ZipFile(modeled) as result:
                no_change=opened(result)
            self.assertTrue(all(h["baseline_adjusted_msu"]==h["modeled_adjusted_msu"] for h in no_change["hours"]))
            self.assertEqual(no_change["factor"],"1")

    def test_missing_remains_missing_at_minus_100_and_gross_unavailable_withholds_adjustment(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            plan,credits,report=(root/x for x in ("plan.json","credits.csv","report.zip"))
            plan.write_text(json.dumps(dict(json.loads(PLAN.read_text()),end_exclusive="2025-01-10T12:00:00",percent="-100")))
            credits.write_text("".join(line for line in CREDITS.read_text().splitlines(keepends=True)
                if not line.startswith("CPC-A,DEMOA1,2025-01-10T11:00:00,Mobile,")))
            run(report,plan=plan,credits=credits)
            with ZipFile(report) as z:
                ret=opened(z)
                effective=parsed(z.read(PREFIX+"-effective.csv"))
            state={row["hour"]:row for row in ret["component_hours"]}
            self.assertEqual(state["2025-01-10T10:00:00"]["modeled_component_msu"],"0")
            self.assertEqual((state["2025-01-10T11:00:00"]["component_evidence"],state["2025-01-10T11:00:00"]["modeled_component_msu"]),
                             ("missing_component",None))
            self.assertFalse(any(row["cpc"]=="CPC-A" and row["lpar"]=="DEMOA1" and row["hour"]=="2025-01-10T11:00:00"
                                 and row["component"]=="Mobile" for row in effective))
            h=keyed(ret["hours"],"cpc","product","hour")
            stamp="2025-01-10T11:00:00"
            self.assertIsNone(h["CPC-A",None,stamp]["modeled_adjusted_msu"])
            self.assertEqual(h["CPC-A",None,stamp]["modeled_status"],"missing_component")
            self.assertEqual(h["CPC-A","DEMO-DECLARED",stamp]["modeled_adjusted_msu"],"80")
            incomplete=root/"incomplete.rdw"
            with BASE[0].open("rb") as source,incomplete.open("wb") as result:
                for frame in smf70.iter_records(source):
                    interval=smf70.parse_record(frame,smf70.read_mapping(SIDS))
                    if not (interval.lpar=="DEMOA1" and interval.start.isoformat()=="2025-01-10T10:00:00"):
                        result.write(frame)
            run(report,inputs=[incomplete,BASE[1]])
            with ZipFile(report) as z:
                ret=opened(z)
            self.assertEqual(ret["component_hours"][0]["component_evidence"],"gross_unavailable")
            self.assertEqual(ret["component_hours"][0]["modeled_component_msu"],"7")
            row=keyed(ret["hours"],"cpc","product","hour")["CPC-A",None,"2025-01-10T10:00:00"]
            self.assertEqual((row["modeled_status"],row["modeled_adjusted_msu"]),("missing_capacity",None))

    def test_replay_requires_same_map_model_and_credit_bytes(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            out,replay,changed_map,changed_credits,changed_model=(root/x for x in (
                "report.zip","replay.json","map.csv","credits.csv","model.json"))
            run(out)
            with ZipFile(out) as z:
                replay.write_bytes(z.read(PREFIX+"-plan.json"))
                expected={key:z.read(key) for key in z.namelist() if key.startswith(PREFIX)}
            run(out,plan=replay)
            with ZipFile(out) as z:
                self.assertEqual({key:z.read(key) for key in expected},expected)
            original=out.read_bytes()
            changed_map.write_text(SIDS.read_text().replace("DEMOA1","KEEP").replace("DEMOA2","DEMOA1").replace("KEEP","DEMOA2"))
            changed_credits.write_text(CREDITS.read_text().replace("Mobile,35","Mobile,34"))
            altered=dict(json.loads(MODEL.read_text()),usage_period="bmc")
            changed_model.write_text(json.dumps(altered))
            for kwargs in (dict(mapping=changed_map),dict(credits=changed_credits),dict(model=changed_model)):
                failed=subprocess.run(command(out,plan=replay,**kwargs),capture_output=True)
                self.assertEqual(failed.returncode,2)
                self.assertIn(b"requires the original model, capture, SID map, reductions and resolved activity",failed.stderr)
                self.assertEqual(out.read_bytes(),original)

    def test_exact_over_credit_and_invalid_inputs_rejected(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            out,plan,credits,model=(root/x for x in ("report.zip","plan.json","credits.csv","model.json"))
            out.write_bytes(b"prior")
            nominal=json.loads(PLAN.read_text())
            for change, error in [
                ({"percent":"-101"},"more than 100 percent"),({"percent":1.5},"signed plain decimal"),
                ({"percent":"1e2"},"signed plain decimal"),({"start":"2025-01-10"},"explicit whole site-local ISO hour"),
                ({"end_exclusive":"2025-01-10"},"explicit whole site-local ISO hour"),
                ({"start":"2025-01-10T10:00:00+00:00"},"explicit whole site-local ISO hour"),
                ({"end_exclusive":"2025-01-10T13:00:00"},"inside the modeled"),
                ({"component":"mobile"},"exact declared"),({"component":"Other"},"only Mobile or zCAP"),
                ({"lpar":"DEMOB1"},"configured CPC/LPAR"),({"percent":"+500"},"exceed raw LAC"),
            ]:
                with self.subTest(change=change):
                    plan.write_text(json.dumps(dict(nominal,**change)))
                    failed=subprocess.run(command(out,plan=plan),capture_output=True)
                    self.assertEqual(failed.returncode,2)
                    self.assertIn(error.encode(),failed.stderr)
                    self.assertEqual(out.read_bytes(),b"prior")
            with self.subTest(change="no supplied target evidence"):
                plan.write_text(json.dumps(nominal))
                credits.write_text("".join(line for line in CREDITS.read_text().splitlines(keepends=True)
                    if not line.startswith("CPC-A,DEMOA1,2025-01-10T10:00:00,Mobile,")))
                attempt=subprocess.run(command(out,plan=plan,credits=credits),capture_output=True)
                self.assertIn(b"no supplied target component evidence",attempt.stderr)
            plan.write_text(json.dumps(dict(nominal,percent="+125")))
            config=json.loads(MODEL.read_text())
            config["reduction_policy"]["components"].append("Other")
            model.write_text(json.dumps(config))
            base=CREDITS.read_text().replace("10:00:00,Mobile,35","10:00:00,Mobile,40").replace(
                                            "CPC-A,DEMOA1,2025-01-10T10:00:00,zCAP,0","CPC-A,DEMOA1,2025-01-10T10:00:00,zCAP,10")
            credits.write_text(base+"CPC-A,DEMOA1,2025-01-10T10:00:00,Other,0\n")
            run(out,plan=plan,model=model,credits=credits)
            with ZipFile(out) as archive:
                ret=opened(archive)
            self.assertEqual(ret["component_hours"][0]["modeled_component_msu"],"90")
            self.assertEqual(ret["factor"],"2.25")
            previous=out.read_bytes()
            credits.write_text(base+"CPC-A,DEMOA1,2025-01-10T10:00:00,Other,0.000000000000000000000000000001\n")
            failed=subprocess.run(command(out,plan=plan,model=model,credits=credits),capture_output=True)
            self.assertEqual(failed.returncode,2)
            self.assertIn(b"modeled combined reductions exceed raw LAC",failed.stderr)
            self.assertEqual(out.read_bytes(),previous)

    def test_effective_window_crosses_usage_boundary_and_conflicting_writer_clock_blocks_scope(self):
        with TemporaryDirectory() as name:
            root=Path(name)
            inputs,model=usage_inputs(root)
            config=json.loads(model.read_text())
            config["reduction_policy"]=json.loads(MODEL.read_text())["reduction_policy"]
            model.write_text(json.dumps(config))
            credits,plan,out=root/"credits.csv",root/"plan.json",root/"report.zip"
            with credits.open("w",newline="",encoding="utf-8") as stream:
                writer=csv.writer(stream)
                writer.writerow(("cpc","lpar","hour","component","reduction_msu"))
                for index in range(6):
                    stamp=(START+index*timedelta(hours=1)).isoformat()
                    for cpc,_,_,lpar,_,_ in SYSTEMS:
                        writer.writerows(((cpc,lpar,stamp,"Mobile",10),(cpc,lpar,stamp,"zCAP",0)))
            plan.write_text(json.dumps(dict(json.loads(PLAN.read_text()),
                start="2024-02-01T23:00:00",end_exclusive="2024-02-02T01:00:00",percent="+50")))
            run(out,plan=plan,credits=credits,model=model,inputs=inputs)
            with ZipFile(out) as archive:
                ret=opened(archive)
            self.assertEqual([(line["usage_month"],line["modeled_component_msu"]) for line in ret["component_hours"]],
                             [("2024-01","15"),("2024-02","15")])
            scope=keyed(ret["hours"],"cpc","product","hour")
            excluded=scope["CPC-A","DEMO-REGISTERED","2024-02-02T01:00:00"]
            self.assertEqual((excluded["modeled_status"],excluded["modeled_adjusted_msu"]),("excluded",None))
            conflict=root/"conflict.rdw"
            with inputs[0].open("rb") as source,conflict.open("wb") as output:
                for frame in smf70.iter_records(source):
                    interval=smf70.parse_record(frame,smf70.read_mapping(SIDS))
                    record=bytearray(frame)
                    product=struct.unpack_from(">I",record,28)[0]
                    record[product+88:product+96]=ebcdic("PLEX",8)
                    record[product+96:product+104]=ebcdic(interval.sid,8)
                    offset=3600 if interval.lpar=="DEMOA2" and interval.start.hour==23 else 7200
                    struct.pack_into(">q",record,product+60,offset*1000000*4096)
                    output.write(record)
            fail=subprocess.run(command(out,plan=plan,credits=credits,model=model,inputs=[conflict,inputs[1]]),
                                capture_output=True)
            self.assertEqual(fail.returncode,2)
            self.assertIn(b"conflicting recorded writer clocks inside reduction scaling window",fail.stderr)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_browser_uses_report_link_and_exports_all_exact_evidence(self):
        with TemporaryDirectory() as name:
            out=Path(name)/"report.zip"
            run(out)
            with ZipFile(out) as archive:
                summary=archive.read("summary.html").decode()
                view=archive.read(PREFIX+".html").decode()
                expected={key:archive.read(key) for key in (PREFIX+".csv",PREFIX+"-plan.json",PREFIX+"-effective.csv")}
        start="""<script>document.querySelector('a[href="reduction-scaling.html"]').click()</script>"""
        probe="""<script>
(async()=>{
 const before=document.querySelector('[data-scaling-panel]:not([hidden]) h3').textContent;
 const picker=document.getElementById('scaling-scope-picker');
 picker.value='2';picker.dispatchEvent(new Event('change',{bubbles:true}));
 const picked=document.querySelector('[data-scaling-panel]:not([hidden]) h3').textContent;
 const component=[...document.querySelectorAll('#scaling-component td')].map(x=>x.textContent);
 const links=Array.from(document.querySelectorAll('a[download]'));
 const files=await Promise.all(links.map(async a=>[a.download,
  btoa(String.fromCharCode(...new Uint8Array(await(await fetch(a.href)).arrayBuffer())))]));
 await fetch('/result',{method:'POST',body:JSON.stringify({before,picked,component,files})});
})();
</script>"""
        got=run_browser_page(summary+start,os.environ["COST_ANALYZER_TEST_BROWSER"],{f"/{PREFIX}.html":view+probe})
        self.assertIn("CPC total",got["before"])
        self.assertIn("DEMO-REGISTERED",got["picked"])
        self.assertEqual(got["component"][-4:],["100","35","7","Scaled supplied amount"])
        self.assertEqual({k:b64decode(v) for k,v in got["files"]},expected)
