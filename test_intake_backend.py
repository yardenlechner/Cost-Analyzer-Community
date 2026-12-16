"""Authenticated intake preview, streamed imports and legacy catalog compatibility."""
from contextlib import closing
import gzip
from importlib.util import find_spec
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from zipfile import ZipFile
from test_smf72 import synthetic72

from native_server import MAX_BODY, MAX_HISTORY_BODY
import site_store
import smf_intake
import test_native_history as history

PREVIEW = history.API + "/inspect"
SMF = ("smf", gzip.compress(history.RDW))
DUCKDB = find_spec("duckdb") is not None


def request(*files, **options):
    data = json.dumps(dict(files=[dict(key=k, size=len(v)) for k, v in files], intake=options)).encode()
    return len(data).to_bytes(4, "big") + data + b"".join(v for _, v in files)


class PreviewTest(unittest.TestCase):
    setUp = history.HistoryTests.setUp
    start_server = history.HistoryTests.start_server
    stop_server = history.HistoryTests.stop_server
    call = history.HistoryTests.call
    login = history.HistoryTests.login

    def test_read_only_preview(self):
        data = request(SMF, framing="auto", encoding="auto")
        self.call(PREVIEW, data, 401)
        self.login()
        self.call(PREVIEW, data, 403, Origin="null")
        self.call(PREVIEW, data, 413, **{"Content-Length": str(MAX_HISTORY_BODY + 1)})
        self.call("/api/run", data, 413, **{"Content-Length": str(MAX_BODY + 1)})
        self.call(PREVIEW, request(SMF, encoding="utf-8"), 400)
        self.call(PREVIEW, request(SMF, framing=["auto"]), 400)
        self.call(PREVIEW, request(SMF, history.MODEL), 400)
        self.call(PREVIEW, request(("smf", SMF[1][:-1])), 422)
        with self.server.history.busy:
            self.call(PREVIEW, data, 409)
        paths = []
        inspect = site_store.inspect_inputs

        def check(inputs, **kwargs):
            paths.extend(inputs)
            return inspect(inputs, **kwargs)

        with patch.object(site_store, "inspect_inputs", check):
            preview = self.call(PREVIEW, data)
        self.assertEqual(preview["encoding"], "cp037")
        self.assertIn("CP037", preview["warning"])
        item, = preview["files"]
        self.assertEqual((item["compression"], item["format"], item["supported"]), ("gzip", "RDW", 48))
        self.assertEqual(item["types"], {"70-1": 48})
        self.assertFalse(paths[0].parent.exists())
        self.assertFalse(self.store.exists())

    def import_job(self, data):
        job = self.call(history.API, data, 202)
        until = time.monotonic() + 15
        while job["status"] == "running" and time.monotonic() < until:
            time.sleep(.02)
            job = self.call(history.API + "/" + job["id"])
        self.assertFalse((self.jobs / ".upload").exists())
        return job

    @unittest.skipUnless(DUCKDB, "requires DuckDB")
    def test_import_without_model_then_query(self):
        self.login()
        job = self.import_job(request(SMF, history.MAP, framing="auto", encoding="auto"))
        self.assertEqual((job["phase"], job["status"]), ("Imported", "complete"), job)
        self.assertEqual((job["bytes"], job["records"]), (len(SMF[1]), 48))
        self.assertIn("CP037", job["intake"]["warning"])
        self.call(history.API + "/" + job["id"] + "/capacity", expected=404)
        again = self.import_job(request(("smf", history.RDW), history.MAP, encoding="cp037"))
        self.assertEqual(again["duplicates"], 1)
        raw = b"".join(row[4:] for row in smf_intake.stream(history.EX / "synthetic70.rdw"))
        stripped = self.import_job(request(("smf", raw), history.MAP, framing="auto", encoding="auto"))
        self.assertEqual(stripped["duplicates"], 1)
        before = site_store.inventory(self.store)
        damaged = self.import_job(request(("smf", raw[:-1]), history.MAP, framing="auto"))
        self.assertEqual(damaged["status"], "failed")
        self.assertEqual(site_store.inventory(self.store), before)
        bad = self.import_job(request(SMF, history.MAP, encoding="cp500"))
        self.assertEqual(bad["status"], "failed")
        self.assertIn("encoding", bad["error"])
        report = history.HistoryTests.run_job(self, history.MODEL, query=True)
        self.assertTrue(self.call(history.API + "/" + report["id"] + "/capacity")["hours"])


@unittest.skipUnless(DUCKDB, "requires DuckDB")
class StreamStoreTest(unittest.TestCase):
    def test_unavailable_service_units_are_still_decoded(self):
        with TemporaryDirectory() as directory:
            capture = Path(directory) / "partial.rdw"
            workload = synthetic72()
            workload[196] = 0x40
            capture.write_bytes(workload)
            preview, = site_store.inspect_inputs([capture])["files"]
            self.assertEqual(preview["decoded"], {"72-3": 1})
            self.assertEqual(preview["rows"], {"72-3": 2})
            self.assertIn("service units unavailable", preview["issues"]["72-3"])

    def test_mixed_known_and_unknown_directories(self):
        source = history.EX / "committee.rdw"
        examples = {record[5]: record for record in smf_intake.stream(source)}
        with TemporaryDirectory() as directory:
            capture = Path(directory) / "mixed.rdw"
            rows = []
            for kind in (30, 70, 72, 89):
                good = examples[kind]
                future = bytearray(good)
                future[24:28] = (242).to_bytes(4, "big")
                rows.extend((future, good, future))
            capture.write_bytes(b"".join(rows))
            preview, = site_store.inspect_inputs([capture])["files"]
            labels = ("30-2", "70-1", "72-3", "89-1")
            for scope in (preview, preview["members"][0]):
                self.assertEqual(scope["supported"], 4)
                self.assertEqual(scope["unsupported"], dict.fromkeys(labels, 2))
                self.assertEqual(scope["unknown"], scope["unsupported"])
                self.assertEqual(scope["decoded"], dict.fromkeys(labels, 1))
            for framing in ("auto", None):
                root = Path(directory) / str(framing)
                info = site_store.ingest(root, [capture], framing=framing)
                self.assertEqual(info["counts"]["records_read"], 8)
                self.assertEqual(len(info["stages"]), 4)
                for stage in info["stages"]:
                    self.assertEqual((stage["observed"], stage["decoded"], stage["stored"]), (3, 1, 1))
                self.assertEqual(site_store.ingest(root, [capture], framing=framing), info)

    def test_preview_layout_failure_and_atomic_rollback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "archive"
            capture = Path(directory) / "private.zip"
            damaged = synthetic72()
            damaged[60:64] = bytes.fromhex("ffffffff")
            with ZipFile(capture, "w") as archive:
                archive.writestr("private.first", synthetic72())
                archive.writestr("private.last", damaged)
            preview, = site_store.inspect_inputs([capture])["files"]
            first, last = preview["members"]
            self.assertEqual(first["decoded"], {"72-3": 1})
            self.assertEqual(first["rows"], {"72-3": 2})
            self.assertEqual(last["decoded"], {})
            self.assertIn("record layout", last["issues"]["72-3"])
            baseline = site_store.ingest(root, [history.EX / "committee.rdw"], framing="auto")
            with self.assertRaisesRegex(smf_intake.IntakeError,
                                        "Input 1, ZIP member 2, byte offset 0, 2 verified") as error:
                site_store.ingest(root, [capture], framing="auto")
            self.assertNotIn("private", str(error.exception))
            self.assertIn("Unverified remainder", str(error.exception))
            self.assertEqual(site_store.inventory(root), baseline)

    def test_cumulative_expansion_across_inputs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "periods.gz"
            path.write_bytes(gzip.compress(synthetic72()))
            with patch.object(smf_intake, "MAX_EXPANDED", len(synthetic72()) + 10):
                for action in (lambda: site_store.inspect_inputs([path, path]),
                               lambda: site_store.ingest(directory, [path, path], framing="auto")):
                    with self.assertRaisesRegex(smf_intake.IntakeError, "Input 2, .*limit"):
                        action()
            self.assertFalse(list(Path(directory).rglob("*.parquet")))

    def test_second_input_error_omits_path(self):
        with TemporaryDirectory() as directory:
            bad = Path(directory) / "private-name.bin"
            bad.write_bytes(SMF[1][:-3])
            inputs = [history.EX / "synthetic70.rdw", bad]
            for action in (lambda: site_store.inspect_inputs(inputs),
                           lambda: site_store.ingest(directory, inputs, framing="auto")):
                with self.assertRaisesRegex(smf_intake.IntakeError, "^Input 2, byte offset") as error:
                    action()
                self.assertNotIn(bad.name, str(error.exception))
                self.assertNotIn(directory, str(error.exception))

    def test_unsubtyped_payload_is_not_a_subtype(self):
        with TemporaryDirectory() as directory:
            capture = Path(directory) / "daily.rdw"
            header = bytearray(history.RDW[:22])
            header[:2] = (24).to_bytes(2, "big")
            header[4:6] = bytes((0, 255))
            unknown = b"".join(header + n.to_bytes(2, "big") for n in (1, 2, 2, 3))
            header[4] = 0x40
            capture.write_bytes(history.RDW + unknown + header + bytes((0, 7)))
            preview, = site_store.inspect_inputs([capture])["files"]
            self.assertEqual(preview["types"], {"70-1": 48, "255": 4, "255-7": 1})
            self.assertEqual(preview["unsupported"], {"255": 4, "255-7": 1})
            info = site_store.ingest(Path(directory) / "store", [capture],
                                     history.EX / "synthetic70-map.csv", framing="auto")
            entry, = info["sources"]
            self.assertEqual(entry["physical_by_type"][-2:], [
                dict(type=255, subtype=None, records=4), dict(type=255, subtype=7, records=1)])
            self.assertEqual(info["unique_by_type"][-2:], [
                dict(type=255, subtype=None, records=3), dict(type=255, subtype=7, records=1)])

    def test_cli_blocked_gzip_and_atomic_failure(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "archive"
            capture = root.with_suffix(".bin")
            capture.write_bytes(gzip.compress((4 + len(history.RDW)).to_bytes(2, "big") + bytes(2) + history.RDW))
            result = subprocess.run([sys.executable, site_store.__file__, "ingest", root, capture,
                                     "--encoding", "cp500",
                                     "--map", history.EX / "synthetic70-map.csv"],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            info = json.loads(result.stdout)
            entry, = info["sources"]
            self.assertEqual(entry["bytes"], len(history.RDW))
            self.assertEqual(entry["intake"]["format"], "BDW")
            self.assertEqual(entry["intake"]["framing"], "auto")
            self.assertEqual(entry["intake"]["input_bytes"], capture.stat().st_size)
            self.assertEqual(info["encoding"], "cp500")
            capture.write_bytes(capture.read_bytes()[:-3])
            mapping = history.EX / "synthetic70-map.csv"
            with self.assertRaises(ValueError):
                site_store.ingest(root, [history.EX / "evidence89.rdw", capture], mapping, encoding="cp500")
            self.assertEqual(site_store.inventory(root), info)
            with self.assertRaisesRegex(ValueError, "encoding"):
                site_store.ingest(root, [history.EX / "evidence89.rdw"], mapping)

    def test_pre_intake_cp037_store_upgrade(self):
        with TemporaryDirectory() as directory:
            path = history.EX / "committee.rdw"
            info = site_store.ingest(directory, [path])
            old = dict(version=info["version"], mapping_sha256=info["mapping_sha256"], decoders={
                "smf30": "c3d49366b18c2ea6f27293395e6ecb5652c3db6d9548b49a5685f8ed656c0392",
                "smf70": "0f03bd0404fee7e2052abcfdff14ee9fb89cfc075807e2f319cfd72f82493fb5",
                "smf72": "c3c356318ffc82c06e9fa88cc167f188f98e9a64cd88329b796d6ec6d22afc57",
                "smf89": "45c9eee1343f012b0aa4f0025900684f4d2b2aef4471fd051b97eefb62581cd6",
            })
            with closing(sqlite3.connect(Path(directory) / "catalog.sqlite")) as db, db:
                db.execute("UPDATE scope SET metadata=?", (json.dumps(old),))
            with self.assertRaisesRegex(ValueError, "encoding"):
                site_store.ingest(directory, [path], encoding="cp500")
            self.assertEqual(site_store.ingest(directory, [path], encoding="auto"), info)
