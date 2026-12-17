"""One-time Studio runs use the History transport and the selected code page."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import gzip
import unittest
from zipfile import ZipFile

import native_engine
import smf70
import smf_encoding
from test_terse_smf import _file

EXAMPLES = Path(__file__).parent / "examples"
RDW = (EXAMPLES / "synthetic70.rdw").read_bytes()
RECORDS = list(smf70.iter_records(BytesIO(RDW)))
MODEL = (EXAMPLES / "raw-model.json").read_bytes()
MAPPING = (EXAMPLES / "synthetic70-map.csv").read_bytes()


class NativeIntakeTests(unittest.TestCase):
    def invoke(self, captures, *, encoding="auto", framing="auto", controls=(), **mode):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        paths, files = [], []
        for key, name, data in [("smf", name, data) for name, data in captures] + list(controls):
            path = root / f"input-{len(files)}"
            path.write_bytes(data)
            files.append(dict(key=key, name=name, size=len(data)))
            paths.append(path)
        return native_engine.run(dict(files=files, intake=dict(encoding=encoding, framing=framing),
                                      **mode), paths, root)

    def test_proposal_and_recovery(self):
        first, second = RECORDS[:2]
        packed = _file(2, [*(b + 1 for b in first[4:]), 257])
        captures = [("pack", packed), ("1.raw", second[4:]),
                    ("1.normalized.sha256", sha256(second).hexdigest().encode()),
                    ("1.lengths", str(len(second)).encode())]
        metadata, path = self.invoke(captures, proposal=True, encoding="cp500")
        self.assertEqual(path.read_bytes(), first + second)
        self.assertEqual(metadata["characters"][0x4a], "[")
        self.assertEqual(smf_encoding.decode(b"\x4a"), "¢")
        with self.assertRaises(ValueError):
            self.invoke(captures, proposal=True, framing="rdw")
        with self.assertRaises(ValueError):
            self.invoke([("broken", gzip.compress(RDW)[:-1])], proposal=True)

    def test_validation_and_model(self):
        # CP500 encodes [ as a byte that CP037 would decode as ¢.
        raw = RDW.replace("DM01".encode("cp037"), "[M01".encode("cp500"))
        mapped = MAPPING.replace(b"DM01", b"[M01")
        controls = [("model", "model", MODEL), ("mapping", "mapping", mapped)]
        data = BytesIO()
        with ZipFile(data, "w") as z:
            z.writestr("samples", raw)
        for capture in (gzip.compress(raw), data.getvalue()):
            args = dict(encoding="cp500", controls=controls)
            result, archive = self.invoke([("samples", capture)], bindTrace=True, **args)
            self.assertNotIn("trace", result)
            self.assertTrue(archive.is_file())
            self.assertEqual(result["counts"]["intervals"], len(RECORDS))
            validation, _ = self.invoke([("samples", capture)], validate=True, **args)
            self.assertEqual(validation["report"]["metrics"]["intervals"], len(RECORDS))
        self.assertEqual(smf_encoding.decode(b"\x4a"), "¢")
