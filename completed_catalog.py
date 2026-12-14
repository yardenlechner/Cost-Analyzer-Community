"""Dispatch one local scheduled build from a checksum-bound input completion receipt."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory

import build_notifications
import scheduled_catalog
from cost_tables import check_month


SCHEMA = 'workbench-input-completion-v1'
DIGEST = re.compile(r'[0-9a-f]{64}')


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS input_completions (
          id INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES schedules(job), completion_id TEXT NOT NULL,
          model TEXT NOT NULL, month TEXT NOT NULL, received_at TEXT NOT NULL,
          receipt TEXT NOT NULL, receipt_sha256 TEXT NOT NULL,
          UNIQUE(job,completion_id));
        CREATE TABLE IF NOT EXISTS input_completion_attempts (
          completion INTEGER NOT NULL REFERENCES input_completions(id), attempt INTEGER NOT NULL CHECK(attempt > 0),
          status TEXT NOT NULL CHECK(status IN ('running','ok','failed','interrupted')),
          started_at TEXT NOT NULL, finished_at TEXT, detail TEXT, catalog_run INTEGER REFERENCES runs(id),
          PRIMARY KEY(completion,attempt));
    """)


class RegisteredBuilderParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('invalid registered builder arguments: ' + message)


def absolute(cwd, name):
    # Keep '..' until the OS opens the input. Lexically reducing link/..
    # could select different bytes from those the registered builder reads.
    return (Path(cwd) / name).absolute()


class Recipe:
    """Use the ordinary builder's argument grammar to discover every file it will open."""

    def __init__(self, job):
        from cost_analyzer import argument_parser

        self.cwd = job['cwd']
        self.parser = argument_parser(RegisteredBuilderParser(add_help=False))
        args = json.loads(job['builder_args'])
        separator = args.index('--') if '--' in args else len(args)
        output = '--catalog-completion-placeholder.zip'
        self.parsed = vars(self.parser.parse_args([*args[:separator], '--out='+output, *args[separator:]]))
        if self.parsed.pop('out') != Path(output):
            raise ValueError('the catalog manages builder --out')
        self.inputs = {absolute(self.cwd,item) for value in self.parsed.values()
                       for item in (value if isinstance(value,list) else [value]) if isinstance(item,Path)}

    def staged_args(self, staged):
        args = []
        # The normal parser defines aliases/destinations; do not guess file options from token spelling.
        for action in self.parser._actions:
            if not action.option_strings or action.dest == 'out':
                continue
            value = self.parsed[action.dest]
            if value is None or value is False:
                continue
            option = next(name for name in action.option_strings if name.startswith('--'))
            if value is True:
                args.append(option)
                continue
            for item in value if isinstance(value,list) else [value]:
                if isinstance(item,Path):
                    item = staged[absolute(self.cwd,item)]
                args.append(option + '=' + str(item))
        return [*args,'--',*(str(staged[absolute(self.cwd,p)]) for p in self.parsed['inputs'])]


def read_receipt(path):
    def unique(fields):
        result = dict(fields)
        if len(fields) != len(result):
            raise ValueError('duplicate JSON key in completion receipt')
        return result

    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    required = {'schema', 'job', 'model', 'usage_month', 'completion_id', 'inputs'}
    if not isinstance(data,dict) or data.keys() != required or data['schema'] != SCHEMA:
        raise ValueError(f'completion receipt requires {SCHEMA}, job, model, usage_month, completion_id and inputs')
    for field in ('job','model','completion_id'):
        build_notifications.label(data[field],field)
    check_month(data['usage_month'])
    if not isinstance(data['inputs'],list) or not data['inputs']:
        raise ValueError('completion receipt inputs must be a nonempty list of paths and SHA-256 digests')
    return data


def normalize(data, job, recipe):
    if (data['model'],data['usage_month']) != (job['model'],job['month']):
        raise ValueError('completion receipt model and usage month do not match the registered schedule')
    listed = {}
    for entry in data['inputs']:
        if not isinstance(entry,dict) or entry.keys() != {'path','sha256'}:
            raise ValueError('each completion input requires exactly path and sha256')
        path, digest = entry['path'], entry['sha256']
        if not isinstance(path,str) or not path or '\x00' in path:
            raise ValueError('completion input path must be a nonempty file path')
        if not isinstance(digest,str) or DIGEST.fullmatch(digest) is None:
            raise ValueError('completion input sha256 must be 64 lowercase hexadecimal characters')
        expected = absolute(recipe.cwd,path)
        if expected in listed:
            raise ValueError(f'duplicate completion input path: {path}')
        listed[expected] = digest
    missing, extra = recipe.inputs - listed.keys(), listed.keys() - recipe.inputs
    if missing or extra:
        show = lambda paths: ', '.join(str(p) for p in sorted(paths))
        raise ValueError(f'completion receipt must name exactly the registered input files (missing: {show(missing)}; extra: {show(extra)})')
    normalized = dict(data,inputs=[dict(path=str(path),sha256=listed[path]) for path in sorted(listed)])
    return json.dumps(normalized, sort_keys=True, separators=(',',':'), ensure_ascii=True)


def get_receipt(db, job, completion_id):
    return db.execute('SELECT * FROM input_completions WHERE job=? AND completion_id=?',(job,completion_id)).fetchone()


def admit(db, data):
    with db:
        db.execute('BEGIN IMMEDIATE')
        job = scheduled_catalog.get_job(db,data['job'])
        contents = normalize(data,job,Recipe(job))
        previous = get_receipt(db,data['job'],data['completion_id'])
        if previous is not None:
            if previous['receipt'] != contents:
                raise ValueError('completion ID already has a different immutable receipt for this job')
            return previous
        if not job['enabled']:
            raise ValueError('resume the schedule before submitting a new completion receipt')
        db.execute("""INSERT INTO input_completions(job,completion_id,model,month,received_at,receipt,receipt_sha256)
                      VALUES(?,?,?,?,?,?,?)""",
                   (job['job'],data['completion_id'],job['model'],job['month'],scheduled_catalog.wall_time().isoformat(),
                    contents,sha256(contents.encode('utf-8')).hexdigest()))
        return get_receipt(db,data['job'],data['completion_id'])


def latest(db, receipt):
    return db.execute('SELECT * FROM input_completion_attempts WHERE completion=? ORDER BY attempt DESC LIMIT 1',
                      (receipt['id'],)).fetchone()


def superseded(db, receipt):
    from late_catalog import later_recovery

    if later_recovery(db, receipt['model'], receipt['month'], receipt['received_at']):
        return True
    return db.execute("""SELECT 1 FROM input_completions c JOIN input_completion_attempts a ON c.id=a.completion
                         WHERE c.model=? AND c.month=? AND c.id>? AND a.status='ok'""",
                      (receipt['model'],receipt['month'],receipt['id'])).fetchone() is not None


def outcome(receipt, attempt=None, *, status=None):
    fields = dict(job=receipt['job'],completion_id=receipt['completion_id'],model=receipt['model'],month=receipt['month'],
                  receipt_sha256=receipt['receipt_sha256'],received_at=receipt['received_at'])
    if attempt is not None:
        fields.update({key:attempt[key] for key in ('attempt','status','started_at','finished_at','detail','catalog_run')})
    if status is not None:
        fields['status'] = status
    return fields


def history(db, job=None):
    prefix = 'SELECT * FROM input_completions'
    for receipt in db.execute(prefix + (' WHERE job=?' if job is not None else '')+' ORDER BY id',
                              (job,) if job is not None else ()):
        attempts = db.execute('SELECT * FROM input_completion_attempts WHERE completion=? ORDER BY attempt',(receipt['id'],)).fetchall()
        status = None if attempts else 'superseded' if superseded(db,receipt) else 'pending'
        yield dict(outcome(receipt,attempts[-1] if attempts else None,status=status),
                   receipt=json.loads(receipt['receipt']),attempts=[outcome(receipt,row) for row in attempts])


def finalize(db, receipt, attempt, status, detail, catalog_run):
    changed = db.execute("""UPDATE input_completion_attempts SET status=?,detail=?,catalog_run=?,finished_at=?
                            WHERE completion=? AND attempt=? AND status='running'""",
                         (status,detail,catalog_run,scheduled_catalog.wall_time().isoformat(),receipt['id'],attempt))
    if changed.rowcount != 1:
        raise sqlite3.IntegrityError('the completion attempt was not running during publication')
    # Registered jobs use the existing scheduled inbox. Here due is receipt time, not a timer slot.
    build_notifications.enqueue(db,catalog_run,status,schedule=(receipt['job'],receipt['received_at'],attempt))


def recover_interrupted(db, record_failure):
    # Only a process holding the shared schedule lock can know no publisher is active.
    abandoned = db.execute("""SELECT c.*, a.attempt FROM input_completion_attempts a
                              JOIN input_completions c ON c.id=a.completion WHERE a.status='running'
                              ORDER BY a.started_at""").fetchall()
    for receipt in abandoned:
        def interrupted(connection, status, detail, catalog_run):
            finalize(connection,receipt,receipt['attempt'],'interrupted',detail,catalog_run)
        record_failure(db,receipt['model'],receipt['month'],'completion build interrupted before publication committed',
                       finished=interrupted)


def fingerprint(source, copied=None):
    hasher = sha256()
    try:
        # Avoid blocking on non-regular paths before rejecting them.
        fd = os.open(source, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
        with os.fdopen(fd, 'rb') as original:
            if not stat.S_ISREG(os.fstat(original.fileno()).st_mode):
                raise ValueError(f'completion input is not a regular file: {source}')
            for chunk in iter(lambda: original.read(1024 * 1024), b''):
                hasher.update(chunk)
                if copied is not None:
                    copied.write(chunk)
    except OSError as exc:
        raise ValueError(f'cannot snapshot completion input {source}: {exc}') from exc
    return hasher.hexdigest()


@contextmanager
def snapshot_files(recipe, expected):
    if recipe.inputs != expected.keys():
        raise ValueError('registered input file set no longer matches the receipt')
    with TemporaryDirectory(prefix='cost-analyzer-completion-', ignore_cleanup_errors=True) as directory:
        staged = {}
        for index, (source, digest) in enumerate(expected.items()):
            target = Path(directory) / str(index) / source.name
            target.parent.mkdir()
            with target.open('wb') as copied:
                observed = fingerprint(source, copied)
            if observed != digest:
                raise ValueError(f'completion input SHA-256 mismatch: {source}')
            staged[source] = target
        yield recipe.staged_args(staged)


@contextmanager
def snapshot(receipt, job):
    data = json.loads(receipt['receipt'])
    expected = {Path(row['path']): row['sha256'] for row in data['inputs']}
    with snapshot_files(Recipe(job), expected) as args:
        yield args

def dispatch(db, db_path, receipt, rebuild, record_failure, *, retry=False):
    if sha256(receipt['receipt'].encode('utf-8')).hexdigest() != receipt['receipt_sha256']:
        raise ValueError('stored completion receipt fingerprint mismatch')
    with scheduled_catalog.worker_lock(db_path) as held:
        if not held:
            return outcome(receipt,latest(db,receipt),status='busy')
        recover_interrupted(db,record_failure)
        with db:
            db.execute('BEGIN IMMEDIATE')
            prior = latest(db,receipt)
            if prior is not None and (not retry or prior['status']=='ok'):
                return outcome(receipt,prior,status='already_'+prior['status'])
            if retry and prior is None:
                raise ValueError('no failed or interrupted attempt to retry; submit the original receipt to start it')
            job = scheduled_catalog.get_job(db,receipt['job'])
            if not job['enabled']:
                raise ValueError('resume the schedule before running this completion receipt')
            if superseded(db,receipt):
                return outcome(receipt,prior,status='superseded')
            attempt = prior['attempt']+1 if prior is not None else 1
            db.execute("INSERT INTO input_completion_attempts(completion,attempt,status,started_at) VALUES(?,?,'running',?)",
                       (receipt['id'],attempt,scheduled_catalog.wall_time().isoformat()))

        def finished(connection,status,detail,catalog_run):
            finalize(connection,receipt,attempt,status,detail,catalog_run)

        try:
            with snapshot(receipt,job) as args:
                try:
                    rebuild(db,receipt['model'],receipt['month'],args,cwd=job['cwd'],finished=finished,scheduled_job=job['job'])
                except (ValueError,OSError,KeyError):
                    # The normal builder recorded its own failure and finalized the attempt.
                    pass
        except (ValueError,OSError) as exc:
            # Snapshot errors occur before the ordinary builder and need the same atomic journal/inbox path.
            record_failure(db,receipt['model'],receipt['month'],str(exc),finished=finished)
        terminal = latest(db,receipt)
        if terminal['status']=='running':
            raise sqlite3.IntegrityError('the builder did not finalize the completion attempt')
        return outcome(receipt,terminal)
