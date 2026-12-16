"""Synthetic History imports and Windows sharing failures."""
from importlib.util import find_spec
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import native_history
from test_smf72 import synthetic72
import site_store
import test_native_history as history
import test_intake_backend as intake


def automatic(*files):
    data = intake.request(*files, framing="auto", encoding="auto")
    size = int.from_bytes(data[:4], "big")
    header = json.dumps(dict(json.loads(data[4:4+size]), autoAnalyze=True)).encode()
    return len(header).to_bytes(4, "big") + header + data[4+size:]


class HistoryAutoTest(unittest.TestCase):
    setUp = history.HistoryTests.setUp
    start_server = history.HistoryTests.start_server
    stop_server = history.HistoryTests.stop_server
    call = history.HistoryTests.call
    login = history.HistoryTests.login
    import_job = intake.PreviewTest.import_job

    def test_inventory_bound_preserves_job_subtypes(self):
        inventory = [dict(type=1, subtype=n, records=1) for n in range(native_history.MAX_INVENTORY_TYPES)]
        inventory.append(dict(type=30, subtype=5, records=4))
        report = dict(historyActivity={}, provenance=dict(unique_by_type=inventory))
        activity = native_history._activity_payload(report)["historyActivity"]
        self.assertTrue(activity["inventoryTruncated"])
        self.assertEqual(len(activity["inventory"]), native_history.MAX_INVENTORY_TYPES)
        self.assertIn(inventory[-1], activity["inventory"])

    def test_preflight_is_authenticated_read_only_and_optional_for_inspection(self):
        route = history.API + "/preflight"
        self.call(route, expected=401)
        self.login()
        self.call(route, expected=403, Origin="null")
        with patch.dict("sys.modules", {"duckdb": None}):
            result = self.call(route)
            self.assertFalse(result["ready"])
            self.assertIn("python start.py --check-site", result["error"])
            with patch("native_server.stage") as stage:
                self.call(history.API, automatic(intake.SMF), 503)
                self.call(history.API + "/query", history.frame(history.MODEL), 503)
                stage.assert_not_called()
            preview = self.call(intake.PREVIEW, intake.request(intake.SMF))
            self.assertEqual(preview["files"][0]["supported"], 48)
            with patch.object(site_store, "_append") as append:
                with self.assertRaisesRegex(ValueError, "install duckdb"):
                    site_store.ingest(self.store, [Path("unused")])
                append.assert_not_called()
        with patch.object(site_store, "check_history_engine", side_effect=OSError("sensitive detail")):
            self.assertNotIn("sensitive detail", self.call(route)["error"])
        self.assertFalse(self.store.exists())

    @unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
    def test_workload_absent_filtered_and_saved(self):
        self.login()

        def activity(job):
            return self.call(history.API + "/" + job["id"] + "/capacity")["historyActivity"]

        capacity = self.import_job(automatic(intake.SMF, history.MAP))
        self.assertIn("No SMF 72-3", activity(capacity)["workloadReason"])
        periods = ("smf", synthetic72() * 2)
        mixed = self.import_job(automatic(periods, history.MAP))
        self.assertEqual(mixed["inputs"][0]["members"][0]["rows"], {"72-3": 2})
        full = activity(mixed)
        self.assertEqual(full["workloadReason"], "")
        self.assertIn(dict(type=72, subtype=3, observed=2, decoded=1, stored=2, selected=2, displayed=2),
                      full["stages"])
        replay = self.import_job(automatic(periods, history.MAP))
        self.assertEqual(replay["inputs"][0]["rows"], {})
        self.assertEqual(activity(replay)["stages"], full["stages"])
        scoped = activity(history.HistoryTests.run_job(self, history.MODEL, query=True))
        self.assertIn("Widen the model window", scoped["workloadReason"])
        self.assertIn(dict(type=72, subtype=3, observed=2, decoded=1, stored=2, selected=0, displayed=0),
                      scoped["stages"])

    @patch.object(site_store, "check_history_engine", new=lambda: None)
    def test_auto_validation(self):
        self.login()
        self.call(history.API, automatic(intake.SMF, history.MODEL), 400)
        self.call(intake.PREVIEW, automatic(intake.SMF), 400)
        self.call(history.API + "/query", automatic(intake.SMF), 400)
        for item in (history.MODEL, history.MAP, intake.SMF, ("activity", b"")):
            self.call(history.API + "/query", history.frame(item, auto=True), 400)

    @unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
    def test_activity_without_capacity_then_saved_query_and_window(self):
        self.login()
        evidence = ("smf", (history.EX / "evidence89.rdw").read_bytes())
        job = self.import_job(automatic(evidence, history.MAP))
        self.assertEqual(job["phase"], "Imported", job)
        self.assertTrue(job["activityOnly"])
        self.assertNotIn("sha256", job)
        self.assertIsNone(site_store.query_auto(self.store))
        endpoint = history.API + "/" + job["id"] + "/capacity"
        data = self.call(endpoint)
        self.assertEqual(set(data), {"historyActivity"})
        summary = data["historyActivity"]
        self.assertEqual(summary["inventory"], [{"type": 89, "subtype": 1, "records": 12}])
        self.assertEqual(summary["counts"], job["activityCounts"])
        self.assertEqual(summary["counts"]["products"], 12)
        self.assertTrue(summary["products"])
        self.assertNotIn("historyActivity", self.call()["jobs"][0])
        saved = history.HistoryTests.run_job(self, query=True, auto=True)
        self.assertFalse(saved["imported"])
        self.assertEqual(self.call(history.API + "/" + saved["id"] + "/capacity"), data)
        combined = self.import_job(automatic(intake.SMF, history.MAP))
        self.assertEqual(combined["phase"], "Complete", combined)
        self.assertEqual(combined["activityCounts"], summary["counts"])
        self.assertEqual(self.call(endpoint), data)
        model = dict(json.loads(history.MODEL[1]), end="2025-01-10T09:00:00")
        scoped = history.HistoryTests.run_job(self, ("model", json.dumps(model).encode()), query=True)
        result = self.call(history.API + "/" + scoped["id"] + "/capacity")
        self.assertTrue(result["hours"])
        self.assertEqual({r["hour"] for r in result["historyActivity"]["products"]}, {model["start"]})
        self.assertLess(scoped["activityCounts"]["products"], 12)
        (self.jobs / (job["id"] + ".activity.json")).write_bytes(b"{}")
        self.call(endpoint, expected=409)

    @patch.object(site_store, "check_history_engine", new=lambda: None)
    def test_retry_during_polling_and_recovery(self):
        self.login()
        replace = Path.replace
        blocked = set()

        def deny_once(temp, target):
            if target.parent == self.jobs and target.exists():
                phase = json.loads(temp.read_text(encoding="utf-8"))["phase"]
                if phase not in blocked:
                    blocked.add(phase)
                    exc = PermissionError("sharing violation")
                    exc.winerror = 5
                    raise exc
            return replace(temp, target)

        info = {"counts": {"incomplete_split_records": 2}}
        report = dict(capacity=dict(hours=[{}], basis="Observed members"), provenance=info,
                      monthly=[dict(rows=[dict(product=None, observed=4, expected=744)])])
        body = automatic(intake.SMF)
        with patch.object(Path, "replace", deny_once), patch.object(site_store, "ingest", return_value=info), \
                patch.object(site_store, "query_auto", return_value=report) as query:
            job = self.import_job(body)
            self.assertEqual(job["status"], "complete", job)
            self.assertTrue(job["partialCoverage"])
            self.assertEqual(job["excludedSplits"], 2)
            data = self.call(history.API + "/" + job["id"] + "/capacity")
            self.assertEqual(job["basis"], data["basis"])
            query.return_value = None
            self.assertEqual(self.import_job(body)["phase"], "Imported")
            query.side_effect = ValueError("private message")
            failed = self.import_job(body)
            self.assertTrue(failed["imported"])
            self.assertEqual(failed["status"], "failed")
            self.assertNotIn("private message", failed["error"])
            identifier = "f" * 32
            path = self.jobs / (identifier + ".json")
            path.write_text(json.dumps(dict(id=identifier, created="2025", status="running")))
            self.assertEqual(self.call(history.API + "/" + identifier)["phase"], "Interrupted")
        self.assertTrue({"Querying", "Saving", "Complete", "Imported", "Failed", "Interrupted"} <= blocked)
        self.assertFalse(list(self.jobs.glob("*.tmp")))

    def test_persistent_denial_preserves_previous_state(self):
        path = self.store / "state.json"
        self.store.mkdir()
        native_history._save(path, {"state": "original"})
        exc = PermissionError()
        exc.winerror = 32
        with patch.object(Path, "replace", side_effect=exc), patch.object(native_history, "sleep"):
            with self.assertRaises(PermissionError):
                native_history._save(path, {"state": "replacement"})
        self.assertEqual(json.loads(path.read_text()), {"state": "original"})
        self.assertFalse(path.with_suffix(".tmp").exists())

    @unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
    def test_automatic_capacity(self):
        self.login()
        self.assertEqual(self.call(history.API + "/preflight"), {"ready": True})
        job = self.import_job(automatic(intake.SMF, history.MAP))
        self.assertEqual(job["phase"], "Complete", job)
        self.assertTrue(job["partialCoverage"])
        self.assertTrue(self.call(history.API + "/" + job["id"] + "/capacity")["hours"])
