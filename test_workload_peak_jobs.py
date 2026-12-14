"""Acceptance for explicit workload membership in ordinary product Job/STC reports."""
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_product_jobs import A, B, PRODUCT
from examples.make_workload_peak_jobs import RESTART, START, TICKS_PER_MINUTE, write
from smf30 import parse_record
from smf70 import iter_records
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent


def workbench(directory, *, with_map=True, with_rollup=True, options=(), edit=lambda capture, assignments: None, tag="report"):
    capture, model, sids, assignments = write(directory)
    edit(capture, assignments)
    output = directory / f"{tag}.zip"
    args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(capture), "--model", str(model), "--map", str(sids),
            "--peak-jobs", "--out", str(output), *options]
    if with_rollup:
        args.append("--workload-rollup")
    if with_map:
        args.extend(["--workload-job-map", str(assignments)])
    return subprocess.run(args, capture_output=True, text=True), output


def expect(directory, **options):
    result, output = workbench(directory, **options)
    if result.returncode:
        raise AssertionError(result.stderr)
    return ZipFile(output)


def manifest(archive, product):
    index = json.loads(archive.read("product-job-windows.json"))
    return next(row for row in index if row["product"] == product)


def details(archive, product=PRODUCT):
    row = manifest(archive, product)
    return json.loads(archive.read(row["json"]))


def read_csv(archive, member):
    return list(csv.DictReader(StringIO(archive.read(member).decode("utf-8-sig"))))


class WorkloadPeakJobsTests(unittest.TestCase):
    def test_binary_cli_peak_scope_restarted_run_and_exact_hour_overlap(self):
        with TemporaryDirectory() as tmp, expect(Path(tmp), options=("--show-prices",)) as archive:
            detail = details(archive)
            self.assertEqual(detail["selected_hour"], RESTART)
            self.assertEqual(detail["active_lpars"], [A])
            self.assertEqual(detail["accounting"]["quality"]["exact_duplicate_rows"], 1)
            self.assertNotIn("_workload_evidence", detail["accounting"])
            wlm = detail["workload_jobs"]
            batch, online = wlm["workloads"]
            self.assertEqual([batch["workload"], online["workload"]], ["BATCH", "ONLINE"])
            self.assertEqual([(job["job"],job["reader_start_local"],job["jes_id"]) for job in batch["jobs"]],
                             [("BATCH001", START, "JOB00001"),("CROSSJOB", START, "JOB00003")])
            self.assertEqual([(job["job"],job["reader_start_local"],job["jes_id"]) for job in online["jobs"]],
                             [("ONLINE01", START, "STC00002"),("BATCH001", RESTART, "JOB00001")])
            cross = batch["jobs"][1]
            keys = ("hour_local", "hour_utc", "cpt_seconds", "cps_seconds", "observed_gp_msu", "observed_peak_contribution_msu")
            self.assertEqual([[row[k] for k in keys] for row in cross["matched_hours"]],
                             [["2025-01-10T10:00:00","2025-01-10T08:00:00+00:00","30","10","4","1"],
                              [RESTART,"2025-01-10T09:00:00+00:00","60","20","8","2"]])
            last = batch["coverage"][-1]
            self.assertEqual(last["wlm_gp_seconds"], "800")
            self.assertEqual(last["unresolved_reasons"], {"missing_run_identity":1,"no_run_mapping":1})
            self.assertEqual([(last[x]["cpt_seconds"], last[x]["cps_seconds"])
                              for x in ("selected","other","unresolved","captured_mapped")],
                             [("60","20"),("1200","0"),("37","3"),("1297","23")])
            self.assertEqual(batch["coverage"][0]["selected"]["cpt_seconds"], "0")
            self.assertIsNone(batch["coverage"][0]["unresolved"]["cpt_seconds"])
            digest = sha256((Path(tmp)/"workload-job-map.csv").read_bytes()).hexdigest()
            self.assertEqual(json.loads(archive.read("input-digests.json"))["workload_job_map_sha256"], digest)
            job_export = read_csv(archive, wlm["exports"]["jobs"])
            self.assertEqual([row["observed_gp_msu"] for row in job_export if row["job"] == "CROSSJOB"], ["4", "8"])
            self.assertTrue(all("charge" not in key and "currency" not in key and "cost" not in key for key in job_export[0]))
            totals_export = read_csv(archive, wlm["exports"]["coverage"])
            selected_row = next(r for r in totals_export if (r["workload"], r["hour_local"]) == ("BATCH", RESTART))
            self.assertEqual([selected_row[k] for k in ("selected_cpt_seconds","unresolved_cpt_seconds","captured_mapped_cps_seconds")],
                             ["60","37","23"])

    def test_different_product_peak_respects_lpar_and_missing_72_3(self):
        with TemporaryDirectory() as tmp, expect(Path(tmp)) as archive:
            different = details(archive, "B-ONLY")
            self.assertEqual((different["selected_hour"], different["active_lpars"]), ("2025-01-10T15:00:00", [B]))
            batch, online = different["workload_jobs"]["workloads"]
            found = batch["jobs"][0]
            self.assertEqual((found["job"],found["lpar"]), ("OTHERJOB",B))
            self.assertEqual([hour["observed_gp_msu"] for hour in found["matched_hours"]], ["0"]*3)
            self.assertEqual(found["withheld_hours"], [{"hour_local":"2025-01-10T13:00:00", "reason":"changed_roster"}])
            missing = batch["coverage"][1]
            self.assertIsNone(missing["wlm_gp_seconds"])
            self.assertEqual(missing["unresolved_reasons"], {"no_run_mapping":4,"changed_roster":4})
            self.assertFalse(online["jobs"])
            self.assertTrue(all(row["unresolved"]["cpt_seconds"] == "100" for row in online["coverage"]))

    def test_no_map_is_unknown_and_prior_accounting_is_byte_compatible(self):
        with TemporaryDirectory() as tmp, expect(Path(tmp), with_map=False) as unknown, \
                expect(Path(tmp), with_map=False, with_rollup=False, tag="legacy") as legacy, \
                expect(Path(tmp), tag="classified") as classified:
            same = details(legacy)
            self.assertNotIn("workload_jobs", same)
            for archive in (unknown, classified):
                self.assertEqual(details(archive)["accounting"], same["accounting"])
                self.assertEqual(archive.read("product-job-windows.json"), legacy.read("product-job-windows.json"))
            self.assertEqual(unknown.read("workload-rollup.json"), classified.read("workload-rollup.json"))
            wlm = details(unknown)["workload_jobs"]
            self.assertFalse(wlm["map_supplied"])
            for row in wlm["workloads"]:
                self.assertFalse(row["jobs"])
                self.assertEqual(row["coverage"][-1]["unresolved"]["cpt_seconds"], "1297")
                self.assertEqual(row["coverage"][-1]["unresolved"]["cps_seconds"], "23")
            self.assertEqual(read_csv(unknown, wlm["exports"]["jobs"]), [])

    def test_smftod_clock_must_agree_with_wlm_writer_clock(self):
        def shift_tod(capture, assignments):
            rows = list(iter_records(BytesIO(capture.read_bytes())))
            with capture.open("wb") as out:
                for raw in rows:
                    row = bytearray(raw)
                    if row[5] == 30 and row[14:18] == "DM01".encode("cp037"):
                        ident = struct.unpack_from(">I", row, 32)[0]
                        left, right = struct.unpack_from(">QQ", row, ident+148)
                        struct.pack_into(">QQ", row, ident+148, left+60*TICKS_PER_MINUTE, right+60*TICKS_PER_MINUTE)
                    out.write(row)

        with TemporaryDirectory() as tmp, expect(Path(tmp), edit=shift_tod) as archive:
            batch = details(archive)["workload_jobs"]["workloads"][0]
            self.assertFalse(batch["jobs"])
            self.assertEqual(batch["coverage"][-1]["unresolved_reasons"]["tod_clock_mismatch"], 9)

    def test_native_type30_system_and_sysplex_must_agree_when_available(self):
        for system, plex, expected in [
            ("SYS1","PLEX",None), ("FOREIGN","PLEX","writer_subsystem_mismatch"),
            ("SYS1","OTHER","writer_subsystem_mismatch"), ("SYS1","","no_sysplex"),
            ("SYS1","PLEX","invalid_smf30_subsystem"),
        ]:
            def native(capture, assignments):
                records = list(iter_records(BytesIO(capture.read_bytes())))
                with capture.open("wb") as out:
                    for raw in records:
                        parsed = parse_record(raw)
                        row = bytearray(raw)
                        if parsed and parsed["job"] == "CROSSJOB":
                            offset = len(row)
                            row.extend(bytes(38))
                            struct.pack_into(">H", row, 0, len(row))
                            struct.pack_into(">IHH", row, 24, offset, 37 if expected == "invalid_smf30_subsystem" else 38, 1)
                            row[offset+22:offset+30] = system.ljust(8).encode("cp037")
                            row[offset+30:offset+38] = plex.ljust(8).encode("cp037")
                        out.write(row)

            with self.subTest(system=system, plex=plex, expected=expected), TemporaryDirectory() as tmp, \
                    expect(Path(tmp), tag="native", edit=native) as archive, expect(Path(tmp), tag="legacy") as original:
                self.assertEqual(archive.read("jobs.csv"), original.read("jobs.csv"))
                self.assertEqual(details(archive)["accounting"], details(original)["accounting"])
                batch = details(archive)["workload_jobs"]["workloads"][0]
                if expected in (None, "no_sysplex"):
                    cross = next(j for j in batch["jobs"] if j["job"] == "CROSSJOB")
                    self.assertEqual(cross["matched_hours"][1]["smf30_writer_evidence"],
                                     [{"system":system, "sysplex":plex, "status":"recorded"}])
                else:
                    self.assertNotIn("CROSSJOB", [j["job"] for j in batch["jobs"]])
                    self.assertEqual(batch["coverage"][-1]["unresolved_reasons"][expected], 1)
                    self.assertEqual(batch["coverage"][-1]["unresolved"]["cpt_seconds"], "97")

    def test_map_must_not_duplicate_full_run_or_conflict_with_site(self):
        def duplicate(capture, assignments):
            original = assignments.read_text(encoding="utf-8")
            assignments.write_text(original + original.splitlines()[1] + "\n", encoding="utf-8")

        def wrong_site(capture, assignments):
            original = assignments.read_text(encoding="utf-8")
            assignments.write_text(original.replace("DEMOA1,DM01", "DEMOA2,DM01", 1), encoding="utf-8")

        with TemporaryDirectory() as tmp:
            for edit, message in [(duplicate,"duplicate run assignment"), (wrong_site,"match the report model and SID map")]:
                with self.subTest(case=message):
                    result, output = workbench(Path(tmp), edit=edit)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(message, result.stderr)
                    self.assertFalse(output.exists())
            result, output = workbench(Path(tmp), with_rollup=False)
            self.assertIn("--workload-job-map requires --peak-jobs, --workload-rollup", result.stderr)
            self.assertFalse(output.exists())

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_browser_workload_and_lpar_switch(self):
        with TemporaryDirectory() as tmp, expect(Path(tmp)) as archive:
            row = manifest(archive, "DEMO-DECLARED")
            summary, url, panel = archive.read("summary.html").decode(), row["html"], archive.read(row["html"]).decode()
        entry = f"""<script>document.querySelector('a[href="{url}"]').click()</script>"""
        probe = """<script>
const select = document.querySelector('#workload-job-choice');
const jobs = () => [...document.querySelectorAll('#workload-matched-jobs tbody tr')].map(r=>r.cells[0].textContent);
const initial = jobs();
select.value = "1"; select.dispatchEvent(new Event('change'));
const next = jobs();
const lpar = document.querySelector('#product-ranking input[value="DEMOA1"]');
lpar.checked = false; lpar.dispatchEvent(new Event('change',{bubbles:true}));
const filtered = jobs(), coverage = document.querySelectorAll('#workload-job-coverage tbody tr').length;
fetch('/result',{method:'POST',body:JSON.stringify({initial,next,filtered,coverage,
  disabled:document.querySelector('#workload-job-download').disabled})});
</script>"""
        result = run_browser_page(summary+entry, os.environ["COST_ANALYZER_TEST_BROWSER"], {"/"+url: panel+probe})
        self.assertEqual(result, {"initial":["OTHERJOB"]*3,"next":["ONLINE01"]*4+["BATCH001"]*4,"filtered":[],
                                  "coverage":4,"disabled":True})
