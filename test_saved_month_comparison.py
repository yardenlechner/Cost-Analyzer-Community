"""Catalog CLI, saved evidence, and integrity checks for local month comparison."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from examples.make_monthly_peak_contributors_demo import PRODUCT, SWITCH, write_inputs
from saved_month_comparison import write_comparison
import saved_month_comparison_view
from smf70 import iter_records

ROOT = Path(__file__).resolve().parent
MODEL = "client-A <private scope>"
JAN, FEB = "2024-01", "2024-02"
PRIVATE_REMARK = "UNPUBLISHED-CURRENCY-DONT-EXPORT"
PAYLOAD = re.compile(r'<script id="saved-comparison-data" type="application/json">(.*?)</script>', re.DOTALL)


def catalog(db, *args):
    return subprocess.run([sys.executable, "-B", str(ROOT / "model_catalog.py"), "--db", str(db),
                           *map(str, args)], capture_output=True, text=True, cwd=ROOT)


def require(result):
    if result.returncode:
        raise AssertionError(result.stderr.strip())
    return result.stdout.strip()


def publish(db, month, inputs, *, model=None, name=MODEL, opts=()):
    binary, config, sids, activity = inputs
    return require(catalog(db, "build", name, month, binary, "--model", model or config, "--map", sids,
                           "--activity", activity, *opts))


def compare(db, output, *months, name=MODEL):
    flags = [value for month in months for value in ("--month", month)]
    return require(catalog(db, "compare", name, output, *flags))


def payload(output):
    return json.loads(PAYLOAD.search(output.read_text()).group(1))


def row(month, cpc, product):
    return next(item for item in month["rows"] if (item["cpc"], item["product"]) == (cpc, product))


def backup(source, destination):
    with sqlite3.connect(source) as db, sqlite3.connect(destination) as copy:
        db.backup(copy)
    return destination


def settings(config, name, **options):
    raw = json.loads(config.read_text())
    raw.update(options)
    out = config.with_name(name)
    out.write_text(json.dumps(raw), encoding="utf-8")
    return out


def move_partition(inputs, binary):
    source, model, mapping, activity = inputs
    with source.open("rb") as stream, binary.open("wb") as out:
        for raw in iter_records(stream):
            if raw[14:18].decode("cp037") == "A001":
                record = bytearray(raw)
                product = struct.unpack_from(">I", record, 28)[0]
                partition = struct.unpack_from(">I", record, 60)[0]
                record[product+50] = record[partition+8] = 4
                raw = record
            out.write(raw)
    return binary, model, mapping, activity


def prepare_browser_cases(root):
    """Generate genuine catalog publications and compact HTML for browser acceptance."""
    inputs = write_inputs(root / "source")
    _, config, _, _ = inputs
    db = root / "baseline.sqlite"
    publish(db, JAN, inputs)
    publish(db, FEB, inputs)
    compare(db, root / "compatible.html")

    copy = backup(db, root / "excluded.sqlite")
    rules = [dict(cpc="CPC-A", lpars=["SPARE"], products=[PRODUCT], start=start, resume=resume)
             for start, resume in [("2024-02-01T22:00:00", "2024-02-01T23:00:00"),
                                   ("2024-03-01T23:00:00", "2024-03-02T00:00:00")]]
    excluded = settings(config, "excluded.json", exclude89=rules)
    for month in (JAN, FEB):
        publish(copy, month, inputs, model=excluded)
    compare(copy, root / "excluded.html")

    cases = (("missing", "gap"), ("dst", "clock"), ("identity", "machine"))
    for name, variant in cases:
        copy = backup(db, root / f"{name}.sqlite")
        publish(copy, FEB, write_inputs(root / name, variant=variant))
        compare(copy, root / f"{name}.html")

    copy = backup(db, root / "calendar.sqlite")
    publish(copy, FEB, inputs, model=settings(config, "calendar.json", usage_period="calendar"))
    compare(copy, root / "calendar.html")

    copy = backup(db, root / "offset.sqlite")
    binary, config, mapping, activity = inputs
    offset_input = root / "offset-capture.rdw"
    with binary.open("rb") as source, offset_input.open("wb") as destination:
        for raw in iter_records(source):
            record = bytearray(raw)
            product = struct.unpack_from(">I", record, 28)[0]
            struct.pack_into(">q", record, product+60, 3600*1_000_000*4096)
            destination.write(record)
    publish(copy, FEB, (offset_input, config, mapping, activity))
    compare(copy, root / "offset.html")

    slot_db = root / "slot.sqlite"
    feb_start = "2024-02-02T00:00:00"
    publish(slot_db, JAN, inputs, model=settings(config, "jan-only.json", end=feb_start), opts=("--monthly-evidence-readiness",))
    moved = move_partition(inputs, root / "slot-moved.rdw")
    publish(slot_db, FEB, moved, model=settings(config, "feb-only.json", start=feb_start), opts=("--monthly-evidence-readiness",))
    compare(slot_db, root / "slot.html")


class SavedComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.inputs = write_inputs(cls.root)
        cls.db = cls.root / "catalog.sqlite"
        _, config, _, _ = cls.inputs
        model = json.loads(config.read_text())
        model["currency"] = PRIVATE_REMARK
        model["products"][PRODUCT]["flat_if_active"] = "999991.234567"
        priced = settings(config, "priced.json", **model)
        cls.digests = [publish(cls.db, month, cls.inputs, model=priced, opts=("--show-prices",)) for month in (JAN,FEB)]

    def test_archive_projection_and_usage_boundaries_only(self):
        out = self.root / "comparison.html"
        self.assertEqual(compare(self.db, out, FEB, JAN), "2")
        raw = out.read_text()
        self.assertNotIn(PRIVATE_REMARK, raw)
        self.assertNotIn("999991.234567", raw)
        self.assertNotIn("logical_rdw_sha256", raw)
        self.assertNotIn("3931-02-0000000000000001", raw)
        self.assertNotIn(str(self.root), raw)
        self.assertNotIn(MODEL, raw)  # Angle brackets are escaped in the embedded JSON.
        self.assertEqual(payload(out)["model"], MODEL)
        jan, feb = payload(out)["months"]
        self.assertEqual([m["digest"] for m in (jan, feb)], self.digests)
        self.assertEqual((jan["period_start"], jan["period_end_exclusive"], jan["billing"]),
                         ("2024-01-02T00:00:00", "2024-02-02T00:00:00", "2024-04"))
        self.assertEqual((feb["period_start"], feb["period_end_exclusive"], feb["billing"]),
                         ("2024-02-02T00:00:00", "2024-03-02T00:00:00", "2024-05"))
        for product in (None, PRODUCT):
            first, second = [row(month,"CPC-A",product) for month in (jan,feb)]
            self.assertEqual((first["coverage"]["observed"], second["coverage"]["observed"]), (744,696))
            self.assertEqual(first["levels"][0], ["100.0", ["2024-02-01T22:00:00","2024-02-01T23:00:00"]])
            self.assertEqual(second["levels"][0], ["120", ["2024-02-02T00:00:00","2024-03-01T23:00:00"]])
            self.assertEqual(first["cohort"], second["cohort"])
            for period in (first, second):
                self.assertEqual(sorted(period["contributors"]), period["levels"][0][1])
            self.assertEqual(first["contributors"]["2024-02-01T22:00:00"],
                             dict(values={"ALPHA":"70.5","BETA":"29.5","SPARE":"0"}, withheld=[], reconciled=True))
        self.assertNotEqual(row(jan,"CPC-A",SWITCH)["cohort"], row(feb,"CPC-A",SWITCH)["cohort"])
        self.assertEqual(jan["cpcs"]["CPC-A"]["identity"], feb["cpcs"]["CPC-A"]["identity"])
        self.assertIsInstance(jan["cpcs"]["CPC-A"]["identity"]["binding"], int)
        self.assertEqual(feb["cpcs"]["CPC-A"]["clock"], {"status":"corroborated","offset":"UTC+02:00"})

    def test_individually_saved_native_evidence_and_legacy_archives(self):
        archive = self.root / "individual.sqlite"
        _, config, _, _ = self.inputs
        start_feb = "2024-02-02T00:00:00"
        january = settings(config, "january.json", end=start_feb)
        february = settings(config, "february.json", start=start_feb)
        publish(archive, JAN, self.inputs, model=january, opts=("--monthly-evidence-readiness",))
        publish(archive, FEB, self.inputs, model=february, opts=("--monthly-evidence-readiness",))
        out = self.root / "individual.html"
        compare(archive, out)
        jan, feb = payload(out)["months"]
        for period in (jan, feb):
            self.assertEqual(period["cpcs"]["CPC-A"]["identity"]["status"], "corroborated")
            self.assertEqual(period["cpcs"]["CPC-A"]["clock"]["offset"], "UTC+02:00")
        self.assertEqual(jan["cpcs"]["CPC-A"]["identity"]["slots"], feb["cpcs"]["CPC-A"]["identity"]["slots"])
        altered = move_partition(self.inputs, self.root / "new-slot.rdw")
        publish(archive, FEB, altered, model=february, opts=("--monthly-evidence-readiness",))
        compare(archive, out)
        jan, feb = payload(out)["months"]
        self.assertEqual(jan["cpcs"]["CPC-A"]["identity"]["binding"], feb["cpcs"]["CPC-A"]["identity"]["binding"])
        self.assertNotEqual(jan["cpcs"]["CPC-A"]["identity"]["slots"], feb["cpcs"]["CPC-A"]["identity"]["slots"])
        publish(archive, JAN, self.inputs, model=january)
        compare(archive, out)
        jan, feb = payload(out)["months"]
        self.assertEqual(jan["cpcs"]["CPC-A"]["identity"]["status"], "unverified")
        self.assertEqual(jan["cpcs"]["CPC-A"]["clock"]["status"], "corroborated")
        self.assertEqual(row(jan,"CPC-A",PRODUCT)["levels"][0][0], "100.0")

    def test_corrupt_and_inconsistent_archives_preserve_previous_result(self):
        output = self.root / "sentinel.html"
        output.write_text("keep previous comparison")
        for kind, expected in (("fingerprint", "archive fingerprint mismatch"), ("metadata", "saved input digests differ"),
                               ("month", "usage key is absent"), ("summary", "summary peaks differ"),
                               ("swap", "measurement differs from hourly writer evidence"),
                               ("activity", "activity differs from hourly writer evidence")):
            with self.subTest(kind=kind):
                db = backup(self.db, self.root / f"broken-{kind}.sqlite")
                with sqlite3.connect(db) as conn:
                    if kind == "fingerprint":
                        conn.execute("UPDATE archives SET payload=? WHERE digest=?", (b"broken ZIP", self.digests[0]))
                    elif kind == "metadata":
                        conn.execute("UPDATE archives SET inputs='{}' WHERE digest=?", (self.digests[0],))
                    elif kind == "month":
                        conn.execute("UPDATE reports SET month='2023-12' WHERE model=? AND month=?", (MODEL,JAN))
                    else:
                        blob, evidence = conn.execute("SELECT payload,inputs FROM archives WHERE digest=?", (self.digests[0],)).fetchone()
                        changed = BytesIO()
                        with ZipFile(BytesIO(blob)) as source, ZipFile(changed, "w", ZIP_DEFLATED) as rebuilt:
                            for name in source.namelist():
                                data = source.read(name)
                                if name == "capacity.json" and kind in ("swap", "activity"):
                                    capacity = json.loads(data)
                                    point = next(item for item in capacity["hours"] if item["cpc"] == "CPC-A"
                                                 and item["hour"] == "2024-02-01T22:00:00")
                                    if kind == "swap":
                                        point["lpar_means"].update(ALPHA="69.5", BETA="30.5")
                                    else:
                                        point["active_product_lpars"][SWITCH].append("SPARE")
                                    data = json.dumps(capacity).encode()
                                if name == "summary.html" and kind == "summary":
                                    data = re.sub(rb'"levels":\[\["100\.0"', b'"levels":[["101.0"', data, count=1)
                                rebuilt.writestr(name, data)
                        value = changed.getvalue()
                        digest = sha256(value).hexdigest()
                        conn.execute("INSERT INTO archives VALUES(?,?,?)", (digest, value, evidence))
                        conn.execute("UPDATE reports SET digest=? WHERE model=? AND month=?", (digest,MODEL,JAN))
                result = catalog(db, "compare", MODEL, output)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(expected, result.stderr)
                self.assertEqual(output.read_text(), "keep previous comparison")
        result = catalog(self.db, "compare", MODEL, self.db)
        self.assertIn("output collides with catalog", result.stderr)

    def test_catalog_change_while_rendering_leaves_previous_comparison(self):
        database = backup(self.db, self.root / "racing.sqlite")
        output = self.root / "racing.html"
        output.write_text("previous data")
        real_render = saved_month_comparison_view.render

        def invalidate(model, months):
            with sqlite3.connect(database) as writer:
                writer.execute("DELETE FROM reports WHERE model=? AND month=?", (MODEL,FEB))
            return real_render(model, months)

        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as conn, \
             patch.object(saved_month_comparison_view, "render", side_effect=invalidate):
            with self.assertRaisesRegex(ValueError, "catalog publication changed"):
                write_comparison(conn, MODEL, [], output)
        self.assertEqual(output.read_text(), "previous data")

    def test_restored_catalog_publications_reappear_with_complete_saved_evidence(self):
        from examples.make_late_input_demo import OMITTED_END, OMITTED_START, write

        directory = self.root / "recovery"
        directory.mkdir()
        _, partial, late, model, mapping, activity = write(directory)
        db = directory / "catalog.sqlite"
        output = directory / "comparison.html"
        for month in (JAN, FEB):
            publish(db, month, (partial, model, mapping, activity), name="site")
        compare(db, output, name="site")
        before = payload(output)["months"]
        self.assertEqual([row(period,"CPC-A",PRODUCT)["coverage"]["missing_capacity"] for period in before], [12,12])
        plan = directory / "recovery-plan.json"
        require(catalog(db, "late-inputs", "plan", "--start", OMITTED_START.isoformat(),
                        "--end", OMITTED_END.isoformat(), "site", plan, "--", "--model", model,
                        "--map", mapping, "--activity", activity, partial, late))
        changed = json.loads(require(catalog(db, "late-inputs", "publish", plan)))
        self.assertEqual(changed["status"], "ok")
        compare(db, output, name="site")
        after = payload(output)["months"]
        self.assertEqual([period["digest"] for period in after], [changed["published"][month] for month in (JAN,FEB)])
        self.assertEqual([row(period,"CPC-A",PRODUCT)["coverage"]["observed"] for period in after], [744,696])
        self.assertEqual([row(period,"CPC-A",PRODUCT)["levels"][0][0] for period in after], ["100.0","120"])
        self.assertEqual(after[0]["cpcs"]["CPC-A"]["identity"], after[1]["cpcs"]["CPC-A"]["identity"])
        self.assertNotIn(str(plan), output.read_text())
