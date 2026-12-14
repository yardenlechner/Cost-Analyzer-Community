"""CLI and browser acceptance for effective MVM scope and the shared usage-period CSV."""
import csv
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_usage_period_demo import DECLARED, MAP, REGISTERED, write_inputs
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
FAMILY = "DEMO FAMILY"
PRE = "2024-02-01T23:00:00"
POST = "2024-02-02T00:00:00"
LATE = "2024-02-02T01:00:00"


def report(path, mode="bmc", *, name="report", edit=lambda model: None):
    captures, config = write_inputs(path, mvm_audit=True)
    model = json.loads(config.read_text())
    if mode is None:
        model.pop("usage_period")
    else:
        model["usage_period"] = mode
    edit(model)
    config.write_text(json.dumps(model))
    target = path / (name + ".zip")
    subprocess.run([sys.executable, str(ROOT/"cost_analyzer.py"), *map(str, captures), "--model", str(config),
                    "--map", str(MAP), "--out", str(target), "--show-prices"], check=True, capture_output=True)
    return ZipFile(target)


def rows(data):
    return list(csv.DictReader(StringIO(data.decode("utf-8-sig"), newline="")))


def read(archive):
    return json.loads(archive.read("mvm-monthly.json")), archive.read("mvm-monthly.csv")


def series(data):
    return {(month["usage"], row["cpc"], row["version"]): row
            for month in data["months"] for row in month["rows"]}


class MvmUsageScopeTests(unittest.TestCase):
    def test_two_usage_labels_and_calendar_default_preserve_distinct_family_and_members(self):
        with TemporaryDirectory() as tmp, report(Path(tmp)) as bmc, report(Path(tmp), "calendar", name="calendar") as explicit, \
                report(Path(tmp), None, name="default") as default:
            bmc_data, bmc_csv = read(bmc)
            default_data, default_csv = read(default)
            self.assertEqual((default_data, default_csv), read(explicit))
            self.assertEqual(bmc.read("intervals.csv"), explicit.read("intervals.csv"))
            self.assertEqual(bmc.read("registrations.csv"), explicit.read("registrations.csv"))
        config = bmc_data["configuration"]
        self.assertEqual(config, {"usage_period":"bmc", "families":{FAMILY:[REGISTERED,DECLARED]},
                                  "cpc_months":{"CPC-A":["2024-01","2024-02"],"CPC-B":["2024-02"]}})
        jan, feb = bmc_data["months"]
        self.assertEqual([(m["usage"],m["period_start"],m["period_end_exclusive"],m["expected_hours"],m["billing"])
                          for m in (jan,feb)],
                         [("2024-01","2024-01-02T00:00:00","2024-02-02T00:00:00",744,"2024-04"),
                          ("2024-02","2024-02-02T00:00:00","2024-03-02T00:00:00",696,None)])
        self.assertEqual({(m["usage"],row["cpc"]) for m in bmc_data["months"] for row in m["rows"]},
                         {("2024-01","CPC-A"),("2024-02","CPC-A"),("2024-02","CPC-B")})
        monthly = series(bmc_data)
        jan_family, jan_reg, jan_decl = (monthly["2024-01","CPC-A",v] for v in (None,REGISTERED,DECLARED))
        feb_family, feb_reg, feb_decl = (monthly["2024-02","CPC-A",v] for v in (None,REGISTERED,DECLARED))
        self.assertEqual([row["hours"][-1]["msu"] for row in (jan_family,jan_reg,jan_decl)], ["155","155","100"])
        self.assertEqual([row["hours"][0]["msu"] for row in (feb_family,feb_reg,feb_decl)], ["145","145","80"])
        self.assertEqual([row["hours"][-1]["hour"] for row in (jan_family,jan_reg,jan_decl)], [PRE]*3)
        self.assertEqual([row["hours"][0]["hour"] for row in (feb_family,feb_reg,feb_decl)], [POST]*3)
        self.assertEqual(jan_family["hours"][-1]["lpars"], {"DEMOA1":"100","DEMOA2":"55"})
        self.assertEqual(feb_family["hours"][0]["lpars"], {"DEMOA1":"80","DEMOA2":"65"})
        self.assertEqual(jan_family["levels"], [["250",["2024-02-01T20:00:00"]],["155",[PRE]]])
        self.assertEqual(feb_family["levels"], [["145",[POST]],["100",[LATE]]])
        self.assertEqual(jan_reg["levels"][0], ["155",[PRE]])
        self.assertEqual(feb_reg["levels"], [["145",[POST]]])
        self.assertEqual([jan_family["hours"][i]["status"] for i in (1,2)], ["missing_capacity", "unknown_activity"])
        self.assertEqual([jan_family["hours"][i]["msu"] for i in (1,2)], [None,None])
        self.assertEqual([feb_reg["hours"][1][k] for k in ("status","msu")], ["excluded",None])
        self.assertEqual(jan_family["outside_model"], 740)
        self.assertEqual(feb_family["outside_model"], 694)
        beta = monthly["2024-02","CPC-B",None]
        self.assertEqual(beta["levels"], [["90",[POST]],["0",[LATE]]])
        self.assertEqual([beta["hours"][1][k] for k in ("status","msu","lpars")], ["inactive","0",{}])
        self.assertEqual(monthly["2024-02","CPC-B",DECLARED]["levels"], [["0",[POST,LATE]]])
        [calendar_feb] = default_data["months"]
        self.assertEqual((calendar_feb["period_start"],calendar_feb["period_end_exclusive"]),
                         ("2024-02-01T00:00:00","2024-03-01T00:00:00"))
        calendar = series(default_data)["2024-02","CPC-A",REGISTERED]
        self.assertEqual(calendar["levels"], [["155",[PRE]],["145",[POST]]])
        self.assertEqual({row["Site-local calendar usage month"] for row in rows(default_csv)}, {"2024-02"})
        parsed = rows(bmc_csv)
        self.assertEqual(len(parsed),9)
        self.assertFalse(any("charge" in key.casefold() for key in parsed[0]))
        for row in parsed:
            self.assertEqual(json.loads(row["Configured family versions (JSON)"]), [REGISTERED,DECLARED])
            self.assertEqual(row["Billing month"],"2024-04" if row["Usage month"]=="2024-01" else "")
            self.assertEqual(row["Expected period hours"],"744" if row["Usage month"]=="2024-01" else "696")
        self.assertEqual(parsed[0]["Missing capacity hours"],"1")
        self.assertEqual(parsed[0]["Unknown activity hours"],"1")
        self.assertEqual(parsed[-1]["First peak MSU [hours]"],"0 [2]")
        self.assertEqual(parsed[-1]["Second distinct MSU [hours]"],"")

    def test_uncovered_declarations_and_no_mvm_opt_in(self):
        def future(model):
            model["mvm"]["cpc_months"] = {"CPC-A":["2024-03"], "CPC-B":["2024-04"]}

        def no_family(model):
            del model["mvm"]

        with TemporaryDirectory() as tmp, report(Path(tmp), edit=future) as only_future, \
                report(Path(tmp), edit=no_family, name="no-mvm") as no_mvm:
            data, contents = read(only_future)
            self.assertEqual(data["months"], [])
            self.assertEqual(data["configuration"]["cpc_months"], {"CPC-A":["2024-03"],"CPC-B":["2024-04"]})
            self.assertTrue(contents.startswith(b'\xef\xbb\xbf"Usage month"'))
            self.assertEqual(rows(contents), [])
            self.assertFalse(any(name.startswith("mvm-") for name in no_mvm.namelist()))
            self.assertNotIn("mvm",document(no_mvm)[1])

    def test_scope_and_csv_formula_prefix_remain_safe(self):
        label = '\ufeff=CALL("<payload>")'
        def edit(model):
            model["mvm"]["families"][label] = model["mvm"]["families"].pop(FAMILY)
        with TemporaryDirectory() as tmp, report(Path(tmp), edit=edit) as archive:
            self.assertEqual(rows(archive.read("mvm-monthly.csv"))[0]["Family"], "'" + label)
            page, data = document(archive)
            self.assertNotIn("<payload>", page)
            self.assertEqual(data["mvm"]["configuration"]["families"][label], [REGISTERED,DECLARED])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires Chromium")
    def test_browser_audits_unopted_selection_and_exports_exact_archive_slice(self):
        with TemporaryDirectory() as tmp, report(Path(tmp)) as archive:
            page, _ = document(archive)
            encoded = archive.read("mvm-monthly.csv").decode("utf-8-sig").splitlines(keepends=True)
        probe = """<script>
const ready=hash=>new Promise((resolve,reject)=>{
  function wait(){if(location.hash===hash){clearInterval(token);clearTimeout(timeout);resolve()}}
  const token=setInterval(wait,15),timeout=setTimeout(()=>{clearInterval(token);reject(new Error(location.hash))},4000);
});
(async()=>{
  const id=x=>document.getElementById(x), cpc=x=>document.querySelector('#monthCpcs input[value="'+x+'"]');
  const ship=x=>navigator.sendBeacon('/result',JSON.stringify(x));
  let blob; URL.createObjectURL=value=>{blob=value;return 'blob:test'};
  HTMLAnchorElement.prototype.click=function(){};
  document.querySelector('[data-view="monthly"]').click();
  await ready('#monthly');
  id('mvmCsv').click();const jan=await blob.text();
  cpc('CPC-A').click();
  await ready('#monthly?usage=2024-01&cpc=CPC-B');
  const unopted={bounds:id('mvmPeriod').textContent,visible:!id('mvmPeriod').hidden,
    cpc:id('mvmCpcConfiguration').textContent,roster:id('mvmRosterStatus').textContent,disabled:id('mvmCsv').disabled};
  id('usageMonth').value='2024-02';id('usageMonth').onchange();
  await ready('#monthly?usage=2024-02&cpc=CPC-B');
  id('mvmCsv').click();const feb=await blob.text();
  ship({jan,feb,unopted,bounds:id('mvmPeriod').textContent,configuration:id('mvmFamilyConfiguration').textContent,
    row:document.querySelector('#mvmReport tbody tr').textContent});
})().catch(error=>navigator.sendBeacon('/result',JSON.stringify({error:String(error)})));
</script>"""
        got = run_browser_page(page+probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("jan",got,got)
        self.assertEqual(got["jan"].lstrip("\ufeff"), encoded[0]+''.join(encoded[1:4]))
        self.assertEqual(got["feb"].lstrip("\ufeff"), encoded[0]+''.join(encoded[-3:]))
        self.assertIn("2024-02-02 00:00:00 exclusive",got["unopted"]["bounds"])
        self.assertTrue(got["unopted"]["visible"])
        self.assertTrue(got["unopted"]["disabled"])
        self.assertIn("CPC-B · Not opted in for 2024-01 · Configured usage months: 2024-02",got["unopted"]["cpc"])
        self.assertIn("not effective",got["unopted"]["roster"])
        self.assertIn("2024-03-02 00:00:00 exclusive",got["bounds"])
        self.assertIn("DEMO FAMILY · DEMO-REGISTERED, DEMO-DECLARED",got["configuration"])
        self.assertIn("90 [1]",got["row"])
        self.assertIn("0 [1]",got["row"])
