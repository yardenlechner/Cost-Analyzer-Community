"""CLI, error handling and disclosure boundary tests."""

import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import validate_site as site


EXAMPLES = Path(__file__).resolve().parent / "examples"
CANARY = "/private/SID42/2026-09-17 price=87654.32 " + "abcd" * 16


class SiteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.private = self.folder / "private.json"
        self.export = self.folder / "diagnostics.json"

    def cli(self, *args, answer=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
             patch("sys.stdin", io.StringIO(answer)):
            code = site.main(list(map(str, args)))
        return code, out.getvalue(), err.getvalue()

    def test_demo(self):
        code, _, _ = self.cli(EXAMPLES / "synthetic70.rdw", EXAMPLES / "evidence89.rdw",
                              "--model", EXAMPLES / "mvm-model.json",
                              "--mapping", EXAMPLES / "synthetic70-map.csv",
                              "--report", self.private)
        report = json.loads(self.private.read_text())
        self.assertEqual((code, report["status"]), (0, "WARNING"), report["checks"])
        metrics = report["metrics"]
        self.assertEqual(metrics["records_read"], 60)
        self.assertGreater(metrics["records_per_second"], 0)
        self.assertGreater(metrics["validation_seconds"], 0)
        self.assertIn("process_peak_rss_bytes", metrics)
        self.assertIn("--mapping", report["replay_arguments"])
        checks = {r["code"]: r for r in report["checks"]}
        for row in checks.values():
            for key in ("detail", "action", "source"):
                self.assertTrue(row[key])
        expected = dict.fromkeys(site.CODES, "PASS")
        expected["MODEL_COVERAGE"] = "WARNING"
        for key in ("EXTERNAL_REFERENCE", "SCRT_REFERENCE", "MONTHLY_REFERENCE", "R4HA_REBUILD"):
            expected[key] = "NOT_TESTED"
        self.assertEqual({k: row["status"] for k, row in checks.items()}, expected)
        self.assertEqual(site.sanitized(report)["checks"],
                         [dict(code=k, status=v) for k, v in expected.items()])
        legacy = copy.deepcopy(report)
        next(row for row in legacy["checks"] if row["code"] == "EXTERNAL_REFERENCE")["code"] = "BMC_REFERENCE"
        self.assertEqual(site.sanitized(legacy), site.sanitized(report))
        self.assertEqual({p["cpc"]: p["peak_msu"] for p in metrics["peaks"] if p["product"] is None},
                         {"CPC-A": "155", "CPC-B": "107"})

    def failure(self):
        with patch("validation_engine.run", side_effect=RuntimeError(CANARY)):
            report = site.validate([self.private])
        self.assertIn(CANARY, json.dumps(report))
        self.assertEqual(report["status"], "FAIL")
        return report

    def test_fixed_schema_even_on_error(self):
        report = self.failure()
        report[CANARY] = {CANARY: 87654}
        report["metrics"] = {CANARY: 87654}
        report["checks"].reverse()
        for row in report["checks"]:
            row.update(action=CANARY, source=CANARY)
            row[CANARY] = CANARY
        self.assertEqual(site.sanitized(report), {
            "schema": "site-diagnostics-v1",
            "checks": [{"code": code, "status": "FAIL" if code == "VALIDATION_RUN" else "NOT_TESTED"}
                       for code in site.CODES]})

    def test_fail_closed(self):
        report = self.failure()
        for field, value in (("code", CANARY), ("code", site.CODES[0]),
                             ("status", CANARY), ("status", ["PASS"]), ("code", None)):
            bad = copy.deepcopy(report)
            bad["checks"][1][field] = value
            with self.assertRaises(ValueError):
                site.sanitized(bad)
        for bad in (None, {}, dict(report, checks=[]), dict(report, status=CANARY),
                    dict(report, schema=CANARY), dict(report, checks=report["checks"][:-1])):
            with self.assertRaises(ValueError):
                site.sanitized(bad)
        self.private.write_text('{"status":"FAIL",' + json.dumps(report)[1:])
        code, out, err = self.cli("--preview", self.private, "--export", self.export, answer="EXPORT\n")
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("SID42", err)
        self.assertFalse(self.export.exists())

    def test_preview_then_opt_in_no_overwrite(self):
        self.private.write_text(json.dumps(self.failure()))
        args = ("--preview", self.private)
        code, preview, err = self.cli(*args)
        self.assertEqual(code, 0)
        self.assertNotIn("SID42", preview + err)
        self.assertEqual(list(self.folder.iterdir()), [self.private])
        args += ("--export", self.export)
        for answer in ("", "yes\n"):
            self.assertEqual(self.cli(*args, answer=answer)[0], 2)
            self.assertFalse(self.export.exists())
        self.assertEqual(self.cli(*args, answer="EXPORT\n")[:2], (0, preview))
        self.assertEqual(self.export.read_text(), preview)
        self.export.write_text("preserve")
        self.assertEqual(self.cli(*args, answer="EXPORT\n")[0], 2)
        self.assertEqual(self.export.read_text(), "preserve")

    def test_broken_boundary_private_only(self):
        raw = self.folder / "SID42.rdw"
        raw.write_bytes(b"\x00\x40\x00\x00")
        args = (raw, "--scan-only", "--report", self.private)
        self.assertEqual(self.cli(*args)[0], 1)
        original = self.private.read_bytes()
        diagnostic = site.sanitized(json.loads(original))
        self.assertNotIn("SID42", json.dumps(diagnostic))
        self.assertIn(dict(code="RDW_BOUNDARIES", status="FAIL"), diagnostic["checks"])
        self.assertIn(dict(code="MODEL_BUILD", status="NOT_TESTED"), diagnostic["checks"])
        self.assertEqual(self.cli(*args)[0], 2)
        self.assertEqual(self.private.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
