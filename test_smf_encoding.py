import hashlib
import unittest
from concurrent.futures import ThreadPoolExecutor

import smf_encoding as encoding
import smf30
import smf70
import smf72
import smf89
import test_smf30
import test_smf70
import test_smf72
import test_smf89


class EncodingTests(unittest.TestCase):
    def test_ibm1047_table(self):
        # SHA-256 of bytes 0..255 converted by iconv -f IBM1047 -t UTF-8.
        with encoding.use("cp1047"):
            result = encoding.decode(bytes(range(256))).encode()
            self.assertEqual(hashlib.sha256(result).hexdigest(),
                             "2453a52a523b0c33405b6bb168448ebab47193ec8aca082fe53576ea9790a3bd")

    def test_context_isolation_and_reset(self):
        with self.assertRaises(UnicodeDecodeError), encoding.use("cp424"):
            with ThreadPoolExecutor(1) as pool:
                self.assertEqual(pool.submit(encoding.decode, b"\xad").result(), "Ý")
            with encoding.use("auto"):
                self.assertEqual(encoding.decode(b"\xad"), "Ý")
            encoding.decode(b"\xad")
        self.assertEqual(encoding.decode(b"\xad"), "Ý")
        with self.assertRaises(ValueError), encoding.use("utf-8"):
            self.fail("unknown encoding accepted")

    def test_name_fields_and_advice(self):
        job = test_smf30.fixture()
        job[240:243] = b"\xad\xc1\xbd"
        with encoding.use("cp1047"):
            self.assertEqual(smf30.parse_record(job)["job"], "[A]OJOB")
        workload = test_smf72.synthetic72()
        workload[316:324] = "\u05e9\u05dc\u05d5\u05dd    ".encode("cp424")
        with encoding.use("cp424"):
            self.assertEqual(smf72.parse_record(workload)[0]["class_name"], "\u05e9\u05dc\u05d5\u05dd")
        usage = bytearray(test_smf89.fixture())
        usage[200:203] = "[A]".encode("cp500")
        with encoding.use("cp500"):
            self.assertEqual(next(smf89.rows(usage))[8], "[A]DUCT0")
        with test_smf70.DEMO.open("rb") as stream:
            cpu = bytearray(next(smf70.iter_records(stream)))
        cpu[14:18] = "A€01".encode("cp1140")
        with encoding.use("cp1140"):
            self.assertEqual(smf70.parse_record(cpu).sid, "A€01")
        self.assertEqual(smf70.parse_record(cpu).sid, "A¤01")
        mixed = encoding.Probe()
        for record, expected in ((job, "cp1047"), (workload, "cp424"), (usage, "cp500"), (cpu, None)):
            probe = encoding.Probe()
            probe.observe(record)
            self.assertEqual(probe.result()["suggested"], expected)
            mixed.observe(record)
        self.assertIsNone(mixed.result()["suggested"])

    def test_ambiguous_unknown_and_non_text_bytes(self):
        probe = encoding.Probe()
        job = test_smf30.fixture()
        job[424:428] = "\u05e9\u05dc\u05d5\u05dd".encode("cp424")
        probe.observe(job)
        probe.observe(job[:30])
        job[5] = 99
        job[14:18] = "\u05e9\u05dc\u05d5\u05dd".encode("cp424")
        probe.observe(job)
        self.assertIsNone(probe.result()["suggested"])
        self.assertIn("CP037", probe.result()["message"])
        self.assertNotIn("\u05e9\u05dc\u05d5\u05dd", probe.result()["message"])

    def test_sample_limit_counts_only_supported_layouts(self):
        probe = encoding.Probe()
        other = test_smf30.fixture()
        other[5] = 99
        for _ in range(1000):
            probe.observe(other)
        job = test_smf30.fixture()
        for _ in range(255):
            probe.observe(job)
        job[240:243] = b"\xad\xc1\xbd"
        probe.observe(job)
        job[240:243] = "[A]".encode("cp500")
        probe.observe(job)
        self.assertEqual(probe.result()["suggested"], "cp1047")
