"""Retained acceptance checks for the normal upload dashboard artifacts."""
from pathlib import Path
from html import unescape
import re
import shutil
import subprocess
import unittest
from browser.build import build

ROOT = Path(__file__).resolve().parent


class BrowserUploadTests(unittest.TestCase):
    def test_portable_build_and_embedded_demo(self):
        dashboard = (ROOT / "SMF-Workbench.html").read_text(encoding="utf-8")
        self.assertEqual(dashboard, build())
        self.assertEqual((ROOT / "browser-workbench-worker.js").read_bytes(),
                         (ROOT / "browser" / "browser-workbench-worker.js").read_bytes())
        self.assertIn('id="smf-upload"', (ROOT / "Start.html").read_text(encoding="utf-8"))
        self.assertIn('id="files" type="file"', dashboard)
        self.assertIn('charset="utf-8"', dashboard)

    def test_demo_links_stay_within_embedded_reports(self):
        demo = (ROOT / "Start.html").read_text(encoding="utf-8")
        frames = re.findall(r'<iframe id="([^"]+)"', demo)
        self.assertEqual(len(frames), len(set(frames)))
        reports = unescape(demo)
        self.assertFalse(re.findall(r'<a [^>]*href="[^"]*\.html[^"]*"', reports))
        targets = set(re.findall(r"jump:([a-zA-Z0-9_-]+)", reports))
        self.assertIn("scaling-plan-adjustments", targets)
        self.assertIn("scaling-plan-hourly-msu", targets)
        self.assertFalse(targets.difference(frames))

    def test_browser_decoder_with_synthetic_inputs(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js 22 or newer is needed for the browser decoder tests")
        version = subprocess.check_output([node, "--version"], text=True).strip()
        if int(version.split(".")[0].lstrip("v")) < 22:
            self.skipTest("Node.js 22 or newer is needed for DEFLATE ZIP coverage")
        result = subprocess.run([node, "--test", "tests/smf-upload.cjs", "tests/site-model-proposal.cjs"], cwd=ROOT,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
