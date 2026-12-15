"""Portable release build and server-side gates for the optional webapp."""
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from zipfile import ZipFile
import json
import subprocess
import sys
import unittest

from webapp.build import build, bundle
from webapp.serve import Server


class PrivateWebappTests(unittest.TestCase):
    def test_static_build_and_portable_launcher(self):
        with TemporaryDirectory() as temporary:
            dest = Path(temporary)
            site = dest / "static"
            build(site, "hosted")
            self.assertIn('href="/signout-with-chatgpt"', (site / "index.html").read_text(encoding="utf-8"))
            self.assertIn('id="analysis-form" class="card upload-card" method="dialog"', (site / "index.html").read_text(encoding="utf-8"))
            self.assertIn('id="full-form" method="dialog"', (site / "SMF-Workbench.html").read_text(encoding="utf-8"))
            self.assertFalse((site / "examples").exists())
            self.assertFalse((site / "evidence").exists())
            self.assertFalse((site / "serve.py").exists())
            self.assertEqual((site / "demo/demo-contract-product-costs.csv").read_bytes(),
                             Path("examples/demo-contract-product-costs.csv").read_bytes())
            self.assertTrue(all(path.stat().st_size < 25 * 1024 * 1024 for path in site.rglob("*") if path.is_file()))
            javascript = (site / "browser-workbench-worker.js").read_text(encoding="utf-8")
            self.assertIn("cost_analyzer.build(", javascript)
            with self.assertRaisesRegex(ValueError, "destination must be empty"):
                build(site, "hosted")
            archive_path = dest / "launcher.zip"
            bundle(archive_path)
            with ZipFile(archive_path) as archive:
                self.assertIsNone(archive.testzip())
                self.assertFalse(any("__pycache__" in name for name in archive.namelist()))
                self.assertIn("Cost-Analyzer-Workbench/start.py", archive.namelist())
                self.assertIn(b'action="/logout" method="post"', archive.read("Cost-Analyzer-Workbench/site/index.html"))
                for name in ("LICENSE", "NOTICE"):
                    self.assertEqual(archive.read(f"Cost-Analyzer-Workbench/{name}"), Path(name).read_bytes())
                archive.extractall(dest / "extract")
            launcher = dest / "extract" / "Cost-Analyzer-Workbench" / "start.py"
            help_output = subprocess.run([sys.executable, str(launcher), "--help"], cwd=temporary,
                                         capture_output=True, text=True, check=True).stdout
            self.assertIn("--no-browser", help_output)

            def check():
                return subprocess.run([sys.executable, str(launcher), "--check"], cwd=temporary,
                                      capture_output=True, text=True, timeout=15)

            result = check()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("match manifest.json", result.stdout)
            self.assertNotIn("Access code", result.stdout)
            base = launcher.parent
            (base / "site/demo/evidence89.rdw").unlink()
            with (base / "site/runtime-assets/workbench-python.zip").open("r+b") as runtime:
                runtime.write(b"!")
            (base / "README.md").write_bytes(b"")
            result = check()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("site/demo/evidence89.rdw: missing", result.stderr)
            self.assertIn("site/runtime-assets/workbench-python.zip: SHA-256 mismatch", result.stderr)
            self.assertIn("README.md: size mismatch", result.stderr)
            manifest = base / "manifest.json"
            rows = json.loads(manifest.read_text())
            manifest.write_text(json.dumps(rows[1:] + [rows[-1], ["../outside", 0, "0" * 64]]))
            result = check()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stderr.count("invalid or duplicated"), 2)
            self.assertIn("missing manifest entry", result.stderr)
            manifest.unlink()
            self.assertIn("Cannot read manifest.json", check().stderr)

    def test_protect_all_analysis_routes_and_invalidate_on_logout(self):
        with TemporaryDirectory() as temporary:
            site = Path(temporary)
            build(site, "local")
            code = "only-used-for-this-local-test"
            with Server(("127.0.0.1", 0), site, code, None) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()

                def call(method, route, body=None, **headers):
                    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
                    try:
                        connection.request(method, route, body, headers)
                        response = connection.getresponse()
                        return response.status, dict(response.getheaders()), response.read()
                    finally:
                        connection.close()

                def login(origin, value):
                    return call("POST", "/login", urlencode({"code": value}), Origin=origin,
                                **{"Content-Type": "application/x-www-form-urlencoded"})

                try:
                    status, headers, _ = call("GET", "/")
                    self.assertEqual((status, headers["Location"]), (303, "/login"))
                    for route in ("/app.js", "/SMF-Workbench.html", "/browser-workbench-worker.js", "/demo/synthetic70.rdw",
                                  "/demo/demo-contract-product-costs.csv",
                                  "/runtime-assets/pyodide.asm.wasm", "/samples/gp-control.rdw", "/../README.md"):
                        self.assertEqual(call("GET", route)[0], 401, route)
                    self.assertEqual(call("GET", "/", Host="not-the-configured-host.example")[0], 400)
                    self.assertEqual(login("https://other-origin.example", code)[0], 403)
                    self.assertEqual(login(server.origin, "wrong-code")[0], 401)
                    status, headers, _ = login(server.origin, code)
                    self.assertEqual(status, 303)
                    cookie = headers["Set-Cookie"]
                    self.assertIn("HttpOnly; SameSite=Strict", cookie)
                    token = cookie.split(";", 1)[0]
                    status, headers, body = call("GET", "/", Cookie=token)
                    self.assertEqual(status, 200)
                    self.assertIn(b'<h1 id="overview-title">Analysis results</h1>', body)
                    self.assertIn(b'<h1 id="configuration-title">Configuration</h1>', body)
                    self.assertIn(b'<h1 id="validation-heading" tabindex="-1">System Validation Center</h1>', body)
                    self.assertEqual(headers["Cache-Control"], "no-store")
                    status, headers, _ = call("HEAD", "/runtime-assets/pyodide.asm.wasm", Cookie=token)
                    self.assertEqual((status, headers["Content-Type"]), (200, "application/wasm"))
                    self.assertEqual(call("GET", "/../README.md", Cookie=token)[0], 404)
                    self.assertEqual(call("POST", "/upload", body=b"data", Cookie=token, Origin=server.origin)[0], 405)
                    self.assertEqual(call("GET", "/app.js", Cookie=token)[0], 200)
                    for route in ("/demo/synthetic70.rdw", "/samples/gp-control.rdw"):
                        self.assertEqual(call("GET", route, Cookie=token)[0], 200, route)
                    status, headers, _ = call("POST", "/logout", Origin=server.origin, Cookie=token)
                    self.assertEqual((status, headers["Location"]), (303, "/login"))
                    self.assertEqual(call("GET", "/app.js", Cookie=token)[0], 401)
                finally:
                    server.shutdown()
                    thread.join(timeout=5)

    def test_nonlocal_listener_requires_private_https_configuration(self):
        result = subprocess.run([sys.executable, "webapp/serve.py", "--bind", "0.0.0.0"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("require a configured HTTPS", result.stderr)


if __name__ == "__main__":
    unittest.main()
