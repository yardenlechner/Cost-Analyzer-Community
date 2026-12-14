import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from test_smf30 import fixture
from test_smf72 import synthetic72

EX = Path(__file__).parent/"examples"

class PipelineTests(unittest.TestCase):
    def test_mixed_stream_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            work=Path(d)
            mixed=work/"mixed.rdw"
            mixed.write_bytes((EX/"synthetic70.rdw").read_bytes()+fixture()+synthetic72()+(EX/"synthetic89.rdw").read_bytes())
            output=work/"report.zip"
            counts=build([mixed],output,EX/"raw-model.json",EX/"synthetic70-map.csv")
            self.assertEqual([counts[k] for k in ("intervals","jobs","workloads","registrations")],[48,1,2,3])
            with ZipFile(output) as archive:
                data=json.loads(archive.read("capacity.json"))
                self.assertEqual([p["peak_msu"] for p in data["peaks"]],["155","107"])
                self.assertIn(b"CPC-A",archive.read("summary.html"))
            before=output.read_bytes()
            mixed.write_bytes(mixed.read_bytes()+b"\x01")
            with self.assertRaises(ValueError):
                build([mixed],output,EX/"raw-model.json",EX/"synthetic70-map.csv")
            self.assertEqual(output.read_bytes(),before)
