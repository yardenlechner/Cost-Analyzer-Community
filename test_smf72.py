import struct
import unittest
from smf72 import parse_record


def synthetic72():
    info, ctl, base, period_len = 92, 196, 324, 568
    buf = bytearray(base + 2 * period_len)
    struct.pack_into(">H", buf, 0, len(buf))
    buf[4:6] = bytes([0xC0, 72])
    buf[14:18] = "T001".encode("cp037")
    struct.pack_into(">HH", buf, 22, 3, 8)
    for i, (pos, size, number) in enumerate([(info, 104, 1), (ctl, 128, 1),
                                              (0, 0, 0), (0, 0, 0), (base, period_len, 2)]):
        struct.pack_into(">IHH", buf, 28 + 8 * i, pos, size, number)
    buf[info + 10:info + 22] = bytes.fromhex("0235959f0124060f1500000f")
    for index, text in [(info + 88, "PLEX"), (info + 96, "SYSTEM"), (ctl + 4, "POLICY"),
                         (ctl + 80, "BATCH"), (ctl + 120, "BATHIGH")]:
        buf[index:index + 8] = text.ljust(8).encode("cp037")
    for i in range(2):
        p = base + i * period_len
        buf[p + 8] = i + 1
        struct.pack_into(">H", buf, p + 18, 2)
        for n, raw in [(32, "4210000000000000"), (56, "4118000000000000"),
                       (544, "4080000000000000")]:
            buf[p + n:p + n + 8] = bytes.fromhex(raw)
    return buf


class Smf72Tests(unittest.TestCase):
    def test_multi_period_counters_and_local_dates(self):
        rows = parse_record(synthetic72())
        self.assertEqual([r["period"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["workload"], "BATCH")
        self.assertEqual(rows[0]["class_type"], "service")
        self.assertEqual(rows[0]["interval_start_local"], "2024-02-29T23:59:59")
        self.assertEqual(rows[0]["duration_ms"], 900000)
        self.assertEqual([rows[0][key] for key in ("tcb_su", "srb_su", "ziip_su")], [16, 1.5, .5])

    def test_missing_activity_and_policy_not_counted_as_zero(self):
        rec = synthetic72()
        rec[196:198] = bytes([0xe0, 4])
        row = parse_record(rec)[0]
        self.assertEqual(row["class_type"], "tenant_report")
        self.assertIsNone(row["tcb_su"])
        self.assertIsNone(row["importance"])

    def test_tenant_optional_actuals_withhold_unavailable_or_invalid_counters(self):
        for actuals in (0,0x80):
            with self.subTest(actuals=actuals):
                rec = synthetic72()
                rec[197] = 4  # R723MFLG tenant report class.
                rec[324+7] = actuals
                rec[324+32] |= 0x80  # Negative HFP64 raw TCB; not a usable actual.
                row = parse_record(rec)[0]
                self.assertEqual(row["class_type"],"tenant_report")
                self.assertIsNone(row["tcb_su"])
                self.assertEqual(row["srb_su"],1.5 if actuals else None)

    def test_bad_time_bounds_split_and_negative_counters(self):
        for offset, data in [(92 + 10, "0290000f"), (92 + 74, "0001"), (60, "ffffffff"),
                             (324 + 32, "c210000000000000"), (92 + 14, "0124000f")]:
            with self.subTest(offset=offset):
                rec = synthetic72()
                raw = bytes.fromhex(data)
                rec[offset:offset + len(raw)] = raw
                with self.assertRaises(ValueError):
                    parse_record(rec)


if __name__ == "__main__":
    unittest.main()
