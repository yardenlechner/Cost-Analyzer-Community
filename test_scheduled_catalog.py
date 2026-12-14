"""Acceptance through the real schedule, builder, SQLite catalog, and ZIP export CLI."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
RECIPE = EXAMPLES / "scheduled-model-build.json"
FIRST = "2025-02-02T01:00:00+00:00"
SECOND = "2025-02-03T01:00:00+00:00"
THIRD = "2025-02-04T01:00:00+00:00"


class Workspace:
    def __init__(self, path):
        self.root = path
        self.db = path/'catalog.sqlite'
        self.source = path/'site input'
        self.work = path/'unrelated cwd'
        for folder in (self.source,self.work):
            folder.mkdir()
        for name in ('synthetic70.rdw','evidence89.rdw','evidence-model.json','synthetic70-map.csv'):
            shutil.copyfile(EXAMPLES/name,self.source/name)
        self.recipe = self.source/RECIPE.name
        shutil.copyfile(RECIPE,self.recipe)

    def cmd(self, *args, db=None):
        return [sys.executable,str(ROOT/'model_catalog.py'),'--db',str(db or self.db),*(str(arg) for arg in args)]

    def invoke(self, *args, code=0, db=None, cwd=None):
        reply = subprocess.run(self.cmd(*args,db=db), cwd=cwd or self.work, text=True, capture_output=True, timeout=10)
        if reply.returncode != code:
            raise AssertionError((reply.args,reply.returncode,reply.stdout,reply.stderr))
        return reply

    def json(self, *args, **kwargs):
        return [json.loads(line) for line in self.invoke(*args,**kwargs).stdout.splitlines()]

    def sched(self,*args,**kwargs):
        return self.json('schedule',*args,**kwargs)

    def export(self, name='latest.zip'):
        archive = self.root/name
        result = self.invoke('export','demo','2025-01',archive)
        saved = archive.read_bytes()
        self_checksum = sha256(saved).hexdigest()
        if self_checksum != result.stdout.strip():
            raise AssertionError('exported archive does not match catalog SHA-256')
        return saved,self_checksum

    def edit(self, **changes):
        settings = json.loads(self.recipe.read_text())
        settings.update(changes)
        self.recipe.write_text(json.dumps(settings))


class ScheduledCatalogTests(unittest.TestCase):
    def test_two_occurrences_failure_resume_safe_retry_export_and_audit(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            [created] = ws.sched('add',ws.recipe)
            self.assertEqual(created['cwd'],str(ws.source))
            self.assertEqual(created['builder_args'],json.loads(RECIPE.read_text())['builder_args'])
            self.assertEqual((created['next_due'],created['month'],created['every_minutes']),(FIRST,'2025-01',1440))
            self.assertEqual(ws.sched('list'),[created])
            self.assertEqual(ws.sched('run-due','--at','2025-02-02T00:59:59.999999Z'),[])
            [one] = ws.sched('run-due','--at','2025-02-01T20:00:00-05:00')
            [two] = ws.sched('run-due','--at',SECOND)
            self.assertEqual([(r['due'],r['status'],r['attempt'],r['month']) for r in (one,two)],
                             [(FIRST,'ok',1,'2025-01'),(SECOND,'ok',1,'2025-01')])
            self.assertNotEqual(one['catalog_run'],two['catalog_run'])
            self.assertEqual(ws.sched('run-due','--at','2025-02-03T01:00:00Z'),[])
            before, digest = ws.export()
            self.assertEqual(digest,two['detail'])
            with ZipFile(ws.root/'latest.zip') as archive:
                inputs = json.loads(archive.read('input-digests.json'))
                expected = sha256((EXAMPLES/'synthetic70.rdw').read_bytes() + (EXAMPLES/'evidence89.rdw').read_bytes()).hexdigest()
                self.assertEqual(inputs['logical_rdw_sha256'],expected)
                self.assertIn('summary.html',archive.namelist())
                result = json.loads(archive.read('capacity.json'))
                product = next(p for p in result['peaks'] if p['cpc'] == 'CPC-A' and p['product'] == 'DEMO-REGISTERED')
                self.assertEqual(product['peak_msu'],'155')
            # Missing real builder input. Failed staging must not change the last available archive.
            (ws.source/'synthetic70.rdw').unlink()
            [failed] = ws.sched('run-due','--at',THIRD,code=1)
            self.assertEqual((failed['status'],failed['due'],failed['attempt']),('failed',THIRD,1))
            self.assertIn('synthetic70.rdw',failed['detail'])
            self.assertEqual(ws.export('after-failure.zip'),(before,digest))
            self.assertEqual(ws.sched('run-due','--at',THIRD),[])
            # Pause does not reset the cursor and cannot launch an explicit failed retry.
            self.assertFalse(ws.sched('pause','daily-demo')[0]['enabled'])
            self.assertEqual(ws.sched('run-due','--at','2025-02-05T02:00:00Z'),[])
            self.assertIn('resume the schedule',ws.invoke('schedule','retry','daily-demo',THIRD,'--at',THIRD,code=1).stderr)
            self.assertTrue(ws.sched('resume','daily-demo')[0]['enabled'])
            shutil.copyfile(EXAMPLES/'synthetic70.rdw',ws.source/'synthetic70.rdw')
            [retried] = ws.sched('retry','daily-demo','2025-02-03T20:00:00-05:00','--at',THIRD)
            self.assertEqual((retried['status'],retried['due'],retried['attempt']),('ok',THIRD,2))
            self.assertEqual(ws.sched('retry','daily-demo',THIRD,'--at',THIRD)[0]['status'],'already_ok')
            [published] = ws.json('list')
            self.assertEqual(published['digest'],retried['detail'])
            self.assertEqual(ws.export('recovered.zip')[1],retried['detail'])
            history = ws.sched('history','daily-demo')
            self.assertEqual([r['status'] for r in history],['ok','ok','failed','ok'])
            self.assertEqual([r['catalog_run'] for r in history],[r['id'] for r in ws.json('history')])
            self.assertTrue(all(r['finished_at'] and r['evaluated_at'] for r in history))
            self.assertEqual(ws.sched('list')[0]['next_due'],'2025-02-05T01:00:00+00:00')

    def test_latest_only_catchup_and_no_stale_retry_or_backward_clock(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            (ws.source/'evidence89.rdw').unlink()
            [first] = ws.sched('run-due','--at',FIRST,code=1)
            self.assertEqual(first['status'],'failed')
            shutil.copyfile(EXAMPLES/'evidence89.rdw',ws.source/'evidence89.rdw')
            [catchup] = ws.sched('run-due','--at','2025-02-06T02:00:00Z')
            self.assertEqual((catchup['due'],catchup['coalesced'],catchup['status']),
                             ('2025-02-06T01:00:00+00:00',3,'ok'))
            self.assertEqual(ws.sched('run-due','--at','2025-02-06T02:00:00Z'),[])
            self.assertEqual(ws.sched('run-due','--at',SECOND),[])
            result = ws.sched('retry','daily-demo',FIRST,'--at','2025-02-06T02:00:00Z')
            self.assertEqual(result[0]['status'],'superseded')
            self.assertEqual([r['due'] for r in ws.sched('history')],[FIRST,catchup['due']])
            self.assertEqual(ws.export()[1],catchup['detail'])

    def test_real_clock_tick_and_input_validation(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            for field,error in [({'first_due':'2025-02-02T01:00:00'},'explicit UTC offset'),
                                ({'first_due':'2025-02-02T01:00:30Z'},'whole UTC minute'),
                                ({'every_minutes':True},'every_minutes'),({'every_minutes':0},'every_minutes'),
                                ({'month':'2025-13'},'month'),({'builder_args':['--out=shadow.zip']},'manages builder --out')]:
                ws.recipe.write_bytes(RECIPE.read_bytes())
                ws.edit(**field)
                self.assertIn(error,ws.invoke('schedule','add',ws.recipe,code=1).stderr)
            ws.recipe.write_bytes(RECIPE.read_bytes())
            now = datetime.now(timezone.utc).replace(second=0,microsecond=0)
            ws.edit(first_due=now.isoformat(),every_minutes=60)
            ws.sched('add',ws.recipe)
            [actual] = ws.sched('run-due')
            self.assertEqual((actual['status'],actual['due']),('ok',now.isoformat()))
            self.assertIn('already exists',ws.invoke('schedule','add',ws.recipe,code=1).stderr)
            ws.edit(job='replacement')
            self.assertIn('another enabled schedule',ws.invoke('schedule','add',ws.recipe,code=1).stderr)
            ws.sched('pause','daily-demo')
            ws.sched('add',ws.recipe)
            self.assertIn('another enabled schedule',ws.invoke('schedule','resume','daily-demo',code=1).stderr)

    def test_publish_rolls_back_when_attempt_completion_cannot_commit(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            ws.sched('run-due','--at',FIRST)
            baseline = ws.export()
            # Fail the final attempt update, after the normal catalog attempted to publish in the same transaction.
            with sqlite3.connect(ws.db) as db:
                db.executescript("""CREATE TRIGGER stop_commit BEFORE UPDATE OF status ON schedule_attempts
                                  WHEN NEW.status='ok' BEGIN SELECT RAISE(ABORT,'test commit interrupted'); END;""")
            self.assertIn('test commit interrupted',ws.invoke('schedule','run-due','--at',SECOND,code=1).stderr)
            self.assertEqual(ws.export('after-abort.zip'),baseline)
            self.assertEqual([row['status'] for row in ws.sched('history')],['ok','running'])
            self.assertEqual([row['status'] for row in ws.json('history')],['ok'])
            with sqlite3.connect(ws.db) as db:
                db.execute('DROP TRIGGER stop_commit')
            self.assertEqual(ws.sched('run-due','--at',SECOND),[])
            [old] = ws.sched('history')[1:]
            self.assertEqual(old['status'],'interrupted')
            self.assertEqual(ws.sched('retry','daily-demo',SECOND,'--at',SECOND)[0]['status'],'ok')
            self.assertEqual([row['status'] for row in ws.sched('history')],['ok','interrupted','ok'])

    @unittest.skipUnless(hasattr(os,'mkfifo') and hasattr(os,'killpg'),'requires POSIX FIFO and process groups')
    def test_overlapping_process_and_abandoned_worker_on_same_catalog(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            ws.sched('run-due','--at',FIRST)
            published = ws.export()
            fifo = ws.source/'synthetic70.rdw'
            fifo.unlink()
            os.mkfifo(fifo)
            job = subprocess.Popen(ws.cmd('schedule','run-due','--at',SECOND),cwd=ws.work,
                                   start_new_session=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                deadline = time.monotonic()+10
                while time.monotonic() < deadline and job.poll() is None:
                    rows = ws.sched('history')
                    if len(rows) == 2 and rows[-1]['status'] == 'running':
                        break
                    time.sleep(.01)
                else:
                    self.fail('in-flight attempt was not persisted by the real worker')
                # Same path and a symlink alias must lock the same local catalog worker.
                alias = ws.root/'alias.sqlite'
                alias.symlink_to(ws.db)
                self.assertEqual(ws.sched('run-due','--at',SECOND,db=alias),[{'status':'busy'}])
                self.assertEqual(ws.sched('retry','daily-demo',SECOND,'--at',SECOND),[{'status':'busy'}])
                self.assertEqual(ws.export('while-running.zip'),published)
                self.assertEqual(len(ws.sched('history')),2)
            finally:
                if job.poll() is None:
                    os.killpg(job.pid,signal.SIGKILL)
                job.communicate(timeout=10)
            self.assertEqual(ws.sched('run-due','--at',SECOND),[])
            self.assertEqual(ws.export('after-interruption.zip'),published)
            [old] = ws.sched('history')[1:]
            self.assertEqual((old['due'],old['status'],old['attempt']),(SECOND,'interrupted',1))
            self.assertIn('interrupted',old['detail'])
            fifo.unlink()
            shutil.copyfile(EXAMPLES/'synthetic70.rdw',fifo)
            [recovered] = ws.sched('retry','daily-demo',SECOND,'--at',SECOND)
            self.assertEqual((recovered['status'],recovered['attempt']),('ok',2))
            self.assertEqual([row['status'] for row in ws.json('history')],['ok','failed','ok'])
