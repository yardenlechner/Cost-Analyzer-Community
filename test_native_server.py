"""Exercise Studio's loopback boundary over HTTP, independently of engine results."""
import json
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from native_server import BINARY, MAX_BODY, MAX_METADATA, NativeServer
from webapp import build


def frame(metadata, content=b""):
    data = json.dumps(metadata).encode()
    return len(data).to_bytes(4, "big") + data + content


class NativeHTTPTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        site = Path(tmp.name)
        (site / "index.html").write_text("Studio")
        self.calls = []
        self.server = NativeServer(0, site, "secret", self.run_analysis)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.headers = {"Origin": self.server.origin, "Content-Type": BINARY}

    def run_analysis(self, request, paths, root):
        self.calls.append((root, paths, [p.read_bytes() for p in paths]))
        if request.get("invalid"):
            raise ValueError("Missing model.")
        archive = root / "report.zip"
        archive.write_bytes(b"PK-test")
        return {"ok": True}, archive

    def request(self, body=b"", path="/api/run", method="POST", **headers):
        client = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            client.request(method, path, body, self.headers | headers)
            response = client.getresponse()
            return response.status, response.read(), response.getheader("Set-Cookie")
        finally:
            client.close()

    def login(self):
        status, _, cookie = self.request(b"code=secret", "/login",
                                         **{"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 303)
        self.headers["Cookie"] = cookie.split(";")[0]

    def test_auth_and_origin(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.request()[0], 401)
        self.login()
        self.assertEqual(self.request(Origin="null")[0], 403)
        self.assertEqual(self.request(Host="other.example")[0], 403)
        for path in ("/start.py", "/../native_engine.py", "/api/run"):
            self.assertEqual(self.request(path=path, method="GET")[0], 404)
        self.assertEqual(self.request(path="/logout")[0], 303)
        self.assertEqual(self.request()[0], 401)
        self.assertFalse(self.calls)

    def test_upload_response_and_cleanup(self):
        self.login()
        upload = frame({"files": [{"name": "../secret", "size": 2}, {"size": 3}]}, b"abcde")
        status, body, _ = self.request(upload)
        self.assertEqual(status, 200)
        size = int.from_bytes(body[:4], "big")
        self.assertEqual(json.loads(body[4:4+size]), {"ok": True})
        self.assertEqual(body[4+size:], b"PK-test")
        root, paths, contents = self.calls[0]
        self.assertEqual(contents, [b"ab", b"cde"])
        self.assertTrue(all(p.parent == root for p in paths))
        self.assertTrue(self.server.busy.acquire(timeout=5))
        self.server.busy.release()
        self.assertEqual(self.request(frame({"files": [], "invalid": True}))[:2], (422, b"Missing model."))
        # HTTP clients may receive the final byte just before the cleanup runs.
        self.assertTrue(self.server.busy.acquire(timeout=5))
        self.server.busy.release()
        self.assertFalse(any(directory.exists() for directory, _, _ in self.calls))

    def test_reject_invalid_framing(self):
        self.login()
        self.assertEqual(self.request(**{"Content-Length": str(MAX_BODY + 1)})[0], 413)
        self.assertEqual(self.request(**{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request(**{"Transfer-Encoding": "chunked"})[0], 400)
        for body in (b"", b"junk", (MAX_METADATA + 1).to_bytes(4, "big"),
                     frame([]), frame({"files": []}, b"extra"),
                     frame({"files": [{"size": True}]}, b"x"),
                     frame({"files": [{"size": 2}]}, b"x")):
            self.assertEqual(self.request(body)[0], 400)
            # Wait for the handler to finish cleanup before sending the next request.
            self.assertTrue(self.server.busy.acquire(timeout=5))
            self.server.busy.release()
        self.assertFalse(self.calls)


class NativeBuildTest(unittest.TestCase):
    def test_static_assets(self):
        with TemporaryDirectory() as temp:
            site = Path(temp)
            build.build(site, "native")
            self.assertIn('name="native-engine"', (site / "index.html").read_text(encoding="utf-8"))
            self.assertTrue((site / "native-worker.js").is_file())
            self.assertFalse((site / "runtime-assets").exists())
            self.assertFalse(list(site.rglob("*.py")))
