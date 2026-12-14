import csv
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import smf30
from peak_jobs import build, load_mapping, html

EX = Path(__file__).parent / "examples"
HOUR = "2025-01-10T11:00:00"
CPC = "3931-02-0000000000000001"
BASE = datetime(2025, 1, 1)


def sample(start, duration=3600, *, cpu="120", srb="20", sid="A", reader="2025-01-01T00:00:00", name="JOB"):
    local = datetime.fromisoformat(start)
    stamp = (int((local-BASE).total_seconds()) + 10000000)*1000000*4096
    return dict(sid=sid, subtype="2", job=name, jes_id="JOB00001", step="GO", step_number=1,
                interval_start_local=start, interval_start_tod_hex=f"{stamp:016x}",
                interval_end_tod_hex=f"{stamp+duration*1000000*4096:016x}",
                step_cpu_seconds=cpu, step_srb_seconds=srb, reader_start_local=reader, timer_flags_hex="0000")


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.jobs = self.directory / "jobs.csv"
        self.mapping = {"A": ("C","L1"),"B":("C","L2")}

    def emit(self, rows, *, legacy=False):
        fields = tuple(k for k in smf30.FIELDS if not legacy or k != "reader_start_local")
        with self.jobs.open("w", newline="") as f:
            w = csv.DictWriter(f, fields, extrasaction="ignore");w.writeheader();w.writerows(rows)

    def test_distribute_filter_and_reused_identifier(self):
        lower = sample("2025-01-10T07:45:00", 1800)
        middle = sample("2025-01-10T09:45:00", 1800, reader="2025-01-10T09:00:00",cpu="60",srb="")
        upper = sample("2025-01-10T11:45:00", 1800, reader="2025-01-10T09:00:00",cpu="6",srb="0")
        self.emit([lower,lower,middle,upper,sample("2025-01-10T12:00:00"),sample("2025-01-10T10:00:00",sid="B")])
        r = build(self.jobs,self.mapping,"C",HOUR,lpars=["L1"])
        self.assertEqual((r["window_start"],r["window_end_exclusive"]),("2025-01-10T08:00:00","2025-01-10T12:00:00"))
        self.assertEqual([s["cpt_seconds"] for s in r["jobs"]],["63","60"])
        self.assertEqual([h["cpt_seconds"] for h in r["mapped_captured_by_hour"]],["60","30","30","3"])
        self.assertEqual(r["quality"]["exact_duplicate_rows"],1)
        self.assertEqual(r["quality"]["invalid_mapped_timers"],{"srb":1})
        self.assertEqual(r["quality"]["other_cpc_or_lpar_rows"],1)
        self.assertEqual(r["jobs"][0]["srb_seconds"],"0")
        self.assertEqual(r["quality"]["prorated_rows"],3)

    def test_unassigned_and_legacy(self):
        self.emit([sample("2025-01-10T10:00:00"),sample("2025-01-10T10:00:00",sid="X")],legacy=True)
        r = build(self.jobs,self.mapping,"C",HOUR)
        self.assertEqual(r["jobs"],[])
        self.assertEqual(r["quality"]["lpars_without_records"],["L2"])
        self.assertIsNone(r["quality"]["complete_job_capture"])
        self.assertEqual(r["quality"]["unassigned"]["unmapped_sid"]["cpt_seconds"],"120")
        self.assertEqual(r["quality"]["unassigned"]["missing_run_identity"]["cpt_seconds"],"120")
        self.assertEqual(r["mapped_captured_by_hour"][2]["cpt_seconds"],"120")

    def test_timed_mapping_and_conflicts(self):
        mapping_file=self.directory/"map.csv"
        mapping_file.write_text("sid,cpc,lpar,valid_from,valid_until\nA,C,L1,2025-01-10T08:00,2025-01-10T09:00\nA,C,L2,2025-01-10T09:00,2025-01-10T12:00\n")
        self.emit([sample("2025-01-10T08:45:00",1800)])
        r=build(self.jobs,load_mapping(mapping_file),"C",HOUR)
        self.assertEqual(r["quality"]["unassigned"]["mapping_transition"]["cpt_seconds"],"120")
        first=sample("2025-01-10T09:00:00")
        self.emit([first,dict(first,step_cpu_seconds="8")])
        with self.assertRaisesRegex(ValueError,"conflicting duplicate"):
            build(self.jobs,self.mapping,"C",HOUR)
        self.emit([first,sample("2025-01-10T09:30:00")])
        with self.assertRaisesRegex(ValueError,"overlapping intervals"):
            build(self.jobs,self.mapping,"C",HOUR)

    def test_synthetic_binary_capture(self):
        smf30.convert([EX/"committee.rdw"], self.jobs)
        r=build(self.jobs,load_mapping(EX/"committee-job-map.csv"),CPC,HOUR)
        self.assertEqual([(j["job"],j["rank"],j["cpt_seconds"]) for j in r["jobs"]],
                         [("BATCH001",1,"1600"),("ONLINE01",1,"1600")])
        self.assertEqual(r["quality"]["mapped_interval_rows"],32)
        self.assertIn("BATCH001",html(r))
