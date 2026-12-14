"""Raw 70-1/72-3 cross-LPAR workload and evidence isolation acceptance."""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_product_jobs import A, B, CPC
from examples.make_workload_rollup import write
from smf70 import iter_records


def archived(root, capture, model, mapping=None, *, enabled=True):
    destination = root / ("rollup.zip" if enabled else "plain.zip")
    build([capture], destination, model, mapping=mapping, workload_rollup=enabled)
    return ZipFile(destination)


def workload_id(scope, name="BATCH", policy="POLICY", sysplex="PLEX"):
    return next(str(i) for i, label in enumerate(scope["workloads"])
                if label == dict(name=name, policy=policy, sysplex=sysplex))


def hour(scope, value):
    return next(item for item in scope["hours"] if item["hour_utc"] == f"2025-01-10T{value:02}:00:00+00:00")


class WorkloadRollupTests(TestCase):
    def test_invalid_service_period_count_or_identifier_withholds_only_affected_writer_hour(self):
        for field in ("declared_count", "period_id"):
            with self.subTest(field=field), TemporaryDirectory() as temp:
                root = Path(temp)
                original, model, mapping = write(root)
                capture = root / "invalid-period.rdw"
                with original.open("rb") as source, capture.open("wb") as output:
                    for row in iter_records(source):
                        if row[5] == 72 and row[14:18] == "DM02".encode("cp037"):
                            product, control, period = (struct.unpack_from(">I", row, at)[0] for at in (28, 36, 60))
                            if (row[product+10:product+14].hex()[1:3] == "10" and
                                    row[control+80:control+88] == "BATCH   ".encode("cp037")):
                                row = bytearray(row)
                                if field == "declared_count":
                                    struct.pack_into(">H", row, control+160, 0)
                                else:
                                    row[period+8] = 0
                        output.write(row)
                with archived(root, capture, model, mapping) as z:
                    [scope] = json.loads(z.read("workload-rollup.json"))["cpcs"]
                batch = workload_id(scope)
                affected = hour(scope, 8)
                self.assertEqual(affected["lpars"][B]["status"], "invalid_72_3")
                self.assertEqual(affected["observations"][batch]["known_subtotal_gp_seconds"], "800")
                self.assertEqual(hour(scope, 10)["observations"][batch]["measured_lpars"], 2)

    def test_normal_archive_and_independent_binary_discriminators(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            capture, model, mapping = write(root)
            with archived(root, capture, model, mapping) as rolled, archived(root, capture, model, mapping, enabled=False) as plain:
                data = json.loads(rolled.read("workload-rollup.json"))
                self.assertIn(b'href="workload-rollup.html"', rolled.read("summary.html"))
                self.assertNotIn("workload-rollup.json", plain.namelist())
                self.assertNotIn(b'href="workload-rollup.html"', plain.read("summary.html"))
                for artifact in ("intervals.csv", "workloads.csv", "capacity.json", "hourly-msu.json", "input-digests.json"):
                    self.assertEqual(rolled.read(artifact), plain.read(artifact))
                self.assertNotIn("hourly-workloads.csv", rolled.namelist())
        [scope] = data["cpcs"]
        self.assertEqual((scope["cpc"], scope["expected_lpars"]), (CPC, [A, B]))
        self.assertEqual((data["start_utc"], data["end_exclusive_utc"]), (
            "2025-01-10T06:00:00+00:00", "2025-01-10T14:00:00+00:00"))
        bid = workload_id(scope)
        aligned = hour(scope, 8)
        a, b = (aligned["lpars"][lpar] for lpar in (A, B))
        self.assertEqual((a["hour_local"], b["hour_local"]), ("2025-01-10T10:00:00",) * 2)
        self.assertEqual((a["writer"]["sid"], b["writer"]["sid"], a["matched_intervals"], b["matched_intervals"]),
                         ("DM01", "DM02", 4, 4))
        # Raw A: 4 × 200 GP seconds at 0.1. Raw B: 4 × 25 GP seconds
        # apportioned across two 0.01 rates and two 0.02 rates.
        # OVERLAP report classes and ONLINE are excluded.
        self.assertEqual(aligned["observations"][bid], dict(
            known_subtotal_gp_seconds="900", known_subtotal_million_su="81.5", measured_lpars=2,
            contributions={A: dict(gp_seconds="800", million_su="80"), B: dict(gp_seconds="100", million_su="1.5")}))
        zero = hour(scope, 10)["observations"][bid]
        self.assertEqual((zero["known_subtotal_gp_seconds"], zero["measured_lpars"]), ("0", 2))
        self.assertEqual(zero["contributions"][B]["gp_seconds"], "0")
        for stamp, status, subtotal in ((9, "missing_72_3", "800"), (12, "missing_70_1", "0")):
            evidence = hour(scope, stamp)
            observed = evidence["observations"][bid]
            self.assertEqual(evidence["lpars"][B]["status"], status)
            self.assertEqual((observed["known_subtotal_gp_seconds"], observed["measured_lpars"]), (subtotal, 1))
            self.assertNotIn(B, observed["contributions"])
        self.assertEqual(hour(scope, 9)["lpars"][B]["matched_intervals"], 3)
        alternative = workload_id(scope, policy="ALT")
        self.assertNotIn(alternative, aligned["observations"])
        self.assertNotIn(B, hour(scope, 11)["observations"][bid]["contributions"])
        self.assertEqual(hour(scope, 11)["lpars"][B]["status"], "measured")
        self.assertEqual(hour(scope, 11)["observations"][alternative]["measured_lpars"], 1)
        self.assertIsNone(hour(scope, 13)["observations"][bid]["contributions"][B])

    def test_site_roster_never_imports_a_missing_member_from_other_cpc(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            capture, model, mapping = write(root)
            spec = json.loads(model.read_text())
            spec["cpcs"] = {CPC: [A, B, "NOINPUT"], "OTHER": [B]}
            model.write_text(json.dumps(spec))
            with archived(root, capture, model, mapping) as z:
                first, second = json.loads(z.read("workload-rollup.json"))["cpcs"]
        self.assertEqual(first["expected_lpars"], [A, B, "NOINPUT"])
        aligned = hour(first, 8)
        self.assertEqual(aligned["lpars"]["NOINPUT"]["status"], "missing_70_1")
        self.assertEqual(aligned["observations"][workload_id(first)]["measured_lpars"], 2)
        self.assertEqual(second["expected_lpars"], [B])
        self.assertEqual(hour(second, 8)["lpars"][B]["status"], "missing_70_1")
        self.assertEqual(second["workloads"], [])

    def test_writer_clock_and_sysplex_are_not_inferred_from_names(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            capture, model, _ = write(root)
            moved = root / "shifted.rdw"
            with capture.open("rb") as original, moved.open("wb") as target:
                for record in iter_records(original):
                    if record[5] in (70, 72) and record[14:18] == "DM02".encode("cp037"):
                        record = bytearray(record)
                        product = struct.unpack_from(">I", record, 28)[0]
                        # Both writers' local stamps are unchanged. The second writer
                        # belongs to a different sysplex and is one UTC hour earlier.
                        struct.pack_into(">q", record, product+60, 3 * 3600 * 4096000000)
                        record[product+88:product+96] = "PLEX2   ".encode("cp037")
                    target.write(record)
            with archived(root, moved, model) as z:
                [scope] = json.loads(z.read("workload-rollup.json"))["cpcs"]
        aid, bid = workload_id(scope), workload_id(scope, sysplex="PLEX2")
        same_utc = hour(scope, 7)
        self.assertEqual(same_utc["lpars"][A]["hour_local"], "2025-01-10T09:00:00")
        self.assertEqual(same_utc["lpars"][B]["hour_local"], "2025-01-10T10:00:00")
        self.assertEqual(same_utc["observations"][aid]["known_subtotal_gp_seconds"], "0")
        self.assertEqual(same_utc["observations"][bid]["known_subtotal_gp_seconds"], "100")
        self.assertNotIn(bid, hour(scope, 8)["observations"])  # B's next hour has missing 72-3.
        self.assertEqual(hour(scope, 8)["observations"][aid]["known_subtotal_gp_seconds"], "800")
