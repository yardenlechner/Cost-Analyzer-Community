"""Reconstruct the four public minute counts in IBM SCRT 30.1 Figure 35.

The original SMF, intervals, clock offset and LPAR names are not published.
This fixture assigns the printed system labels D0 and D2 to synthetic SIDs.
Source: https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=148
"""
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from historical_caps import build
from make_demo import SYSTEMS, ebcdic, packed, rdw_record, smf_date


def writer_interval(hour, writer, begin, end):
    local_start = hour + timedelta(minutes=begin)
    local_end = hour + timedelta(minutes=end)
    record = bytearray(rdw_record(SYSTEMS[writer], local_start, 50))
    record[14:18] = ebcdic(("D0", "D2")[writer], 4)
    struct.pack_into(">I", record, 6, 100 * (3600 * local_end.hour + 60 * local_end.minute))
    record[10:14] = smf_date(local_end)
    product = struct.unpack_from(">I", record, 28)[0]
    record[product + 18:product + 22] = packed(f"{end - begin:02d}00000")
    struct.pack_into(">I", record, product + 24, 60 * (end - begin))
    return record


class ScrtSubhourOracle(unittest.TestCase):
    def test_figure_35_minute_counts_by_reported_system_and_hour(self):
        cases = [
            (datetime(2024, 8, 21, 10, tzinfo=timezone.utc),
             [[(2, 17), (24, 43)], [(0, 10), (17, 37)]], {"D0": 26, "D2": 30}),
            (datetime(2024, 8, 27, 23, tzinfo=timezone.utc),
             [[(56, 60)], [(12, 27)]], {"D0": 56, "D2": 45}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for hour, intervals, published in cases:
                with self.subTest(hour=hour):
                    path = Path(directory) / "figure-35.rdw"
                    with path.open("wb") as records:
                        for writer, spans in enumerate(intervals):
                            for begin, end in spans:
                                records.write(writer_interval(hour, writer, begin, end))
                    # Each hour is a separate experiment. IBM's figure does
                    # not supply the capture for all hours between the two.
                    rows = build(path, start=hour, end=hour + timedelta(hours=1))["rows"]
                    actual = {}
                    for row in rows:
                        self.assertEqual(row["hour_utc"], hour.isoformat())
                        self.assertEqual(row["temporal_coverage"], "partial")
                        sid, = row["observed_sids"]
                        self.assertNotEqual(row["lpar"], sid)
                        actual[sid] = row["temporal_missing_microseconds"]
                    self.assertEqual(actual, {sid: minutes * 60_000_000 for sid, minutes in published.items()})
