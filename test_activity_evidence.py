"""Product activity, source evidence and peak eligibility in an ordinary report."""
import csv
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest

from cost_analyzer import build
from examples.benchmark_month_capture import make_inputs
from smf70 import iter_records
from test_exclude89 import EXAMPLES, MAPPING, SMF70, SMF89, TEN, PRODUCT, ELEVEN, payload, peak
from test_no89_commands import cli, read_report
from test_product_export_browser import run_browser_page


def data(page):
    return json.loads(re.search(r'<script id="report" type="application/json">(.*?)</script>', page, re.S)[1])


def report(root):
    commands = root / "ex.txt"
    commands.write_text("EXCLUDE89 CPC=AB37 IMAGE_ID=LPAR1 PRODUCT_ID=5655-018\n"
                        "          START=2025/01/10/10 RESUME=2025/01/10/11\n")
    output = root / "out.zip"
    run = cli(output, EXAMPLES / "container-command-model.json", more=("--exclude89-commands", str(commands)))
    if run.returncode:
        raise AssertionError(run.stderr)
    return read_report(output)


class Evidence(unittest.TestCase):
    def test_cli_trace_agrees_with_full_audit_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = report(Path(tmp))
        summary = data(files["summary.html"].decode())
        trace = summary["activity_trace"]
        self.assertNotIn("bands", json.dumps(trace))
        self.assertEqual(summary["exclusion_source_lines"], {"1": "1–2"})
        self.assertEqual(trace["rules"][1], {"members": [["CPC-A", "DEMOA1"]], "line": 1})
        winner = peak(payload(files))
        self.assertEqual((winner["peak_msu"], winner["hours"]), ("145", [ELEVEN]))
        records = list(csv.DictReader(io.StringIO(files["registrations.csv"].decode())))
        expected = list(csv.DictReader(io.StringIO(files["product-audit.csv"].decode())))
        decisions = {}
        for member in trace["members"]:
            cpc, lpar = member["cpc"], member["lpar"]
            hours = [h["hour"] for h in summary["hours"] if h["cpc"] == cpc]
            for hour, (covered, *entries) in zip(hours, member["hours"], strict=True):
                self.assertTrue(covered)
                for product, entry in zip(trace["products"], entries, strict=True):
                    if isinstance(entry, list):
                        code, line = entry
                        source = records[line-2]
                        self.assertEqual([source["sid"], source["system"]], member["system"])
                        self.assertEqual(source["usage_start_local"], hour)
                        self.assertEqual(trace["decisions"][code][2:], [source["product_id"], source["usage_flags_hex"]])
                    else:
                        code = entry
                    active, reason = trace["decisions"][code][:2]
                    decisions[cpc, lpar, hour, product] = (str(active), reason)
        self.assertEqual(decisions, {(r["cpc"], r["lpar"], r["hour"], r["product"]):
                                     (r["active"], r["reason"]) for r in expected})

    def test_last_hour_beyond_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture, model, mapping, _ = make_inputs(root, 8, 32, 15, True)
            build([capture], root/"out.zip", model, mapping)
            page = data(read_report(root/"out.zip")["summary.html"].decode())
        self.assertEqual(len(page["evidence"]["activity"]["rows"]), 250)
        trace = page["activity_trace"]
        member = trace["members"][-1]
        self.assertEqual(member["lpar"], "LP32")
        self.assertEqual(trace["decisions"][member["hours"][7][1]],
                         [0, "complete_extract_no_matching_registration"])


PROBE = """<script>
(async()=>{
 const snapshots=[];
 let csv;
 HTMLAnchorElement.prototype.click=function(){csv=fetch(this.href).then(response=>response.text())};
 for(const [cpc,h,product] of SELECTIONS){
   for(const [id,value] of [['cpc',cpc],['hour',h],['activityProduct',product]]){
     const el=document.getElementById(id);el.value=value;el.dispatchEvent(new Event('change'));
   }
   document.getElementById('activityExport').click();
   snapshots.push({text:document.getElementById('activityEvidence').innerText,csv:await csv});
 }
 await fetch('/result',{method:'POST',body:JSON.stringify({snapshots})});
})().catch(e=>fetch('/result',{method:'POST',body:JSON.stringify({error:String(e)})}));
</script>"""


def inspect(files, selections):
    page = files["summary.html"].decode() + PROBE.replace("SELECTIONS", json.dumps(selections))
    result = run_browser_page(page, os.environ["COST_ANALYZER_TEST_BROWSER"])
    if "snapshots" not in result:
        raise AssertionError(result)
    return [(s["text"], list(csv.DictReader(io.StringIO(s["csv"])))) for s in result["snapshots"]]


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
class EvidenceBrowser(unittest.TestCase):
    def test_hour_cpc_product_controls_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = report(Path(tmp))
        (text, ten), (_, eleven), (declared, members), (_, other) = inspect(files, [
            ["CPC-A", 2, 0], ["CPC-A", 3, 0], ["CPC-A", 2, 1], ["CPC-B", 2, 0]])
        self.assertIn("Raw product MSU 155 · Eligible MSU 55", text)
        self.assertIn("DM000001 · flags 00", text)
        self.assertEqual([(r["Site hour start"], r["Product"], r["Raw MSU"], r["Activity"], r["Peak eligibility"],
                           r["Eligible MSU"], r["EXCLUDE89 matches"]) for r in ten], [
            (TEN, PRODUCT, "100", "Active", "Withheld by EXCLUDE89", "", "#1 · lines 1–2"),
            (TEN, PRODUCT, "55", "Active", "Eligible", "55", "")])
        self.assertEqual([r["Eligible MSU"] for r in eleven], ["80", "65"])
        self.assertEqual(eleven[0]["Eligible product MSU"], "145")
        self.assertIn("NO89 command line 1", declared)
        self.assertEqual([r["Evidence"] for r in members], ["Declared member", "Outside declaration"])
        self.assertEqual((other[0]["LPAR"], other[0]["Activity"], other[0]["Eligible product MSU"]),
                         ("DEMOB1", "Inactive", "0"))

    def test_recording_gap_and_capacity_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for source, index, target in [(SMF89, 6, "89"), (SMF70, 0, "70")]:
                with source.open("rb") as stream:
                    records = list(iter_records(stream))
                del records[index]
                (root/target).write_bytes(b"".join(records))
            build([root/"70", root/"89"], root/"out.zip", EXAMPLES/"exclude89-model.json", MAPPING)
            files = read_report(root/"out.zip")
        (text, gap), (_, declared), (missing, cpu) = inspect(files, [
            ["CPC-A", 2, 0], ["CPC-A", 2, 1], ["CPC-A", 0, 1]])
        self.assertIn("Missing 89-1 recording coverage", text)
        self.assertEqual((gap[0]["Raw MSU"], gap[0]["Activity"], gap[0]["EXCLUDE89 matches"]), ("100", "Unknown", "#1"))
        self.assertEqual((gap[1]["Activity"], gap[1]["Peak eligibility"]), ("Active", "Unresolved"))
        self.assertEqual((declared[0]["Evidence"], declared[0]["Activity"]), ("Declared member", "Unknown"))
        self.assertIn("Missing capacity on DEMOA1", missing)
        self.assertEqual((cpu[0]["Activity"], cpu[0]["Raw MSU"]), ("Active", ""))
        for row in [*gap, *declared, *cpu]:
            self.assertEqual((row["Eligible MSU"], row["Eligible product MSU"]), ("", ""))
