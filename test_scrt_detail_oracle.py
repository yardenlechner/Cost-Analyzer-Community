"""Compare six aggregate fields with IBM SCRT 30.1.0, Figure 31, LPAR2.

Source: https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=142
The published N5 row specifies two values, two counts and two first local
clock labels. The interval sequence, offsets and defined capacity below are
synthetic. The test represents IBM's clock labels using UTC for the fixture.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import struct
import tempfile
import unittest

from historical_caps import build
from make_demo import QUARTER_HOUR, SYSTEMS, ebcdic, rdw_record


class ScrtDetailOracle(unittest.TestCase):
    def test_reconstructed_hourly_inputs_match_figure_31_lpar2(self):
        first = datetime(2024, 10, 4, 9, tzinfo=timezone.utc)
        # Four distinct observations exceed the invented DC of 41. Seven
        # observations reach 40. Other hours establish a third and fourth level.
        raw_levels = [38, 40, 44, 40, 42, 39, 40, 40, 46, 40, 40, 43, 40]
        with tempfile.TemporaryDirectory() as directory:
            capture = Path(directory) / "synthetic-n5.rdw"
            with capture.open("wb") as stream:
                for offset, raw in enumerate(raw_levels):
                    hour = first + timedelta(hours=offset)
                    for quarter in range(4):
                        start = hour + quarter * QUARTER_HOUR
                        record = bytearray(rdw_record(SYSTEMS[0], start, raw))
                        writer = struct.unpack_from(">I", record, 60)[0]
                        record[writer:writer + 8] = ebcdic("LPAR2", 8)
                        struct.pack_into(">I", record, writer + 52, 41)
                        stream.write(record)
            report = build(capture, start=first, end=first + timedelta(hours=len(raw_levels)))

        summary, = report["period_peaks"]
        self.assertEqual(summary["lpar"], "LPAR2")
        self.assertEqual(summary["raw"]["peak_msu"], "46")
        candidate = summary["individual_candidate"]
        self.assertTrue(candidate["coverage_complete"])
        self.assertEqual(
            (candidate["peak_msu"], candidate["peak_hour_count"], candidate["first_peak_hour_utc"],
             candidate["second_distinct_peak_msu"], candidate["second_distinct_hour_count"],
             candidate["first_second_distinct_hour_utc"]),
            ("41", 4, "2024-10-04T11:00:00+00:00", "40", 7, "2024-10-04T10:00:00+00:00"),
        )
