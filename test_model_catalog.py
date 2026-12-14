import json
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from model_catalog import export, initialize, rebuild

EX = Path(__file__).parent / "examples"


class CatalogTests(unittest.TestCase):
    def test_retry_and_failed_rebuild_keep_last_good_month(self):
        with TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as db:
            initialize(db)
            args = [str(EX/"synthetic70.rdw"),str(EX/"evidence89.rdw"),"--model",str(EX/"evidence-model.json"),
                    "--map",str(EX/"synthetic70-map.csv")]
            rebuild(db,"base","2025-01",args)
            latest = rebuild(db,"base","2025-01",args)
            with self.assertRaisesRegex(ValueError,"outside"):
                rebuild(db,"base","2025-02",args)
            with self.assertRaisesRegex(ValueError,"No such file"):
                rebuild(db,"base","2025-01",["missing.rdw",*args[1:]])
            dest = Path(tmp)/"export.zip"
            self.assertEqual(export(db,"base","2025-01",dest),latest)
            self.assertEqual(sha256(dest.read_bytes()).hexdigest(),latest)
            with ZipFile(dest) as z:
                digests=json.loads(z.read("input-digests.json"))
                h=sha256((EX/"synthetic70.rdw").read_bytes()+(EX/"evidence89.rdw").read_bytes()).hexdigest()
                self.assertEqual(digests["logical_rdw_sha256"],h)
                self.assertEqual(digests["map_sha256"],sha256((EX/"synthetic70-map.csv").read_bytes()).hexdigest())
            self.assertEqual(db.execute("SELECT count(*) FROM reports").fetchone()[0],1)
            self.assertEqual([r[0] for r in db.execute("SELECT status FROM runs ORDER BY id")],
                             ["ok","ok","failed","failed"])
