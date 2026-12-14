"""Input completion receipts through the real catalog CLI, plus controlled snapshot fault injection."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import completed_catalog as completion
import model_catalog
import scheduled_catalog
from test_scheduled_catalog import FIRST, Workspace


def manifest(ws, completion_id, *, job='daily-demo', model='demo'):
    names = ['synthetic70.rdw','evidence89.rdw','evidence-model.json','synthetic70-map.csv']
    return dict(schema=completion.SCHEMA, job=job, model=model, usage_month='2025-01', completion_id=completion_id,
                inputs=[dict(path=name,sha256=sha256((ws.source/name).read_bytes()).hexdigest()) for name in names])


def write(ws,data,name='receipt.json'):
    # Receipt is deliberately saved outside the job's recipe/input directory.
    file = ws.work/name
    file.write_text(json.dumps(data))
    return file


class CompletedCatalogTests(unittest.TestCase):
    def test_failure_preserves_prior_archive_and_only_explicit_identical_retry_repairs(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            ws.json('notify','subscribe','jobs','demo','--job','daily-demo')
            [scheduled] = ws.sched('run-due','--at',FIRST)
            before, prior_digest = ws.export()
            next_due = ws.sched('list')[0]['next_due']
            data = manifest(ws,'collection-1')
            receipt = write(ws,data)
            source = ws.source/'synthetic70.rdw'
            expected = source.read_bytes()
            source.write_bytes(b'partial capture')
            [failed] = ws.json('completion','submit',receipt,code=1)
            self.assertEqual((failed['status'],failed['attempt']),('failed',1))
            self.assertIn('input SHA-256 mismatch',failed['detail'])
            self.assertEqual(ws.export('after-failure.zip'),(before,prior_digest))
            [duplicate] = ws.json('completion','submit',receipt)
            self.assertEqual((duplicate['status'],duplicate['catalog_run']),('already_failed',failed['catalog_run']))
            changed = manifest(ws,'collection-1')
            self.assertIn('different immutable receipt',
                          ws.invoke('completion','submit',write(ws,changed,'different.json'),code=1).stderr)
            source.write_bytes(expected)
            self.assertEqual(ws.json('completion','submit',receipt)[0]['status'],'already_failed')
            [repaired] = ws.json('completion','retry','daily-demo','collection-1')
            self.assertEqual((repaired['status'],repaired['attempt'],repaired['receipt_sha256']),
                             ('ok',2,failed['receipt_sha256']))
            _, current_digest = ws.export('published.zip')
            self.assertEqual(current_digest,repaired['detail'])
            with ZipFile(ws.root/'published.zip') as report:
                digests = json.loads(report.read('input-digests.json'))
                self.assertEqual(digests['logical_rdw_sha256'],
                                 sha256(expected+(ws.source/'evidence89.rdw').read_bytes()).hexdigest())
                self.assertEqual(digests['map_sha256'],data['inputs'][3]['sha256'])
            self.assertEqual(ws.json('completion','retry','daily-demo','collection-1')[0]['status'],'already_ok')
            self.assertEqual(ws.sched('list')[0]['next_due'],next_due)
            self.assertEqual(ws.sched('history')[0]['catalog_run'],scheduled['catalog_run'])
            [event] = ws.json('completion','history','daily-demo')
            self.assertEqual([a['status'] for a in event['attempts']],['failed','ok'])
            self.assertEqual(event['receipt']['completion_id'],'collection-1')
            inbox = ws.json('notify','events','jobs')
            self.assertEqual([n['run_id'] for n in inbox],[scheduled['catalog_run'],failed['catalog_run'],repaired['catalog_run']])

    def test_concurrent_delivery_conflicts_and_job_namespaces(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            ws.json('notify','subscribe','demo-inbox','demo')
            data = manifest(ws,'same-id')
            receipt = write(ws,data)
            command = ws.cmd('completion','submit',receipt)
            processes = [subprocess.Popen(command,cwd=ws.work,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                         for _ in range(2)]
            replies = [process.communicate(timeout=15) for process in processes]
            self.assertEqual([process.returncode for process in processes],[0,0],replies)
            statuses = [json.loads(out)['status'] for out,_ in replies]
            self.assertIn('ok',statuses)
            self.assertEqual(statuses.count('ok'),1)
            self.assertTrue(set(statuses)<={'ok','already_ok','busy'},statuses)
            self.assertEqual(len(ws.json('history')),1)
            self.assertEqual(len(ws.json('notify','events','demo-inbox')),1)
            same = dict(data,inputs=list(reversed(data['inputs'])))
            self.assertEqual(ws.json('completion','submit',write(ws,same,'reordered.json'))[0]['status'],'already_ok')
            bad = dict(data,inputs=[dict(data['inputs'][0],sha256='0'*64),*data['inputs'][1:]])
            self.assertIn('different immutable receipt',
                          ws.invoke('completion','submit',write(ws,bad,'conflict.json'),code=1).stderr)
            ws.edit(job='second-job',model='second-model')
            ws.sched('add',ws.recipe)
            [different] = ws.json('completion','submit',write(ws,dict(data,job='second-job',model='second-model')))
            self.assertEqual((different['status'],different['job'],different['completion_id']),('ok','second-job','same-id'))
            self.assertEqual(len(ws.json('completion','history')),2)
            self.assertEqual(len(ws.json('notify','events','demo-inbox')),1)

    def test_busy_stale_pending_or_failed_cannot_replace_newer_completion(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            failed = manifest(ws,'z-older-failed')
            source = ws.source/'evidence89.rdw'
            prior = source.read_bytes()
            source.unlink()
            self.assertEqual(ws.json('completion','submit',write(ws,failed),code=1)[0]['status'],'failed')
            source.write_bytes(prior)
            older = write(ws,manifest(ws,'z-older-pending'),'pending.json')
            with scheduled_catalog.worker_lock(ws.db) as held:
                self.assertTrue(held)
                self.assertEqual(ws.json('completion','submit',older)[0]['status'],'busy')
                pending = ws.json('completion','history')[-1]
                self.assertEqual((pending['status'],pending['attempts']),('pending',[]))
            [newer] = ws.json('completion','submit',write(ws,manifest(ws,'a-newer')))
            self.assertEqual(newer['status'],'ok')
            good = ws.export()
            self.assertEqual(ws.json('completion','submit',older)[0]['status'],'superseded')
            self.assertEqual(ws.json('completion','retry','daily-demo','z-older-failed')[0]['status'],'superseded')
            self.assertEqual(ws.export('latest-again.zip'),good)
            self.assertEqual(len(ws.json('history')),2)
            self.assertEqual(ws.json('completion','history')[1]['status'],'superseded')

    def test_file_coverage_and_validation_before_claim(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            data = manifest(ws,'validation')
            extra = dict(path='not-a-builder-input',sha256='0'*64)
            cases = [
                (dict(data,inputs=data['inputs'][1:]), 'missing:'),
                (dict(data,inputs=[*data['inputs'],extra]), 'extra:'),
                (dict(data,inputs=[*data['inputs'],dict(data['inputs'][0],path='./synthetic70.rdw')]), 'duplicate completion input'),
                (dict(data,inputs=[dict(data['inputs'][0],sha256='invalid'),*data['inputs'][1:]]), 'sha256'),
                (dict(data,usage_month='2025-02'), 'usage month do not match'),
                (dict(data,job='unregistered'), 'unknown schedule'),
            ]
            for bad,error in cases:
                with self.subTest(error=error):
                    self.assertIn(error,ws.invoke('completion','submit',write(ws,bad),code=1).stderr)
            self.assertEqual(ws.json('completion','history'),[])
            self.assertEqual(ws.json('history'),[])

    def test_builder_reads_verified_copies_even_when_source_changes_at_dispatch(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            settings = json.loads(ws.recipe.read_text())
            settings['builder_args'] = ['--model=evidence-model.json','--map=synthetic70-map.csv','--label=synthetic70.rdw',
                                        '--input-format=rdw','--','synthetic70.rdw','evidence89.rdw']
            ws.recipe.write_text(json.dumps(settings))
            ws.sched('add',ws.recipe)
            data = manifest(ws,'stable-bytes')
            db = sqlite3.connect(ws.db)
            self.addCleanup(db.close)
            db.row_factory = sqlite3.Row
            model_catalog.initialize(db)
            scheduled_catalog.initialize(db)
            completion.initialize(db)
            receipt = completion.admit(db,data)

            def change_upstream_then_build(connection,name,month,args,**kwargs):
                for entry in data['inputs']:
                    (ws.source/entry['path']).write_bytes(b'changed after snapshot')
                return model_catalog.rebuild(connection,name,month,args,**kwargs)

            observed = completion.dispatch(db,ws.db,receipt,change_upstream_then_build,model_catalog.record_failure)
            self.assertEqual(observed['status'],'ok')
            ws.export()
            with ZipFile(ws.root/'latest.zip') as archive:
                result = json.loads(archive.read('capacity.json'))
            peaks = {p['product']:p['peak_msu'] for p in result['peaks'] if p['cpc']=='CPC-A'}
            self.assertEqual(peaks[None],'155')
            self.assertEqual(peaks['DEMO-REGISTERED'],'155')

    def test_interrupted_attempt_recovers_once_then_retry_is_explicit(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            ws.sched('add',ws.recipe)
            ws.json('notify','subscribe','inbox','demo','--job','daily-demo')
            data = manifest(ws,'abandoned')
            with sqlite3.connect(ws.db) as db:
                db.row_factory = sqlite3.Row
                model_catalog.initialize(db)
                scheduled_catalog.initialize(db)
                completion.initialize(db)
                receipt = completion.admit(db,data)
                # The process committed its claim, then stopped before publication.
                db.execute("INSERT INTO input_completion_attempts(completion,attempt,status,started_at) VALUES(?,1,'running',?)",
                           (receipt['id'],receipt['received_at']))
            self.assertEqual(ws.json('completion','submit',write(ws,data))[0]['status'],'already_interrupted')
            self.assertEqual(ws.json('completion','submit',write(ws,data))[0]['status'],'already_interrupted')
            [repaired] = ws.json('completion','retry','daily-demo','abandoned')
            self.assertEqual((repaired['status'],repaired['attempt']),('ok',2))
            self.assertEqual([n['status'] for n in ws.json('notify','events','inbox')],['interrupted','ok'])

    def test_symlink_parent_path_uses_the_registered_file_not_the_lexical_parent(self):
        with TemporaryDirectory() as temp:
            ws = Workspace(Path(temp))
            nested = ws.root/'alternate'/'nested'
            nested.mkdir(parents=True)
            (ws.source/'link').symlink_to(nested,target_is_directory=True)
            data = manifest(ws,'through-link')
            model = json.loads((ws.source/'evidence-model.json').read_text())
            model['currency'] = 'ALT'
            actual = nested.parent/'evidence-model.json'
            actual.write_text(json.dumps(model))
            cfg = json.loads(ws.recipe.read_text())
            cfg['builder_args'][3] = 'link/../evidence-model.json'
            ws.recipe.write_text(json.dumps(cfg))
            data['inputs'][2] = dict(path='link/../evidence-model.json',sha256=sha256(actual.read_bytes()).hexdigest())
            ws.sched('add',ws.recipe)
            ws.sched('run-due','--at',FIRST)
            ws.export('timer.zip')
            [built] = ws.json('completion','submit',write(ws,data))
            self.assertEqual(built['status'],'ok')
            ws.export('completion.zip')
            with ZipFile(ws.root/'timer.zip') as timer, ZipFile(ws.root/'completion.zip') as event:
                self.assertEqual(timer.read('input-digests.json'),event.read('input-digests.json'))
