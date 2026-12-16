"""Verified recovery through the native upload protocol, using synthetic rows."""
from hashlib import sha256
from io import BytesIO
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from native_history import History
from native_server import stage


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.history = History(Path(directory.name) / "store")
        source = (Path(__file__).parent / "examples/committee.rdw").read_bytes()
        row = source[:int.from_bytes(source[:2], "big")]
        self.raw = "private.raw", row[4:]
        self.lengths = "private.lengths", f"{len(row)}\n".encode()
        self.digest = "private.normalized.sha256", sha256(row).hexdigest().encode() + b"\r\n"
        self.trio = [self.digest, self.raw, self.lengths]
        self.row = row

    def respond(self, status, data, *args):
        self.assertNotIn(b"private", data)
        self.assertEqual(status, self.expected, data)
        return json.loads(data) if status < 300 else data

    def route(self):
        return "/api/history" + self.suffix

    def post(self, parts, expected=200, suffix="/inspect", framing="auto"):
        self.suffix, self.expected = suffix, expected
        metadata = dict(files=[dict(key="smf", name=name, size=len(body)) for name, body in parts])
        if suffix != "/query":
            metadata["intake"] = dict(framing=framing)
        header = json.dumps(metadata).encode()
        data = len(header).to_bytes(4, "big") + header + b"".join(body for _, body in parts)
        self.rfile = BytesIO(data)
        return self.history.post(self, len(data), stage)

    def test_mixed_inspect(self):
        first, second = self.post([("ordinary.rdw", self.row)] + self.trio)["files"]
        self.assertTrue(second.pop("restored"))
        self.assertEqual(first, second)
        self.assertNotIn("restored", self.post([self.raw])["files"][0])
        self.assertFalse(self.history.root.exists())

    def test_reject_without_fallback(self):
        for parts in ([self.raw, self.digest], [self.lengths, self.raw], [self.digest, self.lengths],
                      [self.raw, self.lengths, ("other.normalized.sha256", self.digest[1])],
                      [self.raw, self.lengths, (self.digest[0], b"0" * 64)],
                      [self.raw, self.lengths, (self.digest[0], b"0" * 67)],
                      [self.raw, ("../private.lengths", self.lengths[1]), self.digest],
                      [self.raw, (self.lengths[0], b"18"), self.digest],
                      *(self.trio + [part] for part in self.trio)):
            self.post(parts, 422)
        self.post(self.trio, 422, framing="nordw")
        self.assertFalse(self.history.root.exists())

    @unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
    def test_import_and_cleanup(self):
        self.post(self.trio, 400, "/query")
        self.post([self.raw, self.lengths, (self.digest[0], b"0" * 64)], 422, "")
        self.assertFalse(self.history.upload.exists())
        job = self.post(self.trio, 202, "")
        self.assertEqual(job["restored"], 1)
        deadline = monotonic() + 20
        while self.history.busy.locked() and monotonic() < deadline:
            sleep(.02)
        job = self.history._read(job["id"])
        self.assertEqual(job["status"], "complete", job)
        self.assertEqual(job["files"], 1)
        self.assertTrue(job["imported"])
        self.assertFalse(self.history.upload.exists())
