"""Ordinary local late-input plan, two-month atomic recovery, and stale work checks."""
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from zipfile import ZipFile

import completed_catalog
import model_catalog
import scheduled_catalog
import smf70
from examples.make_late_input_demo import OMITTED_END, OMITTED_START, write

ROOT = Path(__file__).resolve().parent
JAN, FEB = '2024-01', '2024-02'
CPC = 'CPC-A'


class Workspace:
    def __init__(self, root):
        self.root = root
        self.full, self.partial, self.late, self.model, self.mapping, self.activity = write(root)
        self.db = root / 'catalog.sqlite'

    def cmd(self, *args):
        return [sys.executable, '-B', str(ROOT / 'model_catalog.py'), '--db', str(self.db), *map(str, args)]

    def invoke(self, *args, code=0):
        result = subprocess.run(self.cmd(*args), capture_output=True, text=True, cwd=ROOT)
        if result.returncode != code:
            raise AssertionError((args, result.returncode, result.stderr, result.stdout))
        return result

    def output(self, *args, code=0):
        return [json.loads(line) for line in self.invoke(*args, code=code).stdout.splitlines()]

    def builder(self, *captures):
        return ['--model', self.model, '--map', self.mapping, '--activity', self.activity, *captures]

    def baseline(self, months=(JAN, FEB)):
        for month in months:
            self.invoke('build', 'site', month, *self.builder(self.partial))

    def plan(self, leaf, *captures, start=OMITTED_START, end=OMITTED_END):
        plan = self.root / leaf
        [result] = self.output('late-inputs', 'plan', '--start', start.isoformat(), '--end', end.isoformat(),
                               'site', plan, '--', *self.builder(*captures))
        return plan, result

    def pointers(self):
        with closing(sqlite3.connect(self.db)) as connection:
            return dict(connection.execute("SELECT month,digest FROM reports WHERE model='site'"))

    def export(self, month):
        path = self.root / f'export-{month}.zip'
        self.invoke('export', 'site', month, path)
        return path

    def archive(self, path):
        with ZipFile(path) as archive:
            return (json.loads(archive.read('capacity.json')), monthly(archive),
                    json.loads(archive.read('catalog-late-input.json')))


def monthly(archive):
    return json.loads(re.search(rb'<script id="report" type="application/json">(.*?)</script>',
                                archive.read('summary.html'), re.S)[1])['monthly']


def cpc_month(reports, month):
    return next(row for report in reports if report['usage'] == month
                for row in report['rows'] if row['cpc'] == CPC and row['product'] is None)


class LateCatalogTests(unittest.TestCase):
    def test_two_month_recovery_failed_hash_then_retry_matches_independent_build(self):
        with TemporaryDirectory() as folder:
            ws = Workspace(Path(folder))
            ws.baseline()
            ws.invoke('build', 'other-site', JAN, *ws.builder(ws.partial))
            before = ws.pointers()
            other_before = next(row['digest'] for row in ws.output('list') if row['model'] == 'other-site')
            plan, reviewed = ws.plan('reviewed.json', ws.partial, ws.late)
            self.assertEqual(reviewed['affected_months'], [JAN, FEB])
            self.assertEqual(ws.pointers(), before)
            approved = json.loads(plan.read_bytes())
            self.assertEqual(approved['inputs'][str(ws.late)], sha256(ws.late.read_bytes()).hexdigest())
            self.assertEqual({month: target['archive_sha256'] for month, target in approved['targets'].items()}, before)
            first_due = '2024-02-02T00:00:00Z'
            scheduled_capture = ws.root / 'next-collector-input.rdw'
            job_args = list(map(str, ws.builder(scheduled_capture)))
            recipe = ws.root / 'scheduled.json'
            recipe.write_text(json.dumps(dict(job='ingest',model='site',month=JAN,first_due=first_due,
                                              every_minutes=1440,builder_args=job_args)))
            ws.output('schedule','add',recipe)
            self.assertEqual(ws.output('schedule','run-due','--at',first_due,code=1)[0]['status'],'failed')
            scheduled_capture.write_bytes(ws.partial.read_bytes())
            receipt = ws.root / 'old-completion.json'
            receipt.write_text(json.dumps(dict(schema=completed_catalog.SCHEMA, job='ingest',model='site',
                usage_month=JAN,completion_id='old-capture',
                inputs=[dict(path=str(path),sha256=completed_catalog.fingerprint(path))
                        for path in (ws.model,ws.mapping,ws.activity,scheduled_capture)])))
            with scheduled_catalog.worker_lock(ws.db):
                self.assertEqual(ws.output('completion','submit',receipt)[0]['status'],'busy')
            original = ws.late.read_bytes()
            ws.late.write_bytes(original + b'changed')
            [failed] = ws.output('late-inputs', 'publish', plan, code=1)
            self.assertIn('SHA-256 mismatch', failed['detail'])
            self.assertEqual(ws.pointers(), before)
            ws.late.write_bytes(original)
            self.assertIn('late-inputs retry', ws.invoke('late-inputs', 'publish', plan, code=1).stderr)
            [result] = ws.output('late-inputs', 'retry', plan)
            self.assertEqual((result['status'], result['attempts']), ('ok', 2))
            self.assertEqual(result['plan_sha256'], reviewed['plan_sha256'])
            self.assertEqual(ws.pointers(), result['published'])
            self.assertEqual(result['coverage'], {
                month: dict(previous_missing_intervals=96, remaining_missing_intervals=0, restored_intervals=96)
                for month in (JAN, FEB)})
            self.assertEqual(ws.output('late-inputs', 'retry', plan)[0]['status'], 'already_ok')
            self.assertEqual(ws.pointers(), result['published'])
            with closing(sqlite3.connect(ws.db)) as connection:
                self.assertEqual(connection.execute("SELECT digest FROM reports WHERE model='other-site'").fetchone()[0], other_before)

            out = ws.root / 'independent.zip'
            subprocess.run([sys.executable, '-B', str(ROOT / 'cost_analyzer.py'), *map(str, ws.builder(ws.full)),
                            '--out', str(out)], capture_output=True, text=True, check=True)
            with ZipFile(out) as oracle:
                expected = json.loads(oracle.read('capacity.json'))
                expected_monthly = monthly(oracle)
            for month, hours, peak, ties in (
                (JAN, 744, '100', ['2024-02-01T22:00:00','2024-02-01T23:00:00']),
                (FEB, 696, '120', ['2024-02-02T00:00:00','2024-03-01T23:00:00'])
            ):
                capacity, monthly_reports, evidence = ws.archive(ws.export(month))
                self.assertEqual(evidence['coverage'], result['coverage'])
                self.assertEqual(monthly_reports, expected_monthly)
                self.assertEqual(capacity['hours'], expected['hours'])
                row = cpc_month(monthly_reports, month)
                self.assertEqual((Decimal(row['levels'][0][0]), row['levels'][0][1]), (Decimal(peak), ties))
                self.assertEqual(row['observed'], hours)

            self.assertEqual(ws.output('completion','submit',receipt)[0]['status'], 'superseded')
            self.assertEqual(ws.output('schedule','retry','ingest',first_due,'--at',first_due)[0]['status'], 'superseded')
            self.assertEqual(ws.pointers(), result['published'])
            scheduled_capture.write_bytes(ws.full.read_bytes())
            next_day = '2024-02-03T00:00:00Z'
            newer = ws.output('schedule','run-due','--at',next_day)
            self.assertEqual(newer[0]['status'], 'ok')
            ws.invoke('build','site',FEB,*ws.builder(ws.full))
            for month in (JAN,FEB):
                with ZipFile(ws.export(month)) as archive:
                    self.assertEqual(monthly(archive), expected_monthly)

    def test_writing_second_month_failure_rolls_back_group_and_preserves_pins(self):
        with TemporaryDirectory() as folder:
            ws = Workspace(Path(folder))
            model = json.loads(ws.model.read_bytes())
            model['reduction_policy'] = dict(components=['SITE'], cpc_components=['SITE'],
                product_components={product:['SITE'] for product in model['products']})
            ws.model.write_text(json.dumps(model))
            pins = {}
            for month, hour in ((JAN,'2024-02-01T22:00:00'), (FEB,'2024-02-02T00:00:00')):
                source = ws.root / f'{month}-credits.csv'
                source.write_text(f'cpc,lpar,hour,component,reduction_msu\nCPC-A,ALPHA,{hour},SITE,2\n')
                pins[month] = ws.output('reduction', 'attach', 'site', month, source, '--usage-period', 'bmc')[0]
            ws.baseline()
            before = ws.pointers()
            plan, _ = ws.plan('pinned.json', ws.partial, ws.late)
            with closing(sqlite3.connect(ws.db)) as connection:
                connection.execute("""CREATE TRIGGER stop_second BEFORE INSERT ON reports
                  WHEN NEW.model='site' AND NEW.month='2024-02' BEGIN SELECT RAISE(ABORT, 'second month failed'); END""")
            [failed] = ws.output('late-inputs', 'publish', plan, code=1)
            self.assertIn('second month failed', failed['detail'])
            self.assertEqual(ws.pointers(), before)
            with closing(sqlite3.connect(ws.db)) as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM late_input_publications').fetchone()[0], 0)
                connection.execute('DROP TRIGGER stop_second')
            [repaired] = ws.output('late-inputs', 'retry', plan)
            self.assertEqual(repaired['status'], 'ok')
            for month, pin in pins.items():
                with ZipFile(ws.export(month)) as archive:
                    self.assertEqual(json.loads(archive.read('catalog-reduction-input.json')), pin)
                    self.assertEqual(json.loads(archive.read('input-digests.json'))['credits_sha256'], pin['sha256'])
                    self.assertIn('adjustments.json', archive.namelist())

    def test_stale_plan_and_incomplete_replacement_keep_saved_reports(self):
        with TemporaryDirectory() as folder:
            ws = Workspace(Path(folder))
            ws.baseline()
            plan, _ = ws.plan('stale.json', ws.partial, ws.late)
            ws.invoke('build','site', JAN, *ws.builder(ws.full))
            changed = ws.pointers()
            result = ws.invoke('late-inputs','publish',plan,code=1)
            self.assertIn('plan is stale', result.stderr)
            self.assertEqual(ws.pointers(), changed)

            gap, _ = ws.plan('bad-gap.json', ws.late)
            [failed] = ws.output('late-inputs','publish',gap,code=1)
            self.assertIn('introduces gaps', failed['detail'])
            self.assertEqual(ws.pointers(), changed)

            feb_start = OMITTED_START.replace(day=2,hour=0)
            denied, result = ws.plan('wrongly-narrow.json', ws.partial, ws.late, start=feb_start)
            self.assertEqual(result['affected_months'], [FEB])
            [denied] = ws.output('late-inputs','publish',denied,code=1)
            self.assertIn('repairs intervals outside the approved span', denied['detail'])
            self.assertEqual(ws.pointers(), changed)
            feb_late = ws.root / 'late-feb-only.rdw'
            with ws.late.open('rb') as source, feb_late.open('wb') as destination:
                for record in smf70.iter_records(source):
                    if smf70.parse_record(record).start >= feb_start:
                        destination.write(record)
            narrow, _ = ws.plan('feb-only.json', ws.partial, feb_late, start=feb_start)
            [published] = ws.output('late-inputs','publish',narrow)
            self.assertEqual(set(published['published']), {FEB})
            self.assertEqual(ws.pointers()[JAN], changed[JAN])

    def test_interrupted_publication_rolls_back_and_retries(self):
        with TemporaryDirectory() as folder:
            ws = Workspace(Path(folder))
            ws.baseline()
            plan, _ = ws.plan('recover.json', ws.partial, ws.late)
            before = ws.pointers()
            marker = ws.root / 'staged-first-month'
            code = """
import sys, time
from pathlib import Path
import model_catalog
real_store = model_catalog.store_archive
marker = Path(sys.argv[1])
def pause(*args, **kwargs):
    result = real_store(*args, **kwargs)
    marker.touch()
    while True:
        time.sleep(.1)
model_catalog.store_archive = pause
sys.argv = ['model_catalog.py', *sys.argv[2:]]
model_catalog.main()
"""
            process = subprocess.Popen([sys.executable, '-B','-c',code,str(marker),*ws.cmd('late-inputs','publish',plan)[3:]],
                                       cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                limit = time.monotonic() + 50
                while not marker.exists() and process.poll() is None and time.monotonic() < limit:
                    time.sleep(.05)
                self.assertTrue(marker.exists())
                self.assertEqual(ws.pointers(), before)
            finally:
                process.kill()
                process.communicate(timeout=10)
            self.assertEqual(ws.pointers(), before)
            [ok] = ws.output('late-inputs','retry',plan)
            self.assertEqual((ok['status'], ok['attempts']), ('ok',2))
            history = ws.output('history')
            self.assertEqual(sum('interrupted' in row['detail'] for row in history), 2)


if __name__ == '__main__':
    unittest.main()
