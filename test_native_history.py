"""Studio history acceptance over the authenticated loopback server."""
from http.client import HTTPConnection
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from native_server import NativeServer, BINARY
import site_store


EX = Path(__file__).parent / "examples"
RDW = (EX / "synthetic70.rdw").read_bytes()
MODEL = ("model", (EX / "raw-model.json").read_bytes())
MAP = ("mapping", (EX / "synthetic70-map.csv").read_bytes())
API = "/api/history"


def frame(*files, auto=False):
    descriptor = dict(files=[dict(key=k, size=len(data), name="../ignored") for k, data in files])
    if auto:
        descriptor["autoAnalyze"] = True
    data = json.dumps(descriptor).encode()
    return len(data).to_bytes(4, "big") + data + b"".join(data for _, data in files)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name) / "site"
        self.site.mkdir()
        (self.site / "index.html").write_text("Studio")
        self.store = Path(temp.name) / "store"
        self.jobs = self.store / "studio-history"
        self.start_server()
        self.addCleanup(self.stop_server)

    def start_server(self):
        self.server = NativeServer(0, self.site, "secret", None, self.store)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,))
        self.thread.start()
        self.headers = {"Origin": self.server.origin, "Content-Type": BINARY}

    def stop_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def call(self, path=API, body=None, expected=200, **headers):
        conn = HTTPConnection(*self.server.server_address, timeout=10)
        try:
            conn.request("GET" if body is None else "POST", path, body, self.headers | headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, expected, data)
            if expected == 303:
                self.headers["Cookie"] = response.getheader("Set-Cookie").split(";")[0]
            elif expected in (200, 202):
                return json.loads(data)
        finally:
            conn.close()

    def login(self):
        self.call("/login", b"code=secret", 303, **{"Content-Type": "application/x-www-form-urlencoded"})

    def run_job(self, *files, query=False, failure=False, auto=False):
        job = self.call(API + ("/query" if query else ""), frame(*files, auto=auto), 202)
        end = time.monotonic() + 20
        while job["status"] == "running" and time.monotonic() < end:
            time.sleep(0.02)
            new = self.call(API + "/" + job["id"])
            for key in ("bytes", "records"):
                self.assertGreaterEqual(new[key], job[key])
            job = new
        self.assertEqual(job["status"], "failed" if failure else "complete", job)
        self.assertFalse((self.jobs / ".upload").exists())
        return job

    @patch.object(site_store, "check_history_engine", new=lambda: None)
    def test_boundary_and_interruption(self):
        self.call(expected=401)
        self.call(body=frame(), expected=401)
        self.login()
        self.assertEqual(self.call(), {"jobs": []})
        self.assertFalse(self.store.exists())
        self.call(body=frame(), expected=403, Origin="null")
        self.call(expected=400, Host="other.example")
        self.call(expected=403, Origin="null")
        self.call(API + "/../catalog.sqlite", expected=404)
        for body in (b"junk", frame(MODEL), frame(("path", b"/ignored"), MODEL),
                     frame(MODEL, MODEL, ("smf", RDW))):
            self.call(body=body, expected=400)
        self.call(API + "/query", frame(MODEL, ("smf", RDW)), 400)
        self.assertFalse((self.store / "catalog.sqlite").exists())
        identifier = "a" * 32
        path = self.jobs / (identifier + ".json")
        path.write_text(json.dumps(dict(id=identifier, created="2025", status="running")))
        upload = self.jobs / ".upload"
        upload.mkdir()
        (upload / "upload-0.bin").write_bytes(RDW)
        self.assertEqual(self.call()["jobs"][0]["phase"], "Interrupted")
        self.assertFalse(upload.exists())
        path.write_bytes(b"bad")
        self.assertEqual(self.call()["jobs"][0]["status"], "failed")

    def test_orphan_cleanup_requires_matching_ownership_marker(self):
        self.login()
        upload = self.jobs / ".upload"
        token = "f" * 32
        owned = upload / (".scratch-" + token)
        owned.mkdir(parents=True)
        (upload / (".owner-" + token)).touch()
        (owned / "manual.csv").write_bytes(b"private copy")
        self.assertEqual(self.call()["jobs"], [])
        self.assertFalse(upload.exists())
        unknown = upload / (".scratch-" + token)
        unknown.mkdir(parents=True)
        (unknown / "manual.csv").write_bytes(b"keep")
        self.call(expected=500)
        self.assertEqual((unknown / "manual.csv").read_bytes(), b"keep")

    @patch.object(site_store, "check_history_engine", new=lambda: None)
    def test_concurrent_import(self):
        started, release = threading.Event(), threading.Event()

        def pause(*args, **kwargs):
            started.set()
            release.wait(5)
            raise ValueError("private data")

        self.login()
        body = frame(MODEL, ("smf", RDW))
        with patch.object(site_store, "ingest", pause):
            job = self.call(API, body, 202)
            try:
                self.assertTrue(started.wait(5))
                self.call(API, body, 409)
                self.assertEqual(self.call()["jobs"][0]["status"], "running")
            finally:
                release.set()
        for _ in range(100):
            job = self.call(API + "/" + job["id"])
            if job["status"] != "running":
                break
            time.sleep(.02)
        self.assertEqual(job["status"], "failed")
        self.assertNotIn("private data", job["error"])

    @unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
    def test_recover_after_process_exit_during_import_and_query(self):
        self.login()
        other = self.store / "tmp-unrelated"
        other.mkdir(parents=True)
        (other / "manual.csv").write_bytes(b"user file")
        activity = b"private activity contents"
        # Kill the worker after real CSV export, bypassing all finally blocks.
        script = """
from io import BytesIO
import os
import sys
from types import SimpleNamespace
import native_history
from native_server import stage
import site_store

def stop(*args, **kwargs):
    os._exit(71)

if sys.argv[2] == "import":
    site_store._publish = stop
else:
    site_store.analyze.run = stop
body = sys.stdin.buffer.read()
request = SimpleNamespace(rfile=BytesIO(body), route=lambda: "/api/history",
                          respond=lambda *args: None)
native_history.History(sys.argv[1]).post(request, len(body), stage)
"""
        for phase in ("import", "query"):
            with self.subTest(phase=phase):
                child = subprocess.run([sys.executable, "-c", script, str(self.store), phase],
                                       input=frame(("smf", RDW), MODEL, MAP, ("activity", activity)),
                                       cwd=EX.parent, timeout=30)
                self.assertEqual(child.returncode, 71)
                upload = self.jobs / ".upload"
                self.assertTrue(list(upload.rglob("intervals.csv")))
                if phase == "query":
                    copies = [p.read_bytes() for p in upload.rglob("manual.csv")]
                    self.assertEqual(copies, [activity])
                job = self.call()["jobs"][0]
                self.assertEqual(job["phase"], "Interrupted")
                self.assertEqual(job["imported"], phase == "query")
                self.assertFalse(upload.exists())
                self.assertFalse(list(self.store.rglob("intervals.csv")))
                self.assertEqual(list(self.store.rglob("manual.csv")), [other / "manual.csv"])
                self.assertEqual((other / "manual.csv").read_bytes(), b"user file")
        self.run_job(MODEL, query=True)

    @unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
    def test_restart_deduplication_and_requery(self):
        self.login()
        failed = self.run_job(("smf", RDW), ("smf", b"bad"), MAP, MODEL, failure=True)
        self.assertFalse(failed["imported"])
        failed = self.run_job(("smf", RDW), MAP, ("model", b"bad"), failure=True)
        self.assertTrue(failed["imported"])
        restricted = json.loads(MODEL[1])
        restricted["cpcs"].pop("CPC-B")
        scoped = self.run_job(("model", json.dumps(restricted).encode()), query=True)
        self.assertIn("16 outside model roster", scoped["basis"])
        self.assertIn("Peaks cover only the selected roster", scoped["basis"])
        saved = self.run_job(MODEL, query=True)
        endpoint = API + "/" + saved["id"] + "/capacity"
        report = self.call(endpoint)
        self.assertEqual([p["peak_msu"] for p in report["peaks"]], ["155", "107"])
        self.assertEqual(report["monthly"][0]["usage"], "2025-01")
        job = self.run_job(("smf", RDW), MAP, ("smf", RDW), MODEL)
        self.assertEqual((job["records"], job["bytes"], job["duplicates"]), (96, 2 * len(RDW), 2))
        self.assertEqual(site_store.inventory(self.store)["counts"]["records_read"], 48)
        self.stop_server()
        self.start_server()
        self.call(endpoint, expected=401)
        self.login()
        self.assertEqual(self.call()["jobs"][0], job)
        self.assertEqual(self.call(endpoint), report)
        (self.jobs / (saved["id"] + ".capacity.json")).write_bytes(b"{}")
        self.call(endpoint, expected=409)
