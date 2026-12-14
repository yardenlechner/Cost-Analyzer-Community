"""Cross-component acceptance checks using independent hand-calculated expectations."""
import csv
import json
from datetime import timedelta, timezone
from decimal import Decimal
from pathlib import Path
import struct
import tempfile
import unittest
from zipfile import ZipFile

import cost_analyzer
from make_demo import rdw_record, START, SYSTEMS


EX = Path(__file__).resolve().parent/"examples"
REAL_ALIAS = "3931-02-0000000000000001"


class ReviewRound(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def test_extracted_job_windows_and_boundary(self):
        import peak_jobs

        path = self.work/"mixed.zip"
        cost_analyzer.build([EX/"committee.rdw"],path,EX/"committee-model.json")
        with ZipFile(path) as z:
            jobs = z.extract("jobs.csv",self.work)
        mapping = {"DM01":(REAL_ALIAS,"DEMOA1")}
        for hour, expected in [(11,1600),(12,1300),(13,1000)]:
            site = f"2025-01-10T{hour}:00:00"
            report = peak_jobs.build(jobs,mapping,REAL_ALIAS,site)
            entries = {r["job"]:r for r in report["jobs"]}
            self.assertEqual(Decimal(str(entries["BATCH001"]["cpt_seconds"])),1600)
            self.assertEqual(Decimal(str(entries["ONLINE01"]["cpt_seconds"])),expected)
            self.assertEqual(Decimal(str(entries["ONLINE01"]["srb_seconds"])),0)

    def test_reporting_partition_and_unknown_hour(self):
        import historical_caps

        mapping = {"DM02":("ALIAS","DEMOA2")}
        path = self.work/"dual-partitions.rdw"
        records = []
        # Two sections exist on CPC-A. Writer DM02 is the second, while its sibling carries a decoy cap.
        for i in range(11):
            start = START + timedelta(minutes=15*i)
            data = bytearray(rdw_record(SYSTEMS[1],start,[80,100,120,100][i%4]))
            base = struct.unpack_from(">I",data,60)[0]
            part_len = struct.unpack_from(">H",data,64)[0]
            struct.pack_into(">I",data,base+52,1)
            struct.pack_into(">I",data,base+part_len+52,65 if i<4 else 0)
            cpu = struct.unpack_from(">I",data,36)[0]
            struct.pack_into(">I",data,cpu+32,[40,60,80,60][i%4])
            records.append(data)
        path.write_bytes(b"".join(records))
        report = historical_caps.build([path],mapping=mapping,
            start=START.replace(tzinfo=timezone.utc),end=(START+timedelta(hours=3)).replace(tzinfo=timezone.utc),
            roster={("ALIAS","DEMOA2")})
        rows = sorted(report["rows"],key=lambda r:r["hour_utc"])
        self.assertEqual(len(rows),3)
        self.assertEqual(Decimal(str(rows[0]["raw_lac_mean_msu"])),100)
        self.assertEqual(Decimal(str(rows[0]["comparison_limit_msu"])),65)
        self.assertEqual(Decimal(str(rows[1]["wla_mean_msu"])),60)
        self.assertEqual(Decimal(str(rows[1]["individual_candidate_msu"])),60)
        self.assertIsNone(rows[2]["individual_candidate_msu"])

    def test_in_interval_dc_change_despite_identical_snapshots(self):
        import historical_caps

        path = self.work/"changed-cap.rdw"
        records = []
        for q in range(4):
            data=bytearray(rdw_record(SYSTEMS[0], START+timedelta(minutes=15*q), 90))
            part=struct.unpack_from(">I",data,60)[0]
            struct.pack_into(">I", data, part+52, 70)
            if q==1:
                data[part+9] |= 0x02
            records.append(data)
        path.write_bytes(b"".join(records))
        row, = historical_caps.build([path])["rows"]
        self.assertIsNone(row["individual_candidate_msu"])
        self.assertEqual(row["status"],"unresolved")

    def test_missing_timer_and_unmapped_writer_preserve_quality(self):
        import peak_jobs

        out = self.work/"report.zip"
        cost_analyzer.build([EX/"committee.rdw"],out,EX/"committee-model.json")
        with ZipFile(out) as archive:
            source = archive.extract("jobs.csv",self.work)
        with Path(source).open(newline="") as stream:
            reader=csv.DictReader(stream)
            fields=reader.fieldnames
            rows=list(reader)
        # First online interval loses its CPT validity; an unmatched SID contributes separately.
        online=next(row for row in rows if row["job"]=="ONLINE01")
        online["step_cpu_seconds"]=""
        lost=online.copy()
        lost.update(sid="ZZ99",step_cpu_seconds="7.5")
        with Path(source).open("w",newline="") as stream:
            writer=csv.DictWriter(stream,fields)
            writer.writeheader()
            writer.writerows([*rows,lost])
        report=peak_jobs.build(source,{"DM01":(REAL_ALIAS,"DEMOA1")},REAL_ALIAS,"2025-01-10T11:00:00")
        observed=next(r for r in report["jobs"] if r["job"]=="ONLINE01")
        self.assertEqual(Decimal(str(observed["cpt_seconds"])),1500)
        self.assertEqual(observed["invalid_timers"]["cpt"],1)
        self.assertEqual(Decimal(str(report["quality"]["unassigned"]["unmapped_sid"]["cpt_seconds"])),Decimal("7.5"))
        self.assertIsNone(report["quality"]["complete_job_capture"])

    def test_combined_archive_links_local_peak_to_utc_evidence(self):
        out=self.work/"round-report.zip"
        counts=cost_analyzer.build([EX/"committee.rdw"],out,EX/"committee-model.json",
                EX/"committee-job-map.csv",historical=True,job_windows=True)
        self.assertEqual(counts["records_read"],200)
        with ZipFile(out) as archive:
            self.assertIsNone(archive.testzip())
            full=json.loads(archive.read("capacity.json"))
            jobs=json.loads(archive.read("jobs-peak-1.json"))
            caps=json.loads(archive.read("historical-caps.json"))
            for name in ("jobs-peak-1.html","peak-jobs.html","historical-caps.html"):
                self.assertTrue(archive.read(name))
        peak=next(p for p in full["peaks"] if p["product"] is None)
        self.assertEqual(peak["peak_msu"],"75")
        self.assertEqual(jobs["peak_hour"],"2025-01-10T12:00:00")
        self.assertEqual(jobs["window_start"],"2025-01-10T09:00:00")
        self.assertEqual(jobs["window_end_exclusive"],"2025-01-10T13:00:00")
        utc=next(r for r in caps["rows"] if r["hour_utc"]=="2025-01-10T10:00:00+00:00")
        self.assertEqual(utc["raw_lac_mean_msu"],peak["peak_msu"])
        self.assertFalse(utc["group_rule_applied"])
