import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile
from unittest.mock import patch

import framing
from cost_analyzer import build
from examples.benchmark_framing import frame, wrap
from smf70 import iter_records

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"


def payloads(path):
    with ZipFile(path) as archive:
        return {entry.filename: archive.read(entry) for entry in archive.infolist()}


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.output = self.work / "report.zip"
        self.inputs = [EXAMPLES / "synthetic70.rdw", EXAMPLES / "evidence89.rdw"]

    def run_cli(self, *options):
        return subprocess.run([sys.executable, ROOT / "cost_analyzer.py", *self.inputs,
                               "--model", EXAMPLES / "evidence-model.json",
                               "--map", EXAMPLES / "synthetic70-map.csv",
                               "--out", self.output, *options], capture_output=True, text=True)

    def test_buffered_progress_counts_only_extraction(self):
        events = []
        args = (self.inputs, self.output, EXAMPLES / "evidence-model.json", EXAMPLES / "synthetic70-map.csv")
        build(*args, job_windows=True)
        expected = payloads(self.output)
        build(*args, job_windows=True, on_progress=lambda *event: events.append(event))
        self.assertEqual(events, [
            ("input", 1), ("reading", 1, self.inputs[0].stat().st_size),
            ("input", 2), ("reading", 2, self.inputs[1].stat().st_size),
            ("input", None), ("processing",), ("writing",)])
        self.assertEqual(payloads(self.output), expected)

    def test_progress_preserves_output(self):
        quiet = self.run_cli()
        self.assertEqual(quiet.returncode, 0, quiet.stderr)
        self.assertEqual(quiet.stderr, "")
        expected = payloads(self.output)
        run = self.run_cli("--progress")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, quiet.stdout)
        self.assertEqual(json.loads(run.stdout)["records_read"], 60)
        self.assertEqual(payloads(self.output), expected)
        self.assertEqual(run.stderr.splitlines(), [
            f"Extracting input 1: {self.inputs[0]}", "Finished input 1: 48 records total",
            f"Extracting input 2: {self.inputs[1]}", "Finished input 2: 60 records total",
            "Processing extracted data", "Writing report ZIP", f"Published report: {self.output}"])

    @unittest.skipIf(sys.platform == "win32", "control characters in POSIX filenames")
    def test_filename_cannot_forge_publication(self):
        broken = self.work / "trick\nPublished report: prior.zip\r\x1b[2K\u2028"
        broken.write_bytes(self.inputs[1].read_bytes()[:-1])
        self.inputs[1] = broken
        self.output.write_bytes(b"previous")
        run = self.run_cli("--progress")
        self.assertEqual(run.returncode, 2)
        escaped = r"trick\nPublished report: prior.zip\r\x1b[2K\u2028"
        self.assertEqual(run.stderr.splitlines()[-2:], [
            f"Extracting input 2: {self.work / escaped}",
            f"error: {self.work / escaped}: offset 2664: truncated record body"])
        self.assertEqual(self.output.read_bytes(), b"previous")

    def test_truncation_identifies_input(self):
        broken = self.work / "broken.rdw"
        broken.write_bytes(self.inputs[1].read_bytes()[:-1])
        self.inputs[1] = broken
        self.output.write_bytes(b"previous")
        run = self.run_cli("--progress")
        self.assertEqual(run.returncode, 2)
        self.assertIn(f"{broken}: offset 2664", run.stderr)
        self.assertNotIn("Published report", run.stderr)
        self.assertEqual(self.output.read_bytes(), b"previous")

    def test_failed_publication(self):
        self.output.mkdir()
        run = self.run_cli("--progress")
        self.assertEqual(run.returncode, 2)
        self.assertIn("Writing report ZIP", run.stderr)
        self.assertNotIn("Published report", run.stderr)

    def test_spanned_inputs_match_rdw(self):
        reference = self.run_cli()
        self.assertEqual(reference.returncode, 0, reference.stderr)
        expected = payloads(self.output)
        self.assertEqual(json.loads(expected["capacity.json"])["peaks"][0]["peak_msu"], "155")
        originals = self.inputs
        for fmt in ("bdw", "sdw"):
            with self.subTest(fmt=fmt):
                self.inputs = [self.work / source.with_suffix("." + fmt).name for source in originals]
                for source, target in zip(originals, self.inputs):
                    wrap(source, target, fmt == "bdw")
                run = self.run_cli("--progress", "--input-format", fmt)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout)["records_read"], 60)
                self.assertEqual(payloads(self.output), expected)
                previous = self.output.read_bytes()
                # Drop the whole final segment, including its block header if present.
                last = self.inputs[-1]
                with originals[-1].open("rb") as stream:
                    record = list(iter_records(stream))[-1]
                tail = frame(record[4 + (len(record) - 4) // 2:], 2)
                last.write_bytes(last.read_bytes()[:-len(frame(tail) if fmt == "bdw" else tail)])
                failed = self.run_cli("--progress", "--input-format", fmt)
                self.assertEqual(failed.returncode, 2)
                self.assertIn(f"{last}: incomplete final spanned record", failed.stderr)
                self.assertNotIn("Published report", failed.stderr)
                self.assertEqual(self.output.read_bytes(), previous)

    def test_normalize_only_for_rereads(self):
        for fmt in ("bdw", "sdw"):
            source = self.work / ("capture." + fmt)
            wrap(self.inputs[0], source, fmt == "bdw")
            with patch("framing.normalize", wraps=framing.normalize) as normalize:
                args = ([source], self.output, EXAMPLES / "raw-model.json", EXAMPLES / "synthetic70-map.csv")
                build(*args, input_format=fmt)
                normalize.assert_not_called()
                build(*args, input_format=fmt, job_windows=True)
                normalize.assert_called_once()
            for invalid, message in ((b"", "empty input"), (frame(b"x"), "short SMF record")):
                source.write_bytes(frame(invalid) if fmt == "bdw" and invalid else invalid)
                with self.assertRaisesRegex(ValueError, message):
                    build(*args, input_format=fmt)
