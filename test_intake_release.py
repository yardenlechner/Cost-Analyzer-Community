"""Release checks using only the generated eight-hour committee example."""
import gzip
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import history_activity
import site_store
import smf_intake
from test_smf_intake import archive, frame
from test_terse_smf import _file as terse_file


SOURCE = Path(__file__).parent / "examples/committee.rdw"
# Per examples/make_committee.py, eight hours of four quarters, three WLM
# periods and two jobs per quarter, and one registration per hour.
TYPES = {"70-1": 32, "72-3": 96, "30-2": 64, "89-1": 8}
TABLES = {"intervals": 32, "workloads": 96, "jobs": 64, "registrations": 8}


def records(data):
    """Independent RDW walk for the known-good generator output."""
    pos = 0
    while pos < len(data):
        size = int.from_bytes(data[pos:pos + 2], "big")
        if not 4 <= size <= len(data) - pos:
            raise ValueError("Damaged synthetic example")
        yield data[pos:pos + size]
        pos += size


def packed(rows, version):
    # Literal 12-bit codes with record marks. These exercise the actual
    # readers and end markers, without claiming host compressor equivalence.
    def symbols():
        for row in rows:
            yield from (byte + 1 for byte in row[4:])
            yield 257
    return terse_file(version, symbols())


def partition_hashes(root):
    return {p: sha256(p.read_bytes()).digest() for p in root.rglob("*.parquet")}


def persisted(root):
    tables = {}
    with site_store._engine() as engine:
        for family in TABLES:
            parts = [str(p) for p in root.glob(f"*/{family}/*/*.parquet")]
            tables[family] = engine.execute(
                "SELECT * FROM read_parquet(?, hive_partitioning=false) ORDER BY ALL", [parts]
            ).fetchall()
    return tables


@unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
class IntakeReleaseTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.path = self.base / "delivery.bin"
        self.data = SOURCE.read_bytes()
        self.rows = list(records(self.data))

    def test_equivalent_deliveries(self):
        blocked = b"".join(frame(b"".join(self.rows[i:i+16])) for i in range(0, len(self.rows), 16))
        stripped = b"".join(row[4:] for row in self.rows)
        mixed = archive(b"".join(self.rows[:64]), b"".join(r[4:] for r in self.rows[64:]))
        expected = [sha256(row).digest() for row in self.rows]
        baseline = None
        for name, method, layout, data in (
            ("raw", "none", "RDW", self.data),
            ("stripped", "none", "Stripped RDW (inferred)", stripped),
            ("blocked", "none", "BDW", blocked),
            ("mixed", "zip", "Mixed", mixed),
            ("gzip", "gzip", "BDW", gzip.compress(blocked)),
            ("pack", "PACK", "RDW", packed(self.rows, 2)),
            ("spack", "SPACK", "RDW", packed(self.rows, 5)),
        ):
            with self.subTest(name=name):
                root = self.base / name
                self.path.write_bytes(data)
                self.assertEqual([sha256(r).digest() for r in smf_intake.stream(self.path)], expected)
                preview, = site_store.inspect_inputs([self.path])["files"]
                self.assertEqual((preview["compression"], preview["format"]), (method, layout))
                self.assertTrue(preview["complete"])
                self.assertEqual(preview["records"], 200)
                for key in ("types", "decoded", "rows"):
                    self.assertEqual(preview[key], TYPES, key)
                self.assertEqual((preview["start"], preview["end"]),
                                 ("2025-01-10T08:15:00.00", "2025-01-10T16:00:00.00"))
                result = subprocess.run(
                    [sys.executable, site_store.__file__, "ingest", root, self.path, "--framing", "auto"],
                    text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                info = json.loads(result.stdout)
                source, = info["sources"]
                self.assertEqual(source["sha256"], sha256(self.data).hexdigest())
                for key in ("types", "records", "complete", "members", "start", "end", "bytes"):
                    self.assertEqual(source["intake"][key], preview[key], key)
                tables = persisted(root)
                self.assertEqual({k: len(v) for k, v in tables.items()}, TABLES)
                report = site_store.query_auto(root, summarize=history_activity.build)
                self.assertEqual(len(report["capacity"]["hours"]), 8)
                activity = report["historyActivity"]
                self.assertEqual(len(activity["workloads"]), 24)
                self.assertFalse(activity["workloadReason"])
                for stage in ("observed", "decoded", "stored", "selected"):
                    counts = {f"{row['type']}-{row['subtype']}": row[stage] for row in activity["stages"]}
                    self.assertEqual(counts, TYPES, stage)
                snapshot = (tables, info["counts"], report["capacity"], report["historyActivity"])
                if name == "raw":
                    baseline = snapshot
                self.assertEqual(snapshot, baseline)
                self.assertEqual(site_store.ingest(root, [SOURCE], framing="auto"), info)

    def test_failed_batch_preserves_snapshot_and_allows_retry(self):
        root = self.base / "history"
        first = self.base / "first.bin"
        first.write_bytes(self.rows[0])
        before = site_store.ingest(root, [first], framing="auto")
        first.write_bytes(b"".join(self.rows[1:64]))
        tail = b"".join(self.rows[64:])
        ambiguous = frame(frame(bytes(6) + self.rows[0][10:14] + bytes(16)))
        damaged = bytearray(gzip.compress(tail))
        damaged[-8] ^= 1
        bad_zip = bytearray(archive(tail[:-len(self.rows[-1])], self.rows[-1]))
        # Corrupt only the CRC in the last central-directory entry.
        bad_zip[bad_zip.rindex(b"PK\x01\x02") + 16] ^= 1
        inputs = [first, self.path]
        limit = first.stat().st_size + len(tail)
        original = partition_hashes(root)
        for reason, data, budget in (
            ("prepended", archive(self.rows[0]) + archive(self.rows[1]), smf_intake.MAX_EXPANDED),
            ("ZIP member 2", bad_zip, smf_intake.MAX_EXPANDED),
            ("CRC", damaged, smf_intake.MAX_EXPANDED),
            ("Ambiguous", ambiguous, smf_intake.MAX_EXPANDED),
            ("descriptor", b"ASCII transfer\r\n" + tail, smf_intake.MAX_EXPANDED),
            ("segment|span", tail + frame(self.rows[0][4:32], 1), smf_intake.MAX_EXPANDED),
            ("AMATERSE PACK", packed(self.rows[64:], 2)[:-1], smf_intake.MAX_EXPANDED),
            ("AMATERSE SPACK", packed(self.rows[64:], 5)[:-1], smf_intake.MAX_EXPANDED),
            ("Cumulative", gzip.compress(tail), limit - 1),
        ):
            with self.subTest(reason=reason), patch.object(smf_intake, "MAX_EXPANDED", budget):
                self.path.write_bytes(data)
                for action in (lambda: site_store.inspect_inputs(inputs),
                               lambda: site_store.ingest(root, inputs, framing="auto")):
                    with self.assertRaisesRegex(smf_intake.IntakeError, f"^Input 2, .*({reason})"):
                        action()
                self.assertEqual(site_store.inventory(root), before)
                self.assertEqual(partition_hashes(root), original)
                self.assertFalse(list(root.glob(".import-*")))
        self.path.write_bytes(gzip.compress(tail))
        with patch.object(smf_intake, "MAX_EXPANDED", limit):
            preview = site_store.inspect_inputs(inputs)
            self.assertEqual(sum(item["expanded"] for item in preview["files"]), limit)
            after = site_store.ingest(root, inputs, framing="auto")
        self.assertEqual(after["counts"]["records_read"], 200)
        self.assertEqual({k: len(v) for k, v in persisted(root).items()}, TABLES)
        self.assertEqual(site_store.ingest(root, inputs, framing="auto"), after)


if __name__ == "__main__":
    unittest.main()
