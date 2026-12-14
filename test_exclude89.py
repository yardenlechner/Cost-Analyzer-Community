"""Scoped product peaks through the ordinary capture and report workflow."""
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from test_product_export_browser import run_browser_page
from smf70 import iter_records, parse_record, read_mapping

EXAMPLES = Path(__file__).parent / "examples"
SMF70, SMF89, MAPPING = (EXAMPLES / name for name in (
    "synthetic70.rdw", "evidence89.rdw", "synthetic70-map.csv"))
PRODUCT = "DEMO-REGISTERED"
OTHER = "DEMO-DECLARED"
TEN = "2025-01-10T10:00:00"
ELEVEN = "2025-01-10T11:00:00"
RULE = dict(cpc="CPC-A", lpars=["DEMOA1"], products=[PRODUCT], start=TEN, resume=ELEVEN)


def fixture(root, entries=None, *, config_overrides=None, source=SMF70, use_credits=False):
    model = json.loads((EXAMPLES / ("reductions-model.json" if use_credits else "evidence-model.json")).read_text())
    if entries is not None:
        model["exclude89"] = entries
    model.update(config_overrides or {})
    config = root / "model.json"
    config.write_text(json.dumps(model))
    archive = root / "report.zip"
    build([source, SMF89], archive, config, mapping=MAPPING, job_windows=True, all_job_hours=True,
          show_prices=True, credits=EXAMPLES / "reductions.csv" if use_credits else None)
    with ZipFile(archive) as report:
        return {name: report.read(name) for name in report.namelist()}


def payload(report, name="capacity.json"):
    return json.loads(report[name])


def peak(report, cpc="CPC-A", product=PRODUCT):
    return next(r for r in report["peaks"] if (r["cpc"], r["product"]) == (cpc, product))


def hour(report, clock=TEN, cpc="CPC-A"):
    return next(r for r in report["hours"] if (r["cpc"], r["hour"]) == (cpc, clock))


class Exclude89(unittest.TestCase):
    def test_selected_contributor_and_resume_in_normal_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unchanged = fixture(root)
            edited = fixture(root, [RULE])
        for name in ("intervals.csv", "registrations.csv", "activity.csv", "product-audit.csv", "hourly-msu.json"):
            self.assertEqual(unchanged[name], edited[name], name)
        gross, result = payload(unchanged), payload(edited)
        self.assertEqual((peak(gross)["peak_msu"], peak(gross)["hours"]), ("155", [TEN]))
        self.assertEqual((peak(result)["peak_msu"], peak(result)["hours"]), ("145", [ELEVEN]))
        self.assertEqual((peak(result)["estimated_period_peak_charge"], peak(result)["coverage_complete"]), ("145", True))
        for cpc, product in [("CPC-A", None), ("CPC-B", PRODUCT), ("CPC-A", OTHER)]:
            self.assertEqual({k: v for k, v in peak(result, cpc, product).items() if k != "peak_scope"}, peak(gross, cpc, product))
        ten = hour(result)
        self.assertEqual(ten["lpar_means"], {"DEMOA1": "100", "DEMOA2": "55"})
        self.assertEqual(ten["active_product_lpars"][PRODUCT], ["DEMOA1", "DEMOA2"])
        self.assertEqual(ten["product_means"][PRODUCT], "55")
        self.assertEqual(ten["product_exclusions"][PRODUCT], {
            "status": "partial", "matches": {"1": ["DEMOA1"]}, "withheld_active_lpars": ["DEMOA1"],
            "eligible_lpars": ["DEMOA2"], "raw_product_msu": "155",
            "unknown_activity_lpars": [], "missing_capacity_lpars": []})
        self.assertEqual(hour(result, ELEVEN), hour(gross, ELEVEN))
        window = payload(edited, "product-jobs-1-hour-2025011010.json")
        self.assertEqual((window["active_lpars"], window["accounting"]["lpars"]), (["DEMOA2"], ["DEMOA2"]))
        self.assertEqual((window["eligible_peak_msu"], window["selected_hour_msu"],
                          window["selected_hour_raw_product_msu"]), ("145", "55", "155"))

    def test_overlap_disabled_all_members_and_group(self):
        disabled = dict(RULE, active=False, lpars="*ALL")
        overlap = dict(RULE, lpars=["demoa1", "demoa2"], products=[PRODUCT.lower()])
        all_on_b = dict(cpc="cpc-b", start=TEN, resume=ELEVEN)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            partial = payload(fixture(root, [RULE, disabled, RULE]))
            overlap_report = fixture(root, [RULE, disabled, overlap])
            all_report = fixture(root, [RULE, disabled, overlap, all_on_b])
        decision = hour(partial)["product_exclusions"][PRODUCT]
        self.assertEqual((decision["matches"], decision["withheld_active_lpars"]), ({"1": ["DEMOA1"], "3": ["DEMOA1"]}, ["DEMOA1"]))
        group = payload(overlap_report)["group_peaks"][0]
        self.assertEqual(group["hourly"][2], dict(hour=TEN, msu="0", cpc_product_msu={"CPC-A": None, "CPC-B": "0"}, excluded_cpcs=["CPC-A"]))
        report = payload(all_report)
        decision = hour(report)["product_exclusions"][PRODUCT]
        self.assertEqual((decision["status"], decision["raw_product_msu"], decision["eligible_lpars"]), ("excluded", "155", []))
        self.assertNotIn(PRODUCT, hour(report)["product_means"])
        self.assertNotIn(OTHER, hour(report, cpc="CPC-B")["product_means"])
        self.assertEqual(peak(report)["excluded_hours"], [TEN])
        self.assertTrue(peak(report)["coverage_complete"])
        self.assertEqual((report["group_peaks"][0]["excluded_hours"], report["group_peaks"][0]["missing_hours"]), ([TEN], []))
        self.assertEqual(payload(all_report, "product-jobs-1-hour-2025011010.json")["status"], "excluded_hour")

    def test_all_candidates_excluded_leaves_no_peak_or_price(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = fixture(Path(tmp), [dict(cpc="CPC-A", start="2025-01-10T08:00:00", resume="2025-01-10T12:00:00")])
        report = payload(archive)
        self.assertIsNone(peak(report)["peak_msu"])
        self.assertIsNone(peak(report)["estimated_period_peak_charge"])
        self.assertTrue(peak(report)["coverage_complete"])
        self.assertEqual(len(peak(report)["excluded_hours"]), 4)
        self.assertEqual(payload(archive, "product-jobs-1.json")["status"], "excluded_period")

    def test_unknown_presence_or_missing_capacity_never_becomes_excluded(self):
        full = dict(RULE, lpars="*ALL")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_overrides = {"registration_extract_complete": False}
            unknown = payload(fixture(root, [dict(full, start="2025-01-10T08:00:00", resume=TEN)], config_overrides=config_overrides))
            short = root / "missing.rdw"
            mapping = read_mapping(MAPPING)
            with SMF70.open("rb") as source, short.open("wb") as out:
                for raw in iter_records(source):
                    sample = parse_record(raw, mapping)
                    if not (sample.lpar == "DEMOA1" and sample.start.isoformat() == TEN):
                        out.write(raw)
            missing = payload(fixture(root, [full], source=short))
        initial = hour(unknown, "2025-01-10T08:00:00")
        self.assertNotIn(PRODUCT, initial["product_means"])
        self.assertEqual(initial["product_exclusions"][PRODUCT]["status"], "unknown_activity")
        self.assertEqual(initial["product_exclusions"][PRODUCT]["unknown_activity_lpars"], ["DEMOA2"])
        self.assertNotIn("excluded_hours", peak(unknown))
        self.assertNotIn(PRODUCT, hour(missing)["product_means"])
        self.assertEqual(hour(missing)["product_exclusions"][PRODUCT]["missing_capacity_lpars"], ["DEMOA1"])
        self.assertEqual(hour(missing)["product_exclusions"][PRODUCT]["status"], "missing_capacity")
        self.assertFalse(peak(missing)["coverage_complete"])
        self.assertEqual(missing["group_peaks"][0]["missing_hours"], [TEN])

    def test_invalid_scope_and_time_fail_with_context(self):
        invalid = [dict(RULE, cpc="F123"), dict(RULE, lpars=["DM01"]),
                   dict(RULE, products=["DM000001"]), dict(RULE, lpars=[]),
                   dict(RULE, lpars=["*", "DEMOA1"]), dict(RULE, lpars=["demoa1", "DEMOA1"]),
                   dict(RULE, start="2025-01-10T10:00:00Z"), dict(RULE, start="2025-01-10T10:15"),
                   dict(RULE, resume=TEN), dict(RULE, active="N"), dict(RULE, extra=True)]
        with tempfile.TemporaryDirectory() as tmp:
            for entry in invalid:
                with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "exclude89 rule 1"):
                    fixture(Path(tmp), [entry])

    def test_month_rollover_distinguishes_complete_excluded_and_missing(self):
        from datetime import datetime, timedelta
        import analyze
        import monthly

        start, end = "2025-01-31T23:00:00", "2025-03-01T00:00:00"
        values = [datetime.fromisoformat(start) + timedelta(hours=i) for i in range(24*28+1)]
        model = dict(start=start, end=end, interval_minutes=60, cpcs={"C": ["A"]},
                     products={"P": {"flat_if_active": "50"}}, currency="DEMO",
                     exclude89=[dict(cpc="C", start=start, resume="2025-02-01T01:00:00")])
        with tempfile.TemporaryDirectory() as tmp:
            capacity, activity = Path(tmp) / "capacity.csv", Path(tmp) / "activity.csv"
            capacity.write_text("cpc,lpar,timestamp,r4ha\n"+"".join(f"C,A,{h.isoformat()},0\n" for h in values))
            activity.write_text("cpc,lpar,hour,product,active\n"+"".join(f"C,A,{h.isoformat()},P,1\n" for h in values))
            result = analyze.run(capacity, model, activity, include_job_scope=True)
            january, february = (m["rows"][1] for m in monthly.build(result, model, include_prices=True))
            self.assertEqual((january["excluded"], january["observed"], january["levels"]), (1, 0, []))
            self.assertNotIn("charge", january)
            self.assertEqual((february["excluded"], february["observed"], february["charge"]), (1, 671, "50"))
            self.assertEqual(february["levels"][0][0], "0")  # A measured zero is still rankable.
            model["exclude89"][0]["resume"] = end
            entirely_excluded = analyze.run(capacity, model, activity, include_job_scope=True)
            february = monthly.build(entirely_excluded, model, include_prices=True)[1]["rows"][1]
            self.assertEqual((february["excluded"], february["observed"], february["levels"]), (672, 0, []))
            self.assertNotIn("charge", february)
            model["exclude89"][0]["resume"] = "2025-02-01T01:00:00"
            capacity.write_text(capacity.read_text().replace(f"C,A,{values[-1].isoformat()},0\n", ""))
            incomplete = analyze.run(capacity, model, activity, include_job_scope=True)
            february = monthly.build(incomplete, model, include_prices=True)[1]["rows"][1]
            self.assertEqual((february["excluded"], february["observed"]), (1, 670))
            self.assertNotIn("charge", february)

    def test_hourly_reductions_compose_on_same_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = fixture(Path(tmp), [RULE], use_credits=True)
        rows = payload(archive, "adjustments.json")["hours"]
        row = next(r for r in rows if (r["cpc"], r["product"], r["hour"]) == ("CPC-A", PRODUCT, TEN))
        self.assertEqual((row["gross_msu"], row["gross_exclusion_status"], row["adjusted_exclusion_status"]), ("55", "partial", "partial"))

    def test_external_reductions_require_matching_presence_at_excluded_hour(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = fixture(root, [dict(RULE, lpars="*ALL")], use_credits=True)
            activity = root / "activity.csv"
            capacity = root / "capacity.json"
            presence = list(csv.DictReader(io.StringIO(archive["activity.csv"].decode())))
            target = next(row for row in presence if (row["cpc"], row["lpar"], row["hour"], row["product"]) ==
                          ("CPC-A", "DEMOA1", TEN, PRODUCT))
            command = [sys.executable, str(EXAMPLES.parent / "reductions.py"), str(capacity), str(root / "model.json"),
                       str(EXAMPLES / "reductions.csv"), "--activity", str(activity)]

            def run(rows):
                with activity.open("w", newline="") as dest:
                    writer = csv.DictWriter(dest, fieldnames=list(target))
                    writer.writeheader()
                    writer.writerows(rows)
                return subprocess.run(command, capture_output=True, text=True, timeout=10)

            gross = payload(archive)
            # The decision audit alone also protects capacity results produced
            # without optional per-hour raw active member lists.
            for with_membership in (True, False):
                with self.subTest(with_membership=with_membership):
                    if not with_membership:
                        for observation in gross["hours"]:
                            observation.pop("active_product_lpars")
                    capacity.write_text(json.dumps(gross))
                    correct = run(presence)
                    self.assertEqual(correct.returncode, 0, correct.stderr)
                    self.assertEqual(json.loads(correct.stdout), payload(archive, "adjustments.json"))
                    omitted = [row for row in presence if row is not target]
                    changed = [dict(row, active="0") if row is target else row for row in presence]
                    for alternate in (omitted, changed):
                        rejected = run(alternate)
                        self.assertEqual(rejected.returncode, 2, rejected.stderr)
                        self.assertIn("gross product activity differs from supplied presence", rejected.stderr)


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
class Exclude89Browser(unittest.TestCase):
    def test_monthly_and_ordinary_csvs_in_the_generated_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = fixture(Path(tmp), [RULE, dict(RULE, start="2025-01-10T08:00:00", resume="2025-01-10T09:00:00", lpars="*ALL")])
        probe = """<script>
(async()=>{
 const rows=id=>Array.from(document.querySelectorAll('#'+id+' tbody tr'),
    tr=>Array.from(tr.cells,td=>td.textContent));
 const selector=document.getElementById('gridproduct');
 selector.value='DEMO-REGISTERED';selector.dispatchEvent(new Event('change'));
 const grid=rows('productgrid');
 const blobs=new Map(), makeURL=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const url=makeURL(blob);blobs.set(url,blob);return url};
 let csv;
 HTMLAnchorElement.prototype.click=function(){csv=blobs.get(this.href).text()};
 document.getElementById('exportproducts').click();
 const gridCsv=await csv;
 document.querySelector('[data-view="monthly"]').click();
 await new Promise(resolve=>addEventListener('hashchange',resolve,{once:true}));
 document.getElementById('monthCsv').click();
 const monthly=rows('monthReport');
 const monthCsv=await csv;
 document.querySelector('[data-view="quality"]').click();
 await new Promise(resolve=>addEventListener('hashchange',resolve,{once:true}));
 await fetch('/result',{method:'POST',body:JSON.stringify({grid,monthly,gridCsv,monthCsv,audit:rows('exclusionAudit')})});
})().catch(e=>fetch('/result',{method:'POST',body:JSON.stringify({error:String(e)})}));
</script>"""
        result = run_browser_page(report["summary.html"].decode() + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("monthly", result, result)
        row = next(r for r in result["monthly"] if r[:2] == ["CPC-A", PRODUCT])
        self.assertEqual(row[2:8], ["145 [1]", ELEVEN.replace("T", " "), "85 [1]", "2025-01-10 09:00:00", "3 / 744", "1"])
        self.assertEqual(result["grid"][0][3:], ["—", "70", "Excluded", "DEMOA1", "—", "—"])
        self.assertEqual(result["grid"][2][3:], ["55", "155", "Partially excluded", "DEMOA1", "—", "55"])
        self.assertEqual(result["grid"][3][3:], ["145", "145", "Unchanged", "—", "80", "65"])
        grid_csv = list(csv.DictReader(io.StringIO(result["gridCsv"].lstrip("\ufeff"))))
        self.assertEqual((grid_csv[0]["Eligible MSU"], grid_csv[0]["Peak scope"], grid_csv[0]["Raw product MSU"]),
                         ("", "Excluded", "70"))
        self.assertEqual((grid_csv[2]["Eligible MSU"], grid_csv[2]["Withheld active LPARs"]), ("55", "DEMOA1"))
        month_csv = list(csv.DictReader(io.StringIO(result["monthCsv"].lstrip("\ufeff"))))
        exported = next(r for r in month_csv if (r["CPC"], r["Scope"]) == ("CPC-A", PRODUCT))
        self.assertEqual((exported["Peak MSU"], exported["Rankable hours"], exported["Excluded hours"]), ("145 [1]", "3 / 744", "1"))
        self.assertEqual(exported["Peak basis"], "Product R4HA with modeled EXCLUDE89")
        self.assertEqual([[r[2],r[4]] for r in result["audit"]], [[PRODUCT,"Excluded"], [PRODUCT,"Partially excluded"]])
