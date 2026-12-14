from datetime import timedelta, timezone
from fractions import Fraction
from pathlib import Path
import struct
import tempfile
import unittest

import attribution
from make_demo import ebcdic, rdw_record, START, SYSTEMS
import scenario

CPC = "3931-02-0000000000000001"
LPAR = "DEMOA1"
FIXTURE = Path(__file__).parent / "examples" / "attribution.rdw"


def encoded_integer(value):
    if not value:
        return bytes(8)
    exponent = (value.bit_length() + 3) // 4
    return (((64 + exponent) << 56) + (value << (56 - 4 * exponent))).to_bytes(8, "big")


def write_name(data, at, value):
    data[at:at + 8] = ebcdic(value, 8)


def demo_records():
    """Eight consecutive hours. Same writer, two service classes, one overlapping report."""
    recent = [0] * 16  # zero GP activity before this synthetic capture
    for hour in range(8):
        for quarter in range(4):
            stamp = START + timedelta(hours=hour, minutes=quarter * 15)
            batch_seconds = 200 if hour in (2, 3) else 0
            online_seconds = 100 if hour < 4 else 25
            recent = recent[1:] + [batch_seconds + online_seconds]
            # MSUs per quarter = GP seconds * 0.1; rolling four-hour mean divides by four.
            lac = round(Fraction(sum(recent), 40))
            base = bytearray(rdw_record(SYSTEMS[0], stamp, lac))
            product, cpu, part = (struct.unpack_from(">I", base, n)[0] for n in (28, 36, 60))
            write_name(base, product + 88, "PLEX")
            write_name(base, product + 96, "SYS1")
            # Midnight-independent +02:00 local-to-UTC conversion is exercised.
            struct.pack_into(">q", base, product + 60, 2 * 3600 * 4096000000)
            base[part:part] = bytes(104)
            struct.pack_into(">H", base, 0, len(base))
            struct.pack_into(">H", base, 40, 232)
            struct.pack_into(">I", base, 60, part + 104)
            struct.pack_into(">II", base, cpu + 224, 160, 1)  # 0.1 million SU per GP second
            yield bytes(base)
            product_section = base[product:product + 104]
            for workload, gp, report in (("BATCH", batch_seconds, False),
                                         ("ONLINE", online_seconds, False),
                                         ("OVERLAP", 200, True)):
                pos, control, period = 92, 196, 444
                rec = bytearray(period + 568)
                struct.pack_into(">H", rec, 0, len(rec))
                rec[4:6] = bytes([0xC0, 72])
                rec[14:22] = base[14:22]
                struct.pack_into(">HH", rec, 22, 3, 8)
                for idx, (at, size) in enumerate(((pos, 104), (control, 248), (0, 0), (0, 0), (period, 568))):
                    struct.pack_into(">IHH", rec, 28 + idx * 8, at, size, int(bool(size)))
                rec[pos:pos + 104] = product_section
                rec[control] = 0x80 if report else 0
                write_name(rec, control + 4, "POLICY")
                write_name(rec, control + 80, workload)
                write_name(rec, control + 120, workload)
                struct.pack_into(">I", rec, control + 52, 10000)
                struct.pack_into(">I", rec, control + 64, 10000)
                struct.pack_into(">I", rec, control + 172, 1600)  # 10,000 SU per second
                struct.pack_into(">II", rec, control + 240, 256, 512)
                struct.pack_into(">H", rec, control + 160, 1)
                rec[period + 7] = 0x80  # Measured resource consumption is present.
                rec[period + 8] = 1
                # 1,000 unnormalized zIIP SU with factor 2 already included in TCB.
                rec[period + 32:period + 40] = encoded_integer(gp * 10000 + 2000)
                rec[period + 544:period + 552] = encoded_integer(1000)
                yield bytes(rec)


class AttributionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name) / "data.rdw"
        self.out = Path(self.root.name) / "profile.csv"
        self.records = list(demo_records())

    def calculate(self, records, **kwargs):
        self.path.write_bytes(b"".join(records))
        return attribution.build_profiles(self.path, self.out, **kwargs)

    def test_reference_fixture_and_shift(self):
        self.assertEqual(FIXTURE.read_bytes(), b"".join(self.records))
        status = self.calculate(reversed(self.records))
        self.assertEqual(status["matched_writer_intervals"], 32)
        self.assertIsNone(status["unattributed_msu"])
        report = scenario.calculate(self.out, CPC, LPAR, "BATCH", 3)
        self.assertEqual(report["coverage_start"], "2025-01-10T06:00:00+00:00")
        self.assertEqual(report["before_peak"]["msu"], "80")
        self.assertEqual(report["after_peak"]["msu"], "57.5")
        self.assertEqual(report["peak_reduction_msu"], "22.5")

    def test_real_zero_missing_and_overlaps(self):
        for records in (self.records + [self.records[1]], self.records[1:],
                        self.records[:2] + self.records[3:], self.records[:-4]):
            self.out.write_text("prior")
            with self.assertRaises(ValueError):
                self.calculate(records)
            self.assertEqual(self.out.read_text(), "prior")

    def test_normalization_and_raw_microseconds(self):
        rec = bytearray(self.records[1])
        control, period = rec[196:444], rec[444:]
        struct.pack_into(">I", control, 64, 20000)
        period[56:64] = encoded_integer(20000)
        period[152:160] = encoded_integer(100000)
        period[160:168] = encoded_integer(200000)
        period[168:176] = encoded_integer(300000)
        self.assertEqual(attribution.period_seconds(control, period), Fraction(8, 5))
        struct.pack_into(">I", control, 244, 0)
        with self.assertRaisesRegex(ValueError, "normalization"):
            attribution.period_seconds(control, period)

    def test_skipped_samples_are_not_silently_used(self):
        for original in self.records[:2]:
            rec = bytearray(original)
            product = struct.unpack_from(">I", rec, 28)[0]
            rec[product + 30] |= 0x40
            with self.assertRaisesRegex(ValueError, "skipped measurement"):
                self.calculate([rec])

    def test_window_and_sources(self):
        start = (START - timedelta(hours=2)).replace(tzinfo=timezone.utc) + timedelta(hours=2)
        status = self.calculate(self.records, start=start, end=start + timedelta(hours=4), roster={(CPC, LPAR)})
        self.assertEqual(status["matched_writer_intervals"], 16)
        with self.assertRaisesRegex(ValueError, "missing expected"):
            self.calculate(self.records, roster={(CPC, "MISSING")})
        separate = self.path.with_suffix(".second")
        separate.write_bytes(b"".join(self.records[1::4] + self.records[2::4]))
        self.path.write_bytes(b"".join(self.records[::4]))
        self.assertEqual(attribution.build_profiles([separate, self.path], self.out)["rows"], 16)

    def test_missing_class_metadata_and_physical_rate(self):
        rec = bytearray(self.records[1])
        rec[196] = 0x40
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.calculate([rec])
        rec = bytearray(self.records[0])
        cpu = struct.unpack_from(">I", rec, 36)[0]
        struct.pack_into(">I", rec, cpu + 224, 0)
        with self.assertRaisesRegex(ValueError, "adjustment"):
            self.calculate([rec])


if __name__ == "__main__":
    unittest.main()
