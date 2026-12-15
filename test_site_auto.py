"""Synthetic store checks for observed membership, nominal timing and gaps."""
from datetime import datetime, timedelta
from importlib.util import find_spec
from inspect import GEN_CLOSED, getgeneratorstate
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import make_demo
import site_store


START = datetime(2025, 2, 1)


def sample(member, minute, value, *, delay=0, duration="1500000"):
    when = START + timedelta(minutes=minute, seconds=delay)
    row = bytearray(make_demo.rdw_record(make_demo.SYSTEMS[member], when, value))
    offset = make_demo.HEADER_LENGTH + 18
    row[offset:offset + 4] = make_demo.packed(duration)
    return bytes(row)


@unittest.skipUnless(find_spec("duckdb"), "optional DuckDB dependency")
class AutomaticStoreTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / "store"
        self.quarters = [sample(0, 15 * n, 10 * (n + 1)) for n in range(4)]

    def store(self, records):
        path = self.folder / "capture.rdw"
        path.write_bytes(b"".join(records))
        site_store.ingest(self.root, [path], framing="auto")

    def test_mixed_cadence_missing_then_complete(self):
        self.store(self.quarters + [sample(1, 0, 60, delay=-2, duration="3002050")])
        report = site_store.query_auto(self.root)
        self.assertEqual(report["model"]["start"], START.isoformat())
        self.assertEqual(report["capacity"]["hours"][0]["lpar_means"], {"DEMOA1": "25"})
        self.assertIsNone(report["capacity"]["peaks"][0]["peak_msu"])
        self.assertTrue(report["capacity"]["missing"])
        self.store([sample(1, 30, 80, delay=2, duration="2957950")])
        report = site_store.query_auto(self.root, self.folder / "report")
        self.assertEqual(report["counts"]["intervals"], 6)
        self.assertEqual(report["provenance"]["interval_counts_by_minutes"], {"15": 4, "30": 2})
        self.assertEqual(report["provenance"]["timing_adjustments"], 2)
        self.assertEqual(report["capacity"]["peaks"][0]["peak_msu"], "95")
        self.assertEqual(report["capacity"]["missing"], [])
        model = report["model"]
        with self.assertRaisesRegex(ValueError, "variable interval"):
            site_store.query(self.root, model)
        cpc, = model["cpcs"]
        model.update(cpcs={cpc: ["DEMOA2"]}, interval_minutes=30)
        chosen = site_store.query(self.root, model)
        self.assertEqual(chosen["counts"]["intervals"], 2)
        self.assertEqual(chosen["capacity"]["peaks"][0]["peak_msu"], "70")
        self.assertEqual(chosen["capacity"]["hours"][0]["lpar_means"], {"DEMOA2": "70"})
        self.assertEqual(chosen["provenance"]["excluded_intervals"], {"outside model roster": 4})
        self.assertEqual(chosen["provenance"]["outside_roster_members"], 1)
        self.assertIn("Peaks cover only the selected roster", chosen["capacity"]["basis"])
        self.assertEqual(chosen["provenance"]["timing_adjustments"], 2)

    def test_rounded_collision_fails_even_with_equal_values(self):
        self.store(self.quarters + [sample(0, 0, 10, delay=1)])
        # Keep the reader alive to ensure cleanup does not depend on GC.
        readers = []
        original = site_store.analyze.rows

        def track(*args, **kwargs):
            readers.append(original(*args, **kwargs))
            return readers[-1]

        with patch.object(site_store.analyze, "rows", track):
            with self.assertRaisesRegex(ValueError, "overlapping"):
                site_store.query_auto(self.root)
        self.assertEqual(getgeneratorstate(readers[-1]), GEN_CLOSED)

    def test_off_grid_and_partial_retained_but_unavailable(self):
        self.store([sample(0, 0, 10, delay=3), sample(0, 15, 20, duration="1457000")])
        report = site_store.query_auto(self.root)
        self.assertEqual(report["provenance"]["counts"]["intervals"], 2)
        self.assertEqual(report["counts"]["intervals"], 0)
        self.assertEqual(report["provenance"]["excluded_intervals"],
                         {"off-grid start": 1, "partial or unsupported duration": 1})
        self.assertIn("No complete CPC hours", report["capacity"]["basis"])
        self.assertIsNone(report["capacity"]["peaks"][0]["peak_msu"])
        with self.assertRaisesRegex(ValueError, "unexpected interval"):
            site_store.query(self.root, report["model"])

    def test_stable_phase_across_interruption(self):
        self.store([sample(0, m, 40, delay=-25, duration="2959880") for m in
                    (0, 30, 210, 240, 270, 300, 330)] + [
                        sample(0, 60, 999, delay=-25, duration="1901639"),
                        sample(0, 180, 999, delay=65, duration="2829806")])
        report = site_store.query_auto(self.root)
        self.assertEqual(report["model"]["start"], START.isoformat())
        self.assertEqual(report["provenance"]["phase_adjustments_seconds"], {"25": 7})
        self.assertEqual(report["provenance"]["excluded_intervals"], {"partial or unsupported duration": 2})
        self.assertEqual(report["counts"]["intervals"], 7)
        self.assertEqual(report["provenance"]["counts"]["intervals"], 9)
        capacity = report["capacity"]
        self.assertIn("+25 s", capacity["basis"])
        self.assertEqual([h["complete"] for h in capacity["hours"]], [True, False, False, False, True, True])
        self.assertEqual(capacity["peaks"][0]["peak_msu"], "40")
        self.assertFalse(capacity["peaks"][0]["coverage_complete"])
        with self.assertRaisesRegex(ValueError, "unexpected interval"):
            site_store.query(self.root, report["model"])

    def test_isolated_offset_cannot_establish_or_inherit_phase(self):
        self.store([sample(0, 0, 10, delay=-25), sample(0, 15, 10, delay=-25)])
        self.assertEqual(site_store.query_auto(self.root)["counts"]["intervals"], 0)
        self.store([sample(0, m, 10, delay=-25) for m in (30, 45, 90)])
        report = site_store.query_auto(self.root)
        self.assertEqual(report["counts"]["intervals"], 4)
        self.assertEqual(report["provenance"]["excluded_intervals"], {"off-grid start": 1})

    def test_overlapping_partial_does_not_create_complete_hour(self):
        self.store(self.quarters + [sample(0, 0, 999, delay=4, duration="1200123")])
        report = site_store.query_auto(self.root)
        self.assertIsNone(report["capacity"]["peaks"][0]["peak_msu"])
        self.assertEqual(report["provenance"]["excluded_intervals"]["overlapping measurement"], 1)

    def test_sparse_expansion_rejected(self):
        self.store([self.quarters[0], sample(0, 4 * 365 * 24 * 60, 20)])
        with self.assertRaisesRegex(ValueError, "window too large"):
            site_store.query_auto(self.root)

    def test_incomplete_split_recovered_from_complete_replay(self):
        from test_smf70_split import pieces
        _, first, last = pieces()
        self.store([first, self.quarters[0]])
        info = site_store.inventory(self.root)
        self.assertEqual(info["counts"]["intervals"], 1)
        self.assertEqual(info["counts"]["incomplete_split_records"], 1)
        self.store([first, self.quarters[0]])
        self.assertEqual(site_store.inventory(self.root), info)
        self.store([first, last])
        recovered = site_store.inventory(self.root)
        self.assertEqual(recovered["sources"][0]["counts"]["incomplete_split_records"], 1)
        counts = recovered["counts"]
        self.assertEqual(counts["incomplete_split_records"], 0)
        self.assertEqual(counts["intervals"], 2)
        self.assertEqual(counts["records_read"], 3)
        self.assertEqual(counts["overlapping_duplicate_records"], 1)

    def test_registration_only(self):
        site_store.ingest(self.root, [Path(__file__).parent / "examples" / "evidence89.rdw"])
        output = self.folder / "report"
        self.assertIsNone(site_store.query_auto(self.root, output))
        self.assertFalse(output.exists())

    def test_staggered_half_hours_require_quarter_grid_and_peer(self):
        self.store([sample(0, m, v, duration="3000000")
                    for m, v in [(15, 10), (45, 20), (75, 30), (105, 40)]])
        self.assertEqual(site_store.query_auto(self.root)["counts"]["intervals"], 0)
        self.store([sample(1, m, 15) for m in range(0, 120, 15)])
        report = site_store.query_auto(self.root)
        self.assertEqual(report["provenance"]["staggered_intervals"], 4)
        self.assertIn("4 staggered", report["capacity"]["basis"])
        self.assertEqual(report["counts"]["intervals"], 12)
        self.assertEqual([h["complete"] for h in report["capacity"]["hours"]], [False, True, False])
        self.assertEqual(report["capacity"]["peaks"][0]["peak_msu"], "45")
        with self.assertRaisesRegex(ValueError, "unexpected interval"):
            site_store.query(self.root, report["model"])
        self.store([sample(0, 195, 999, duration="3000000")])
        self.assertEqual(site_store.query_auto(self.root)["provenance"]["excluded_intervals"],
                         {"off-grid start": 1})
        self.store([sample(0, 60, 999)])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            site_store.query_auto(self.root)
