"""Independent P5 contributor evidence at a fixed reported hour."""
from pathlib import Path
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_group_product_demo import write_inputs
import smf70

ROOT = Path(__file__).resolve().parent
FIGURE = ROOT / "examples/scrt-figure277-db2-reference.json"


def extract(z):
    result = json.loads(z.read("historical-peak-comparison.json"))
    original = json.loads(z.read("historical-caps.json"))
    if result != original["historical_peak_comparison"]:
        raise AssertionError("downloaded comparison disagrees with historical report data")
    return result


def replace_samples(source, path, action):
    with source.open("rb") as inp, path.open("wb") as out:
        for record in smf70.iter_records(inp):
            sample = smf70.parse_record(record) if record[5] == 70 else None
            out.write(action(record, sample) if sample else record)
    return path


class HistoricalPeakReferenceTests(unittest.TestCase):
    def test_cli_published_binding_reference_hour_is_not_the_later_modeled_winner(self):
        def make_later_win(record, sample):
            if sample.start.hour != 9 or sample.lpar not in {"LPAR2","LPAR3"}:
                return record
            changed = bytearray(record)
            sections = smf70._sections(record)
            cpu, part = sections[1][0], sections[4][0]
            # Uncap the two active writers' individually compared subtotal to 85
            # at 09:00, and set a coherent 90 MSU group limit. Do not alter 08:00.
            struct.pack_into(">I",changed,cpu+36,35 if sample.lpar=="LPAR2" else 50)
            for ix in (1,2):
                writer = part + ix*sections[4][1]
                struct.pack_into(">I",changed,writer+52,40 if ix==1 else 55)
                struct.pack_into(">I",changed,writer+68,90)
            return changed

        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            source,config=write_inputs(root)
            updated=replace_samples(source,root/"different-winner.rdw",make_later_win)
            out=root/"report.zip"
            run=subprocess.run([sys.executable,str(ROOT/"cost_analyzer.py"),str(updated),"--model",str(config),
                                "--out",str(out),"--historical-caps","--historical-peak-reference",str(FIGURE)],
                               text=True,capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr)
            with ZipFile(out) as archive:
                row=extract(archive)
                page=archive.read("historical-caps.html").decode()
                self.assertIsNone(archive.testzip())
        self.assertEqual(row["source"]["kind"],"published_example")
        self.assertIn("05 Oct 2024 - 08:00",row["source"]["printed_hour"])
        self.assertEqual(row["aligned_hour_utc"],"2024-10-05T08:00:00+00:00")
        self.assertEqual(row["modeled_peaks"]["group_candidate"]["first_peak_hour_utc"],
                         "2024-10-05T09:00:00+00:00")
        self.assertEqual(row["modeled_peaks"]["group_candidate"]["peak_msu"],"85")
        self.assertEqual((row["totals"]["raw_msu"],row["totals"]["individual_candidate_msu"],
                          row["totals"]["group_candidate_msu"],row["totals"]["reference_minus_group_msu"]),
                         ("77","72","70","0"))
        self.assertTrue(row["group_binding"])
        self.assertEqual({item["name"]:item["group_candidate_msu"] for item in row["contributors"]},
                         {"LPAR1":"0","LPAR2":"0","LPAR3":"0","LGRPA":"70"})
        self.assertIn("Supplied published-example reference, not an authenticated native capture",page)
        self.assertIn("72 MSU from LPAR2, LPAR3 versus 70 MSU (binding)",page)

    def test_cli_explains_both_db2_peak_allocations_without_a_reference(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            binary, config = write_inputs(root, tied_demo=True)
            out = root/"report.zip"
            subprocess.run([sys.executable, str(ROOT/"cost_analyzer.py"), str(binary), "--model", str(config),
                            "--out", str(out), "--historical-caps"], check=True, capture_output=True)
            with ZipFile(out) as archive:
                page = archive.read("historical-caps.html").decode()
                self.assertNotIn("historical-peak-comparison.json", archive.namelist())
        stages = page.split("How Db2 reached its peak</summary>")[1].split("</details>")[0]
        first, second = stages.split('<div class="peak-calculation">')[1:]
        self.assertIn("Raw 77 → after individual limits 72 → after group limits 70", first)
        self.assertIn('href="#writer-1-hour-1">LPAR2</a></th><td>32</td>', first)
        self.assertIn('28 + 44</td><td>72</td><td>70</td><td>Binding · group only</td><td>2</td><td>70', first)
        self.assertIn("Raw 70 → after individual limits 70 → after group limits 70", second)
        self.assertIn('href="#writer-1-hour-2">LPAR2</a></th><td>26</td>', second)
        self.assertIn('26 + 44</td><td>70</td><td>70</td><td>Nonbinding · retained by LPARs</td><td>0</td><td>0', second)

    def test_missing_writer_and_conflicting_limit_withhold_allocation_and_pin_the_reason(self):
        for failure in ("missing","conflict","assignment"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as name:
                root = Path(name)
                binary, config = write_inputs(root, tied_demo=True)
                def damage(record,sample):
                    if (sample.lpar,sample.start.hour,sample.start.minute) != ("LPAR3",8,15):
                        return record
                    if failure == "missing":
                        return b""
                    changed=bytearray(record)
                    part,width,_=smf70._sections(record)[4]
                    if failure == "assignment":
                        changed[part+2*width+60:part+2*width+68] = b"\x40"*8
                    else:
                        struct.pack_into(">I",changed,part+2*width+68,71)
                    return changed
                updated=replace_samples(binary,root/"damage.rdw",damage)
                out=root/"report.zip"
                build([updated],out,config,historical=True,historical_peak_reference=FIGURE)
                with ZipFile(out) as archive:
                    row=extract(archive)
                    page=archive.read("historical-caps.html").decode()
                self.assertEqual(row["aligned_hour_utc"],"2024-10-05T08:00:00+00:00")
                self.assertEqual(row["assessment"],"withheld")
                self.assertIsNone(row["totals"]["group_candidate_msu"])
                self.assertIsNone(row["totals"]["reference_minus_group_msu"])
                [group]=[item for item in row["contributors"] if item["kind"]=="group"]
                self.assertEqual(group["reference_p5_msu"],"70")
                self.assertIsNone(group["group_candidate_msu"])
                self.assertIsNone(group["reference_minus_group_msu"])
                [lpar3]=[item for item in row["writer_evidence"] if item["lpar"]=="LPAR3"]
                [group_row]=row["group_evidence"]
                blocked = page.split("Why the Db2 peak is unavailable</summary>")[1].split("</details>")[0]
                self.assertIn('href="#product-0-hour-1"', blocked)
                self.assertNotIn("How Db2 reached its peak", page)
                self.assertIsNone(row["modeled_peaks"]["group_candidate"]["peak_msu"])
                if failure == "assignment":
                    self.assertEqual(row["totals"]["individual_candidate_msu"], "72")
                    self.assertIn("group_name_unavailable", blocked)
                    self.assertIn("uncertain_writer_membership", blocked)
                elif failure=="missing":
                    self.assertEqual(lpar3["samples"],3)
                    self.assertIn("incomplete_hour",lpar3["capacity_issues"])
                    self.assertEqual(group_row["uncertain_writers"],["LPAR3"])
                else:
                    self.assertEqual(row["totals"]["individual_candidate_msu"],"72")
                    self.assertEqual(lpar3["group_issues"],["group_limit_changed"])
                    self.assertEqual(group_row["observed_limits"],[70,71])
                self.assertIn("After-group contributor comparison withheld",page)

    def test_scope_gating_preserves_normal_report_and_never_substitutes_hour(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            source,config=write_inputs(root)
            target=root/"report.zip"
            with self.assertRaisesRegex(ValueError,"requires --historical-caps"):
                build([source],target,config,historical_peak_reference=FIGURE)
            build([source],target,config,historical=True)
            with ZipFile(target) as archive:
                self.assertNotIn("historical-peak-comparison.json",archive.namelist())
            mismatched=json.loads(FIGURE.read_text())
            mismatched["scope"]["cpc"]="WRONG"
            selected=root/"wrong.json"
            selected.write_text(json.dumps(mismatched))
            previous=target.read_bytes()
            with self.assertRaisesRegex(ValueError,"CPC and product"):
                build([source],target,config,historical=True,historical_peak_reference=selected)
            self.assertEqual(target.read_bytes(),previous)
            model=json.loads(config.read_text())
            model["planning_bounds_utc"]={"start":"2024-10-05T06:00:00Z","end":"2024-10-05T09:00:00Z"}
            config.write_text(json.dumps(model))
            build([source],target,config,historical=True,historical_peak_reference=FIGURE)
            with ZipFile(target) as archive:
                row=extract(archive)
            self.assertIsNone(row["aligned_hour_utc"])
            self.assertIsNone(row["totals"]["raw_msu"])
            self.assertIn("No unique historical hour",row["blockers"][0])

