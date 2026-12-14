"""Run the real catalog CLI and builder with opt-in completion inboxes."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest

from test_scheduled_catalog import EXAMPLES, FIRST, SECOND, THIRD, Workspace


def notify(ws, *args, **kwargs):
    return ws.json('notify', *args, **kwargs)


def manual(ws, name='demo', month='2025-01', *, code=0):
    return ws.invoke('build', name, month, 'synthetic70.rdw', 'evidence89.rdw', '--model', 'evidence-model.json',
                     '--map', 'synthetic70-map.csv', cwd=ws.source, code=code)


def messages(ws, name, *options):
    return notify(ws, 'events', name, *options)


class BuildNotificationTests(unittest.TestCase):
    def test_old_catalog_manual_outcomes_filters_cursors_opt_out_and_resume(self):
        with TemporaryDirectory() as directory:
            ws = Workspace(Path(directory))
            # Independently seed a pre-notification catalog fixture.
            with closing(sqlite3.connect(ws.db)) as db, db:
                db.executescript('''CREATE TABLE runs (
                    id INTEGER PRIMARY KEY, finished TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    model TEXT NOT NULL, month TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
                    INSERT INTO runs VALUES(11,'2025-01-01 12:00:00','demo','2025-01','ok','legacy');''')
            [all_events] = notify(ws, 'subscribe', 'ops', 'demo')
            self.assertEqual(all_events, dict(name='ops', model='demo', month=None, status=None, source=None,
                                              job=None, enabled=True))
            self.assertEqual(notify(ws, 'subscribe', 'ops', 'demo'), [all_events])
            self.assertEqual(messages(ws, 'ops'), [])
            notify(ws, 'subscribe', 'manual-errors', 'demo', '--status', 'failed', '--source', 'manual', '--month', '2025-01')
            notify(ws, 'subscribe', 'only-february', 'demo', '--month', '2025-02')
            notify(ws, 'subscribe', 'not-a-manual-build', 'demo', '--source', 'scheduled')
            notify(ws, 'subscribe', 'unrelated-model', 'elsewhere')
            self.assertIn('different filters', ws.invoke('notify', 'subscribe', 'ops', 'other', code=1).stderr)
            self.assertIn('requires scheduled', ws.invoke('notify', 'subscribe', 'op-error', 'demo', '--source', 'manual',
                                                          '--status', 'interrupted', code=1).stderr)
            self.assertIn('unknown notification subscription', ws.invoke('notify', 'events', 'missing', code=1).stderr)
            self.assertIn('positive integer', ws.invoke('notify', 'events', 'ops', '--limit', '0', code=1).stderr)
            self.assertIn('nonnegative catalog run', ws.invoke('notify', 'events', 'ops', '--after', '-1', code=1).stderr)
            self.assertIn('month', ws.invoke('notify', 'subscribe', 'invalid-month', 'demo', '--month', '2025-13', code=1).stderr)
            self.assertIn('month', manual(ws, month='2025-13', code=1).stderr)
            self.assertEqual(messages(ws, 'ops'), [])
            previous = manual(ws).stdout.strip()
            unregistered_digest = manual(ws, name='not-subscribed').stdout.strip()
            self.assertEqual(len(unregistered_digest), 64)
            [first] = messages(ws, 'ops')
            self.assertEqual(first['subscription'], 'ops')
            self.assertEqual((first['run_id'], first['source'], first['status'], first['digest']), (12, 'manual', 'ok', previous))
            self.assertRegex(first['finished_utc'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
            self.assertIsNone(first['error'])
            self.assertTrue(all(first[key] is None for key in ('job', 'due', 'attempt')))
            (ws.source/'evidence89.rdw').unlink()
            failed = manual(ws, code=1)
            self.assertIn('evidence89.rdw', failed.stderr)
            [error] = messages(ws, 'manual-errors')
            self.assertEqual((error['source'], error['status'], error['model'], error['month']), ('manual', 'failed', 'demo', '2025-01'))
            self.assertIsNone(error['digest'])
            self.assertIn('evidence89.rdw', error['error'])
            self.assertEqual(ws.export()[1], previous)
            self.assertEqual(messages(ws, 'ops', '--limit', '1'), [first])
            [second] = messages(ws, 'ops', '--after', first['run_id'])
            self.assertEqual(second, dict(error, subscription='ops'))
            self.assertEqual(messages(ws, 'ops', '--after', second['run_id']), [])
            self.assertEqual(messages(ws, 'ops'), [first, second])
            self.assertFalse(notify(ws, 'unsubscribe', 'ops')[0]['enabled'])
            shutil.copyfile(EXAMPLES/'evidence89.rdw', ws.source/'evidence89.rdw')
            manual(ws)
            self.assertEqual(messages(ws, 'ops'), [first, second])
            self.assertEqual(notify(ws, 'subscribe', 'ops', 'demo'), [all_events])
            manual(ws)
            [last] = messages(ws, 'ops', '--after', second['run_id'])
            self.assertEqual(last['run_id'], second['run_id']+2)
            self.assertEqual(last['status'], 'ok')
            for name in ('only-february','not-a-manual-build','unrelated-model'):
                self.assertEqual(messages(ws, name), [])
            with closing(sqlite3.connect(ws.db)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM notification_events').fetchone(), (4,))
            self.assertEqual(len(notify(ws, 'subscriptions')), 5)
            self.assertEqual([r['status'] for r in ws.json('history')], ['ok', 'ok', 'ok', 'failed', 'ok', 'ok'])

    def test_scheduled_delivery_filters_coalescing_and_retry(self):
        with TemporaryDirectory() as directory:
            ws = Workspace(Path(directory))
            notify(ws, 'subscribe', 'audit', 'demo')
            [job_filter] = notify(ws, 'subscribe', 'daily-only', 'demo', '--job', 'daily-demo', '--month', '2025-01')
            self.assertEqual(job_filter['source'], 'scheduled')
            notify(ws, 'subscribe', 'different-schedule', 'demo', '--job', 'not-daily-demo')
            notify(ws, 'subscribe', 'scheduled-errors', 'demo', '--source', 'scheduled', '--status', 'failed')
            ws.sched('add', ws.recipe)
            self.assertEqual(ws.sched('run-due', '--at', '2025-02-02T00:59:59Z'), [])
            [first] = ws.sched('run-due', '--at', FIRST)
            old = ws.export()
            (ws.source/'synthetic70.rdw').unlink()
            [bad] = ws.sched('run-due', '--at', SECOND, code=1)
            self.assertEqual(ws.export('after-failure.zip'), old)
            self.assertEqual(ws.sched('run-due', '--at', SECOND), [])
            shutil.copyfile(EXAMPLES/'synthetic70.rdw', ws.source/'synthetic70.rdw')
            [retried] = ws.sched('retry', 'daily-demo', SECOND, '--at', SECOND)
            self.assertEqual(ws.sched('retry', 'daily-demo', SECOND, '--at', SECOND)[0]['status'], 'already_ok')
            [catchup] = ws.sched('run-due', '--at', '2025-02-07T02:00:00Z')
            self.assertEqual(catchup['coalesced'], 3)
            self.assertEqual(ws.sched('run-due', '--at', '2025-02-07T02:00:00Z'), [])
            self.assertEqual(ws.sched('run-due', '--at', THIRD), [])
            expected = [(r['catalog_run'], r['due'], r['attempt'], r['status']) for r in (first, bad, retried, catchup)]
            audit = messages(ws, 'audit')
            self.assertEqual([(r['run_id'], r['due'], r['attempt'], r['status']) for r in audit], expected)
            self.assertTrue(all((r['model'], r['source'], r['job']) == ('demo','scheduled','daily-demo') for r in audit))
            self.assertEqual([r['digest'] for r in audit], [first['detail'], None, retried['detail'], catchup['detail']])
            self.assertEqual([r['error'] for r in audit], [None, bad['detail'], None, None])
            self.assertEqual(messages(ws, 'daily-only'), [dict(r, subscription='daily-only') for r in audit])
            self.assertEqual(messages(ws, 'scheduled-errors'), [dict(audit[1], subscription='scheduled-errors')])
            self.assertEqual(messages(ws, 'different-schedule'), [])

    def test_event_storage_failure_rolls_back_publication_and_attempt_completion(self):
        with TemporaryDirectory() as directory:
            ws = Workspace(Path(directory))
            notify(ws, 'subscribe', 'all', 'demo')
            notify(ws, 'subscribe', 'interruptions', 'demo', '--status', 'interrupted')
            ws.sched('add', ws.recipe)
            [original] = ws.sched('run-due', '--at', FIRST)
            baseline = ws.export()
            with closing(sqlite3.connect(ws.db)) as db, db:
                db.executescript('''CREATE TRIGGER held_inbox BEFORE INSERT ON notification_events
                    WHEN NEW.status='ok' BEGIN SELECT RAISE(ABORT,'injected inbox write failure'); END;''')
            self.assertIn('injected inbox write failure', manual(ws, code=1).stderr)
            response = ws.invoke('schedule', 'run-due', '--at', SECOND, code=1)
            self.assertIn('injected inbox write failure', response.stderr)
            self.assertEqual(messages(ws, 'interruptions'), [])
            self.assertEqual([r['run_id'] for r in messages(ws, 'all')], [original['catalog_run']])
            self.assertEqual([a['status'] for a in ws.sched('history')], ['ok', 'running'])
            self.assertEqual([r['status'] for r in ws.json('history')], ['ok'])
            self.assertEqual(ws.export('after-rollback.zip'), baseline)
            self.assertEqual(ws.sched('run-due', '--at', SECOND), [])
            self.assertEqual(ws.sched('run-due', '--at', SECOND), [])
            [interrupted] = messages(ws, 'interruptions')
            self.assertEqual((interrupted['status'], interrupted['attempt'], interrupted['due']), ('interrupted', 1, SECOND))
            self.assertIn('before publication committed', interrupted['error'])
            with closing(sqlite3.connect(ws.db)) as db, db:
                db.execute('DROP TRIGGER held_inbox')
            [retried] = ws.sched('retry', 'daily-demo', SECOND, '--at', SECOND)
            self.assertEqual(retried['attempt'], 2)
            self.assertEqual([r['status'] for r in messages(ws, 'all')], ['ok', 'interrupted', 'ok'])
            self.assertEqual(messages(ws, 'interruptions'), [interrupted])

    @unittest.skipUnless(hasattr(os,'mkfifo') and hasattr(os,'killpg'), 'requires POSIX process groups and FIFO')
    def test_killed_worker_only_delivers_interrupted_once_when_recovered(self):
        with TemporaryDirectory() as directory:
            ws = Workspace(Path(directory))
            notify(ws, 'subscribe', 'ops', 'demo')
            ws.sched('add', ws.recipe)
            fifo = ws.source/'synthetic70.rdw'
            fifo.unlink()
            os.mkfifo(fifo)
            worker = subprocess.Popen(ws.cmd('schedule', 'run-due', '--at', FIRST), cwd=ws.work,
                                      start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic()+10
                while time.monotonic() < deadline and worker.poll() is None:
                    states = ws.sched('history')
                    if states and states[-1]['status'] == 'running':
                        break
                    time.sleep(.01)
                else:
                    self.fail('build claim was not persisted')
                # The subscriber registry is writable during the build. Matching happens at completion.
                notify(ws, 'subscribe', 'while-running', 'demo', '--status', 'interrupted')
                self.assertEqual(ws.sched('run-due', '--at', FIRST), [{'status':'busy'}])
                self.assertEqual(messages(ws, 'ops'), [])
            finally:
                if worker.poll() is None:
                    os.killpg(worker.pid, signal.SIGKILL)
                worker.communicate(timeout=10)
            self.assertEqual(messages(ws, 'ops'), [])
            self.assertEqual(ws.sched('run-due', '--at', FIRST), [])
            self.assertEqual(ws.sched('run-due', '--at', FIRST), [])
            [message] = messages(ws, 'ops')
            self.assertEqual((message['due'], message['attempt'], message['status']), (FIRST, 1, 'interrupted'))
            self.assertEqual(messages(ws, 'while-running'), [dict(message, subscription='while-running')])
