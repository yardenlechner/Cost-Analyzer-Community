"""Exercise the native bridge with the same ordered captures as Studio."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import native_engine


EX = Path(__file__).parent / "examples"


class NativeEngineTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = [EX / f for f in ("synthetic70.rdw", "evidence89.rdw",
                                       "mvm-model.json", "synthetic70-map.csv")]
        self.files = [{"key": key} for key in ("smf", "smf", "model", "mapping")]
        self.req = dict(files=self.files, formats=["rdw", "rdw"], bindTrace=True)

    def test_report_and_bound_trace(self):
        result, archive = native_engine.run(self.req, self.paths, self.root)
        json.dumps(result, allow_nan=False)
        counts = result["counts"]
        self.assertEqual((counts["records_read"], counts["intervals"], counts["registrations"]),
                         (60, 48, 12))
        with ZipFile(archive) as z:
            self.assertEqual(z.read("summary.html").decode(), result["pages"]["summary.html"])
            self.assertIn("hourly-msu.html", result["pages"])
            self.assertEqual(json.loads(z.read("input-digests.json"))["logical_rdw_sha256"],
                             result["trace"]["logical_rdw_sha256"])
        trace = dict(result["trace"], cpc="CPC-A", lpar="DEMOA1", hour="2025-01-10T08:00:00", mean="70")
        req = dict(files=self.files[:2] + self.files[3:], formats=["rdw"] * 2, trace=trace)
        paths = self.paths[:2] + self.paths[3:]
        data, archive = native_engine.run(req, paths, self.root)
        self.assertIsNone(archive)
        self.assertEqual(data["starts"], 4)
        self.assertEqual([row[5] for row in data["rows"]], [67, 69, 71, 73])
        with self.assertRaisesRegex(ValueError, "Source records"):
            native_engine.run(req, [paths[1], paths[0], paths[2]], self.root)
        with self.assertRaisesRegex(ValueError, "SID map"):
            native_engine.run(req, paths[:2] + [paths[0]], self.root)
        trace["mean"] = "71"
        with self.assertRaisesRegex(ValueError, "Mean"):
            native_engine.run(req, paths, self.root)

    def test_validation_and_raw_hashes(self):
        data, archive = native_engine.run(dict(files=self.files, validate=True), self.paths, self.root)
        self.assertIsNone(archive)
        self.assertEqual(data["report"]["metrics"]["records_read"], 60)
        self.assertEqual(data["sanitized"]["schema"], "site-diagnostics-v1")
        self.assertNotIn("replay_arguments", data["sanitized"])
        data, archive = native_engine.run(dict(files=self.files[:2], hash=True), self.paths[:2], self.root)
        self.assertIsNone(archive)
        self.assertEqual(data["digests"], [sha256(p.read_bytes()).hexdigest() for p in self.paths[:2]])

    def test_mixed_framing(self):
        data = self.paths[1].read_bytes()
        blocked = self.root / "blocked"
        blocked.write_bytes((len(data) + 4).to_bytes(2, "big") + bytes(2) + data)
        self.paths[1] = blocked
        self.req.update(formats=["rdw", "bdw"], options={"show_prices": True})
        result, _ = native_engine.run(self.req, self.paths, self.root)
        self.assertEqual(result["counts"]["records_read"], 60)

    def test_job_shift_ranking(self):
        from test_job_group_plan import FIXTURE
        from test_job_group_shift import SHIFT

        files = [{"key": k} for k in ("smf", "model", "mapping", "workload_job_map", "job_group_plan")]
        paths = [*FIXTURE[:4], SHIFT]
        options = {"additional_job_shifts": [-3, 4, 2, 5, 3, -2]}
        req = dict(files=files, formats=["rdw"], options=options)
        _, archive = native_engine.run(req, paths, self.root)
        with ZipFile(archive) as z:
            rows = json.loads(z.read("job-group-plan.json"))["shift_ranking"]
        self.assertEqual([(r["plan"]["shift"]["hours"], r["rank"]) for r in rows],
                         [(2, 1), (3, 1), (4, 1), (1, 4), (-2, 5), (-3, None), (5, None)])
        for offsets in ([], [True], [0], [3, 3], [2.0], ["2"], list(range(2, 26))):
            options["additional_job_shifts"] = offsets
            with self.subTest(offsets=offsets), self.assertRaisesRegex(ValueError, "whole-hour shifts"):
                native_engine.run(req, paths, self.root)
        # The analyzer checks for a duplicate of the original plan's offset.
        options["additional_job_shifts"] = [1]
        with self.assertRaisesRegex(ValueError, "distinct shift hours"):
            native_engine.run(req, paths, self.root)

    def test_reject_untrusted_parameters(self):
        for override in [
            dict(output="/tmp/report"), dict(options={"mapping": "/etc/passwd"}),
            dict(options={"historical": 1}), dict(options={"job_hours": [False]}),
            dict(files=self.files[:3] + [{"key": "../mapping"}]),
            dict(files=self.files[:3] + [{"key": "model"}]),
            dict(formats=["rdw"]), dict(hash=True, validate=True),
            dict(files=self.files[:3] + [{"key": "output"}]),
        ]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                native_engine.run({**self.req, **override}, self.paths, self.root)
        self.assertEqual(list(self.root.iterdir()), [])
