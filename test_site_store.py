"""End-to-end checks for the optional DuckDB archive."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import cost_analyzer
from examples.make_late_input_demo import write
import site_store
import smf70

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
MAP = EX / "synthetic70-map.csv"
MODEL = EX / "mvm-model.json"


class StoreSyncTest(unittest.TestCase):
    def test_windows_sync_opens_files_for_writing_and_skips_directories(self):
        with patch("site_store.os", wraps=os) as windows:
            windows.name = "nt"
            windows.O_RDWR = os.O_RDWR
            windows.O_RDONLY = os.O_RDONLY
            windows.open.return_value = 42
            windows.fsync.return_value = None
            windows.close.return_value = None
            site_store._sync(EX)
            windows.open.assert_not_called()
            site_store._sync(MODEL)
            windows.open.assert_called_once_with(MODEL, os.O_RDWR)
            windows.fsync.assert_called_once_with(42)
            windows.close.assert_called_once_with(42)


@unittest.skipUnless(find_spec("duckdb"), "optional DuckDB dependency")
class SiteStoreTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.root = self.base / "store's data"

    def cli(self, command, *options):
        done = subprocess.run([sys.executable, str(ROOT / "site_store.py"), command,
                               str(self.root), *map(str, options)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_cli_incremental_replay_without_sources(self):
        first = self.base / "70.rdw"
        second = self.base / "89.rdw"
        shutil.copy(EX / "synthetic70.rdw", first)
        shutil.copy(EX / "evidence89.rdw", second)
        baseline = self.base / "report.zip"
        cost_analyzer.build([first, second], baseline, MODEL, MAP)
        initial = self.cli("ingest", first, "--map", MAP)
        self.assertEqual(initial["counts"]["records_read"], 48)
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*.parquet")}
        self.assertTrue(before)
        first.unlink()
        events = []
        info = site_store.ingest(self.root, [second], MAP, events.append)
        self.assertEqual(events[-1]["records"], 12)
        self.assertEqual(events[-1]["bytes"], second.stat().st_size)
        self.assertEqual(info["counts"]["records_read"], 60)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in before})
        second.rename(first)
        with patch("site_store._decode", side_effect=AssertionError("duplicate decoded")):
            self.assertEqual(site_store.ingest(self.root, [first], MAP), info)
        first.unlink()
        self.assertEqual(self.cli("inventory"), info)
        out = self.base / "snapshot"
        counts = self.cli("query", "--model", MODEL, "--out", out)
        self.assertEqual((counts["intervals"], counts["registrations"]), (48, 12))
        result = json.loads((out / "capacity.json").read_text())
        with ZipFile(baseline) as archive:
            self.assertEqual(result, json.loads(archive.read("capacity.json")))
        self.assertEqual(json.loads((out / "model.json").read_text()), json.loads(MODEL.read_text()))
        self.assertEqual(result["hours"][0]["lpar_means"], {"DEMOA1": "70", "DEMOA2": "65"})
        for product, expected in ((None, ["155", "107"]), ("DEMO-REGISTERED", ["155", "85"])):
            self.assertEqual([p["peak_msu"] for p in result["peaks"] if p["product"] == product], expected)
        with self.assertRaisesRegex(ValueError, "new report"):
            site_store.query(self.root, MODEL, out)

    def test_directory_names_cannot_override_decoded_fields(self):
        inputs = [EX / "synthetic70.rdw", EX / "evidence89.rdw"]
        nested = self.base / "r4ha=999" / "product_id=FAKE" / "month=2020-02" / "store"
        site_store.ingest(self.root, inputs, MAP)
        info = site_store.ingest(nested, inputs, MAP)
        self.assertEqual(info["counts"]["records_read"], 60)
        report = site_store.query(nested, MODEL)
        counts = report["counts"]
        self.assertEqual((counts["intervals"], counts["registrations"]), (48, 12))
        for product, expected in ((None, ["155", "107"]), ("DEMO-REGISTERED", ["155", "85"])):
            peaks = report["capacity"]["peaks"]
            self.assertEqual([p["peak_msu"] for p in peaks if p["product"] == product], expected)
        self.assertEqual(report, site_store.query(self.root, MODEL))

    def test_glob_paths_rejected_before_writing(self):
        for name in ("store*", "store?", "store[12]"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "glob"):
                site_store.ingest(self.base / name, [EX / "synthetic70.rdw"], MAP)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_four_families_and_half_open_range(self):
        for fixture in ("committee", "gp-control"):
            root = self.base / fixture
            info = site_store.ingest(root, [EX / (fixture + ".rdw")])
            self.assertEqual(info["counts"]["records_read"], 200)
            model = json.loads((EX / "committee-model.json").read_text())
            for width in (8, 1):
                model["end"] = f"2025-01-10T{8 + width:02d}:00:00"
                report = site_store.query(root, model)
                self.assertEqual(len(report["capacity"]["hours"]), width)
                counts = report["counts"]
                self.assertEqual([counts[k] for k in ("intervals", "workloads", "registrations", "jobs")],
                                 [4 * width, 12 * width, width, 8 * width])

    def test_bad_capture_map_and_publication_failure_rollback(self):
        baseline = site_store.ingest(self.root, [EX / "synthetic70.rdw"], MAP)
        extra = EX / "evidence89.rdw"
        invalid = self.base / "bad.rdw"
        invalid.write_bytes(b"\0\x10\0\0")
        with self.assertRaisesRegex(ValueError, "truncated"):
            site_store.ingest(self.root, [extra, invalid], MAP)
        with self.assertRaisesRegex(ValueError, "mapping"):
            site_store.ingest(self.root, [extra])
        with patch("site_store._sync", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                site_store.ingest(self.root, [extra], MAP)
        self.assertEqual(site_store.inventory(self.root), baseline)
        self.assertEqual(site_store.ingest(self.root, [extra], MAP)["counts"]["records_read"], 60)

    def test_partition_scan_failure_or_incomplete_listing_rolls_back(self):
        baseline = site_store.ingest(self.root, [EX / "synthetic70.rdw"], MAP)
        extra = EX / "evidence89.rdw"
        original = Path.iterdir

        def scan(path):
            if path.name == "month=2025-01":
                if fail:
                    raise OSError("partition unreadable")
                return iter(())
            return original(path)

        for fail, error, message in ((True, OSError, "partition unreadable"),
                                     (False, ValueError, "incomplete Parquet")):
            with patch.object(Path, "iterdir", scan), self.assertRaisesRegex(error, message):
                site_store.ingest(self.root, [extra], MAP)
            self.assertEqual(site_store.inventory(self.root), baseline)
            self.assertEqual(site_store.query(self.root, MODEL)["counts"]["registrations"], 0)
        site_store.ingest(self.root, [extra], MAP)
        self.assertEqual(site_store.query(self.root, MODEL)["counts"]["registrations"], 12)

    def test_late_day_across_usage_months_manual_activity(self):
        _, partial, late, model, mapping, activity = write(self.base)
        site_store.ingest(self.root, [partial], mapping)
        partial.unlink()
        first = site_store.query(self.root, model, activity=activity)
        self.assertEqual(len(first["capacity"]["missing"]), 96)
        site_store.ingest(self.root, [late], mapping)
        late.unlink()
        report = site_store.query(self.root, model, activity=activity)
        self.assertEqual(report["capacity"]["missing"], [])
        self.assertEqual(report["counts"]["intervals"], 11520)
        self.assertEqual(len(report["monthly"]), 2)
        self.assertEqual({p.name for p in self.root.rglob("month=*")},
                         {"month=2024-01", "month=2024-02", "month=2024-03"})
        self.assertTrue(report["provenance"]["manual_activity_sha256"])


if __name__ == "__main__":
    unittest.main()
