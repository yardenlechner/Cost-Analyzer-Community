"""Independent PR/SM versus WLM checks from original synthetic RDW measurements."""
from decimal import Decimal
from pathlib import Path
import json
import struct
import tempfile
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_gp_control import capture
from smf70 import iter_records

EX = Path(__file__).resolve().parent / "examples"
FIXTURE = EX / "gp-control.rdw"


class ControlAcceptance(unittest.TestCase):
    def archived(self, path):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.zip"
            build([path], target, EX/"committee-model.json", derive_profiles=True,
                  mapping=EX/"committee-job-map.csv")
            with ZipFile(target) as z:
                self.assertIsNone(z.testzip())
                document = json.loads(z.read("attribution-quality.json"))["gp_control"]
                return document["hours"], z.read("gp-control.html").decode()

    def test_reproducible_fixture_and_cli_outputs(self):
        self.assertEqual(capture(), FIXTURE.read_bytes())
        hours, html = self.archived(FIXTURE)
        self.assertEqual(len(hours), 8)
        self.assertEqual([x["lpar"] for x in hours], ["DEMOA1"]*8)
        # WLM service classes give 100,100,300,300,25,25,25,25 seconds
        # per quarter. Foreign CP=700 and local zIIP=600 must both be excluded.
        expected = [(400,500,100,80), (400,500,100,80), (1200,1000,-200,120),
                    (1200,1200,0,100), (100,100,0,100), (100,200,100,50),
                    (100,400,300,25)]
        for row, oracle in zip(hours, expected):
            with self.subTest(hour=row["hour_utc"]):
                keys = ("captured_gp_seconds","dispatch_gp_seconds","difference_seconds","capture_percent")
                self.assertEqual(tuple(Decimal(row[k]) for k in keys), oracle)
                self.assertEqual(Decimal(row["difference_million_su"]), Decimal(oracle[2])/10)
                total = oracle[1] + 4*2  # two seconds PR/SM management per quarter
                self.assertEqual(Decimal(row["total_dispatch_gp_seconds"]), total)
                self.assertEqual(Decimal(row["ibm_capture_percent"]),
                                 (Decimal(oracle[0])*100/total).quantize(Decimal("0.000000001")))
        self.assertEqual(hours[2]["status"], "captured_exceeds_dispatch")
        self.assertEqual(hours[7]["status"], "unresolved")
        self.assertIsNone(hours[7]["dispatch_gp_seconds"])
        self.assertEqual(Decimal(hours[7]["captured_gp_seconds"]),100)
        self.assertIn("DEMOA1", html)
        self.assertIn("120", html)

    def mutate_interval(self, change):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"case.rdw"
            modified = False
            with FIXTURE.open("rb") as source, path.open("wb") as out:
                for record in iter_records(source):
                    if record[5]==70 and not modified:
                        data = bytearray(record)
                        pos, width, _ = struct.unpack_from(">IHH",data,68)
                        change(data,pos+2*width)
                        record = bytes(data)
                        modified = True
                    out.write(record)
            return self.archived(path)[0]

    def test_unknown_engine_type_only_blocks_one_hour(self):
        hours = self.mutate_interval(lambda data,at:struct.pack_into(">H",data,at+14,0))
        self.assertEqual(hours[0]["status"],"unresolved")
        self.assertIsNone(hours[0]["capture_percent"])
        self.assertTrue(hours[0]["issues"])
        self.assertEqual(Decimal(hours[1]["dispatch_gp_seconds"]),500)

    def test_ambiguous_type_directory_and_nonprsm_are_withheld(self):
        def mismatched_type(data, _):
            names=struct.unpack_from(">I",data,76)[0]
            data[names:names+16]="IIP".ljust(16).encode("cp037")
        def not_prsm(data, _):
            data[4] &= 0xfe
        for mutation in (mismatched_type, not_prsm):
            with self.subTest(case=mutation.__name__):
                hours=self.mutate_interval(mutation)
                self.assertEqual(hours[0]["status"],"unresolved")
                self.assertEqual(hours[1]["status"],"compared")

    def test_impossible_effective_dispatch_is_withheld(self):
        hours = self.mutate_interval(lambda data,at:struct.pack_into(">Q",data,at+16,200000000))
        self.assertEqual(hours[0]["status"],"unresolved")
        self.assertIsNone(hours[0]["difference_seconds"])

    def test_published_dispatch_timers_in_synthetic_cp_directory(self):
        # Pacific Systems Group SMF70 example, final LPAR, four logical CPUs.
        # Its report leaves CPU type blank; only these eight timer values are
        # sourced. The writer identity, CP types, framing and associations here
        # are synthetic. No original binary capture or WLM result is published.
        # https://www.pacsys.com/smf/smf70_v2r4.htm
        from gp_control import dispatch_seconds
        with FIXTURE.open("rb") as source:
            data = bytearray(next(iter_records(source)))
        observed = [(13202,12841),(11992,11682),(10347,10057),(10483,10186)]
        part,width,_ = struct.unpack_from(">IHH",data,60)
        struct.pack_into(">HI",data,part+10,4,0)
        struct.pack_into(">HI",data,part+width+10,0,0)
        pos = len(data)
        struct.pack_into(">IHH",data,68,pos,96,4)
        for cpu,(total_ms,effective_ms) in enumerate(observed):
            engine=bytearray(96)
            struct.pack_into(">QHH",engine,0,total_ms*1000,cpu,100)
            struct.pack_into(">HQ",engine,14,1,effective_ms*1000)
            struct.pack_into(">Q",engine,40,900000000)
            data.extend(engine)
        struct.pack_into(">H",data,0,len(data))
        seconds,issues = dispatch_seconds(bytes(data))
        self.assertFalse(issues)
        self.assertEqual(tuple(value*1000 for value in seconds),(44766,46024))

    def test_ibm_wsc_policy_and_dispatch_report_fields(self):
        # z/OS: Calculating the Capture Ratio (IBM, 2017), printed pp. 4–5.
        # Reconstruct published totals using synthetic per-CPU splits and a
        # normalized service-unit mapping. No original binary image supplied.
        from fractions import Fraction
        from gp_control import dispatch_seconds
        from attribution import period_seconds
        from test_attribution import encoded_integer
        with FIXTURE.open("rb") as source:
            records = iter_records(source)
            data = bytearray(next(records))
            class_record = next(records)
        part,width,_ = struct.unpack_from(">IHH",data,60)
        struct.pack_into(">HI",data,part+10,11,0)
        struct.pack_into(">HI",data,part+width+10,0,0)
        struct.pack_into(">IHH",data,68,len(data),96,11)
        for cix,n,eff_us,tot_us in ((1,6,33360000,37084000),(6,5,789585000,793009000)):
            for i in range(n):
                engine=bytearray(96)
                struct.pack_into(">QHH",engine,0,tot_us//n+int(i<tot_us%n),i,100)
                struct.pack_into(">HQ",engine,14,cix,eff_us//n+int(i<eff_us%n))
                struct.pack_into(">Q",engine,40,900000000)
                data.extend(engine)
        struct.pack_into(">H",data,0,len(data))
        dispatch,issues = dispatch_seconds(bytes(data))
        self.assertFalse(issues)
        edt,pdt = dispatch
        self.assertEqual((edt*1000,pdt*1000),(33360,37084))
        control = bytearray(class_record[196:444])
        period = bytearray(568)
        struct.pack_into(">II",control,240,256,256)
        for at,quantity in ((32,10274740),(56,39650),(152,2000),(160,406000),(544,10097300)):
            period[at:at+8] = encoded_integer(quantity)
        captured=period_seconds(control,period)
        # Published row sum is 1031.847 seconds; prose totals 1031.837.
        self.assertEqual(captured,Fraction(22117,1000))
        self.assertEqual(round(100*captured/pdt,2),Fraction(5964,100))
        self.assertEqual(round(100*captured/edt,2),Fraction(6630,100))

    def test_older_capture_keeps_wlm_evidence(self):
        hours, _ = self.archived(EX/"committee.rdw")
        self.assertTrue(all(h["status"]=="unresolved" for h in hours))
        self.assertTrue(all(h["dispatch_gp_seconds"] is None for h in hours))
        self.assertEqual(Decimal(hours[0]["captured_gp_seconds"]),400)
