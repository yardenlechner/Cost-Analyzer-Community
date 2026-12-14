"""Manual and scheduled catalog builds with immutable month-scoped reductions."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from zipfile import ZipFile

from examples.make_catalog_reduction_demo import BOUNDARY, write, write_reductions
from examples.make_usage_period_demo import END, MAP, START
from test_mvm_monthly import document

ROOT = Path(__file__).resolve().parent
ARTIFACT = 'catalog-reduction-input.json'
JAN, FEB = '2024-01', '2024-02'
DUE = '2025-02-02T01:00:00+00:00'
NEXT = '2025-02-03T01:00:00+00:00'


class Fixture:
    def __init__(self, root):
        self.root = root
        self.db = root/'catalog.sqlite'
        self.capture, self.config, self.jan, self.feb = write(root)

    def write_csv(self, name, start, end, quantity):
        return write_reductions(self.root/name,start,end,quantity)

    def command(self,*args):
        return [sys.executable,str(ROOT/'model_catalog.py'),'--db',str(self.db),*map(str,args)]

    def run(self,*args,code=0):
        result = subprocess.run(self.command(*args), cwd=self.root, text=True, capture_output=True, timeout=20)
        if result.returncode != code:
            raise AssertionError(result)
        return result

    def read(self,*args,**kwargs):
        return [json.loads(line) for line in self.run(*args,**kwargs).stdout.splitlines()]

    def attach(self, month, path, mode='bmc', model='demo'):
        return self.read('reduction','attach',model,month,path,'--usage-period',mode)[0]

    def args(self):
        return [*map(str,self.capture),'--model',str(self.config),'--map',str(MAP)]

    def build(self, month, *args, model='demo', code=0):
        return self.run('build',model,month,*self.args(),*args,code=code)

    def export(self, month, name, model='demo'):
        out = self.root/name
        result = self.run('export',model,month,out)
        self.assert_digest(out, result.stdout.strip())
        return out

    @staticmethod
    def assert_digest(path, digest):
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise AssertionError('catalog export digest mismatch')

    def schedule(self, name='daily', *, month=FEB, args=None):
        recipe = self.root/(name+'.json')
        recipe.write_text(json.dumps(dict(job=name, model='demo', month=month, first_due=DUE, every_minutes=1440,
                                          builder_args=self.args() if args is None else args)))
        return recipe


def get_peak(report, label, *, cpc='CPC-A', product=None):
    return next(row for month in report if month['usage']==label for row in month['rows']
                if (row['cpc'],row['product'])==(cpc,product))


class CatalogReductionTests(unittest.TestCase):
    def test_two_months_build_and_export_with_exact_association(self):
        with TemporaryDirectory() as scratch:
            f = Fixture(Path(scratch))
            original = {JAN:f.jan.read_bytes(), FEB:f.feb.read_bytes()}
            # Model and month are distinct keys. The first day belongs to January only in day-2 mode.
            jan, feb = f.attach(JAN,f.jan), f.attach(FEB,f.feb)
            self.assertEqual((jan['period_start'],jan['period_end_exclusive'],jan['row_count']),
                             ('2024-01-02T00:00:00','2024-02-02T00:00:00',12))
            self.assertEqual((feb['period_start'],feb['period_end_exclusive'],feb['row_count']),
                             ('2024-02-02T00:00:00','2024-03-02T00:00:00',6))
            self.assertEqual(f.read('reduction','list','--model','demo'),[jan,feb])
            self.assertEqual(f.read('reduction','list','--model','elsewhere'),[])
            copied = f.root/'copy.csv'
            copied.write_bytes(original[JAN])
            self.assertEqual(f.attach(JAN,copied),jan)
            # A path is not the attachment. Removing both source files cannot change the bytes used.
            f.jan.unlink()
            f.feb.write_bytes(b'not a csv')
            for label, info, gross, adjusted in ((JAN,jan,'250','240'),(FEB,feb,'200','180')):
                f.build(label)
                with ZipFile(f.export(label,label+'.zip')) as archive:
                    evidence = json.loads(archive.read(ARTIFACT))
                    self.assertEqual(evidence,info)
                    digest = sha256(original[label]).hexdigest()
                    self.assertEqual(evidence['sha256'],digest)
                    self.assertEqual(json.loads(archive.read('input-digests.json'))['credits_sha256'],digest)
                    _, data = document(archive)
                    row = get_peak(data['monthly'],label)
                    self.assertEqual((row['levels'][0][0],row['adjustment']['levels'][0][0]),(gross,adjusted))
                    self.assertNotEqual(info['month'], FEB if label==JAN else JAN)
            self.assertEqual([row['inputs']['catalog_reduction_input'] for row in f.read('list')],[jan,feb])
            with closing(sqlite3.connect(f.db)) as db:
                self.assertEqual(dict(db.execute('SELECT month,payload FROM catalog_reduction_inputs')),original)

    def test_invalid_scope_policy_conflict_and_ordinary_unbound_import(self):
        with TemporaryDirectory() as scratch:
            f = Fixture(Path(scratch))
            self.assertIn('outside calendar usage month 2024-01',f.run('reduction','attach','demo',JAN,f.jan,
                          '--usage-period','calendar',code=1).stderr)
            self.assertIn('outside bmc usage month 2024-02',f.run('reduction','attach','demo',FEB,f.jan,
                          '--usage-period','bmc',code=1).stderr)
            bad = f.root/'bad.csv'
            bad.write_text('user,job,mobile_cpu_seconds\nDM01,J01,15\n')
            self.assertIn('expected the Workbench reduction CSV',f.run('reduction','attach','demo',FEB,bad,
                          '--usage-period','bmc',code=1).stderr)
            bad.write_text('cpc,lpar,hour,component,reduction_msu\nCPC-A,DEMOA1,2024-02-02T00:00:00+00:00,SITE,0\n')
            self.assertIn('whole site-local hour',f.run('reduction','attach','demo',FEB,bad,'--usage-period','bmc',code=1).stderr)
            bad.write_text('cpc,lpar,hour,component,reduction_msu\nCPC-A,DEMOA1,2024-02-02,SITE,0\n')
            self.assertIn('not just a date',f.run('reduction','attach','demo',FEB,bad,'--usage-period','bmc',code=1).stderr)
            bad.write_text('cpc,lpar,hour,component,reduction_msu\n')
            self.assertIn('no rows',f.run('reduction','attach','demo',FEB,bad,'--usage-period','bmc',code=1).stderr)
            self.assertEqual(f.read('reduction','list'),[])
            combined=f.write_csv('legacy.csv',START,END,0)
            f.build(FEB,'--reductions',combined,model='standalone')
            with ZipFile(f.export(FEB,'legacy-report.zip',model='standalone')) as archive:
                self.assertNotIn(ARTIFACT,archive.namelist())
                self.assertEqual(json.loads(archive.read('input-digests.json'))['credits_sha256'],sha256(combined.read_bytes()).hexdigest())
                self.assertIn('adjustments.json',archive.namelist())
            f.build(FEB)
            baseline=f.export(FEB,'before.zip').read_bytes()
            f.attach(FEB,f.feb)
            for opts in (['--reductions',f.feb], [f'--reduction={f.feb}']):
                self.assertIn('conflicts with the catalog',f.build(FEB,*opts,code=1).stderr)
            changed=f.write_csv('other.csv',BOUNDARY,END,1)
            self.assertIn('immutable reduction attachment',f.run('reduction','attach','demo',FEB,changed,
                          '--usage-period','bmc',code=1).stderr)
            self.assertIn('immutable reduction attachment',f.run('reduction','attach','demo',FEB,f.feb,
                          '--usage-period','calendar',code=1).stderr)
            site = json.loads(f.config.read_text())
            site.pop('usage_period')
            f.config.write_text(json.dumps(site))
            self.assertIn('does not match the built model',f.build(FEB,code=1).stderr)
            self.assertEqual(f.export(FEB,'after.zip').read_bytes(),baseline)
            calendar = f.attach(FEB,f.jan,mode='calendar',model='calendar-case')
            f.build(FEB,model='calendar-case')
            with ZipFile(f.export(FEB,'calendar.zip',model='calendar-case')) as z:
                self.assertEqual(json.loads(z.read(ARTIFACT)),calendar)
                _, data = document(z)
                row = get_peak(data['monthly'],FEB)
                self.assertEqual((row['levels'][0][0],row['adjustment']['levels'][0][0]),('250','240'))

    def test_new_recipe_pins_original_bytes_and_retry_preserves_last_good(self):
        with TemporaryDirectory() as scratch:
            f = Fixture(Path(scratch))
            f.read('schedule','add',f.schedule('old'))
            f.build(FEB)
            baseline=f.export(FEB,'before.zip').read_bytes()
            evidence=f.attach(FEB,f.feb)
            [unpinned] = f.read('schedule','run-due','--at',DUE,code=1)
            self.assertIn('no pinned reduction input',unpinned['detail'])
            self.assertEqual(f.export(FEB,'unchanged.zip').read_bytes(),baseline)
            f.read('schedule','pause','old')
            bad=f.schedule('bad-job',args=f.args()+['--reduction',str(f.feb)])
            self.assertIn('explicit --reductions conflicts',f.run('schedule','add',bad,code=1).stderr)
            [created] = f.read('schedule','add',f.schedule())
            self.assertEqual(created['reduction_input'],evidence)
            self.assertEqual(f.read('schedule','list')[0],created)
            f.feb.unlink()
            raw=f.capture[0].read_bytes()
            f.capture[0].unlink()
            [failed]=f.read('schedule','run-due','--at',DUE,code=1)
            self.assertEqual((failed['job'],failed['attempt'],failed['status']),('daily',1,'failed'))
            self.assertEqual(f.export(FEB,'after-failure.zip').read_bytes(),baseline)
            f.capture[0].write_bytes(raw)
            [retry]=f.read('schedule','retry','daily',DUE,'--at',DUE)
            self.assertEqual((retry['attempt'],retry['status']),(2,'ok'))
            with ZipFile(f.export(FEB,'after-retry.zip')) as archive:
                self.assertEqual(json.loads(archive.read(ARTIFACT)),dict(evidence,schedule_job='daily'))
                _, data = document(archive)
                self.assertEqual(get_peak(data['monthly'],FEB)['adjustment']['levels'][0][0],'180')
            self.assertEqual(f.read('schedule','run-due','--at',DUE),[])
            self.assertEqual(f.read('schedule','retry','daily',DUE,'--at',DUE)[0]['status'],'already_ok')
            f.read('schedule','run-due','--at',NEXT)
            with ZipFile(f.export(FEB,'recurrent.zip')) as archive:
                self.assertEqual(json.loads(archive.read(ARTIFACT)),dict(evidence,schedule_job='daily'))

    def test_stored_fingerprint_is_checked_before_build(self):
        with TemporaryDirectory() as scratch:
            f = Fixture(Path(scratch))
            f.attach(JAN,f.jan)
            f.build(JAN)
            baseline = f.export(JAN,'before.zip').read_bytes()
            with closing(sqlite3.connect(f.db)) as db, db:
                db.execute('UPDATE catalog_reduction_inputs SET payload=? WHERE model=? AND month=?',
                           (f.feb.read_bytes(),'demo',JAN))
            self.assertIn('fingerprint mismatch',f.build(JAN,code=1).stderr)
            self.assertEqual(f.export(JAN,'unchanged.zip').read_bytes(),baseline)

    @unittest.skipUnless(hasattr(os,'mkfifo') and hasattr(os,'killpg') and hasattr(os,'set_blocking'),
                         'requires POSIX FIFO synchronization')
    def test_attach_racing_manual_publication_is_not_silently_skipped(self):
        with TemporaryDirectory() as scratch:
            f = Fixture(Path(scratch))
            f.build(JAN)
            baseline=f.export(JAN,'base.zip').read_bytes()
            raw=f.capture[0].read_bytes()
            f.capture[0].unlink()
            os.mkfifo(f.capture[0])
            worker=subprocess.Popen(f.command('build','demo',JAN,*f.args()),cwd=f.root,start_new_session=True,
                                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                deadline=time.monotonic()+10
                while time.monotonic()<deadline and worker.poll() is None:
                    try:
                        fd=os.open(f.capture[0],os.O_WRONLY|os.O_NONBLOCK)
                    except OSError:
                        time.sleep(.01)
                    else:
                        break
                else:
                    self.fail('ordinary builder never opened the FIFO')
                with os.fdopen(fd,'wb') as source:
                    f.attach(JAN,f.jan)
                    os.set_blocking(fd,True)
                    source.write(raw)
                _, stderr=worker.communicate(timeout=15)
                self.assertNotEqual(worker.returncode,0)
                self.assertIn('attached during build',stderr)
                self.assertEqual(f.export(JAN,'after-race.zip').read_bytes(),baseline)
            finally:
                if worker.poll() is None:
                    os.killpg(worker.pid,signal.SIGKILL)
                worker.communicate(timeout=10)
