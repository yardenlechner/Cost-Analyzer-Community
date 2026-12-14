"""Persist immutable Workbench reduction CSV evidence for named catalog months."""
import csv
from datetime import date
from hashlib import sha256
from io import StringIO

from analyze import amount
from cost_tables import check_month
from reductions import FIELDS
from usage_period import Policy, site_hour

SCHEMA = 'workbench-catalog-reduction-input-v1'
FIELDS_IN_DB = ('model', 'month', 'usage_period', 'sha256', 'source_name', 'row_count')
COLUMNS = ','.join(FIELDS_IN_DB)
ARTIFACT = 'catalog-reduction-input.json'


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS catalog_reduction_inputs (
          model TEXT NOT NULL, month TEXT NOT NULL, usage_period TEXT NOT NULL CHECK(usage_period IN ('calendar','bmc')),
          sha256 TEXT NOT NULL, source_name TEXT NOT NULL, row_count INTEGER NOT NULL CHECK(row_count > 0),
          payload BLOB NOT NULL, PRIMARY KEY(model,month));
    ''')


def initialize_schedules(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS schedule_reduction_inputs (
          job TEXT PRIMARY KEY REFERENCES schedules(job), model TEXT NOT NULL, month TEXT NOT NULL,
          FOREIGN KEY(model,month) REFERENCES catalog_reduction_inputs(model,month));
    ''')


def validate(payload, month, policy):
    seen = set()
    try:
        reader = csv.DictReader(StringIO(payload.decode('utf-8-sig'), newline=''), strict=True)
        headers = reader.fieldnames or []
        if len(headers) != len(FIELDS) or set(headers) != set(FIELDS):
            raise ValueError('expected the Workbench reduction CSV columns ' + ', '.join(FIELDS))
        for row in reader:
            line = reader.line_num
            if None in row or any(not (row[key] or '').strip() for key in FIELDS):
                raise ValueError(f'reduction CSV line {line}: incomplete or ambiguous row')
            row = {key: row[key].strip() for key in FIELDS}
            try:
                hour = site_hour(row['hour'])
            except ValueError as exc:
                raise ValueError(f'reduction CSV line {line}: {exc}') from exc
            try:
                date.fromisoformat(row['hour'])
            except ValueError:
                pass
            else:
                raise ValueError(f'reduction CSV line {line}: give an explicit site-local hour, not just a date')
            if policy.key(hour.isoformat()) != month:
                raise ValueError(f'reduction CSV line {line}: {hour.isoformat()} is outside {policy.mode} usage month {month}')
            key = row['cpc'], row['lpar'], hour, row['component']
            if key in seen:
                raise ValueError(f'reduction CSV line {line}: duplicate scope, timestamp and component')
            seen.add(key)
            amount(row['reduction_msu'])
    except (csv.Error, UnicodeError, ArithmeticError) as exc:
        raise ValueError(f'invalid Workbench reduction CSV: {exc}') from exc
    if not seen:
        raise ValueError('reduction CSV has no rows')
    return len(seen)


def metadata(row):
    info = dict(zip(FIELDS_IN_DB, tuple(row)[:len(FIELDS_IN_DB)]))
    return {'schema':SCHEMA, 'format':'workbench-hourly-reductions-csv', **info,
            **Policy(info).window(info['month']).metadata()}


def registration(db, model, month, *, contents=False):
    columns = COLUMNS + (',payload' if contents else '')
    return db.execute(f'SELECT {columns} FROM catalog_reduction_inputs WHERE model=? AND month=?', (model,month)).fetchone()


def attach(db, model, month, mode, path):
    check_month(month)
    if not model.strip():
        raise ValueError('model name is required')
    policy = Policy({'usage_period': mode})
    payload = path.read_bytes()
    count = validate(payload, month, policy)
    digest = sha256(payload).hexdigest()
    with db:
        db.execute('BEGIN IMMEDIATE')
        prior = registration(db, model, month, contents=True)
        if prior is not None:
            info = metadata(prior)
            if info['usage_period'] != mode or info['sha256'] != digest or prior[-1] != payload:
                raise ValueError('model and usage month already have an immutable reduction attachment')
            return info
        values = (model,month,policy.mode,digest,path.name,count,payload)
        db.execute(f'INSERT INTO catalog_reduction_inputs ({COLUMNS},payload) VALUES(?,?,?,?,?,?,?)',values)
        return metadata(values)


def listing(db, model=None):
    query = f'SELECT {COLUMNS} FROM catalog_reduction_inputs'
    filters = (model,) if model is not None else ()
    return (metadata(row) for row in db.execute(query + (' WHERE model=?' if filters else '') + ' ORDER BY model,month', filters))


def check_no_explicit_csv(args):
    for arg in args:
        if arg == '--':
            break
        option = arg.split('=', 1)[0]
        if option.startswith('--') and len(option) > 2 and '--reductions'.startswith(option):
            raise ValueError('explicit --reductions conflicts with the catalog reduction attachment')


def pin(db, job, model, month, args):
    if registration(db, model, month) is not None:
        check_no_explicit_csv(args)
        db.execute('INSERT INTO schedule_reduction_inputs(job,model,month) VALUES(?,?,?)',(job,model,month))


def pinned_scope(db, job):
    return db.execute('SELECT model,month FROM schedule_reduction_inputs WHERE job=?',(job,)).fetchone()


def schedule_input(db, job):
    scope = pinned_scope(db, job)
    if scope is None:
        return None
    row = registration(db,*scope)
    if row is None:
        raise ValueError('pinned catalog reduction input is missing')
    return metadata(row)


def resolve(db, model, month, args, *, job=None):
    row = registration(db, model, month, contents=True)
    if job is not None:
        scope = pinned_scope(db, job)
        if scope is None and row is not None:
            raise ValueError('schedule has no pinned reduction input; pause it and register a new job for the attachment')
        if scope is not None and (tuple(scope) != (model,month) or row is None):
            raise ValueError('pinned reduction input does not match the scheduled model and usage month')
    if row is None:
        return None, None
    check_no_explicit_csv(args)
    evidence, payload = metadata(row), row[-1]
    if evidence['sha256'] != sha256(payload).hexdigest():
        raise ValueError('catalog reduction attachment fingerprint mismatch')
    if job is not None:
        evidence['schedule_job'] = job
    return evidence, payload


def verify_current(db, model, month, evidence):
    """Check the binding under the same writer lock as report publication."""
    row = registration(db, model, month)
    if evidence is None:
        if row is not None:
            raise ValueError('catalog reduction attached during build; rerun with that input')
    elif row is None or any(value != evidence.get(key) for key, value in metadata(row).items()):
        raise ValueError('catalog reduction attachment changed before publication')


def verify_archive(archive, evidence, inputs, policy, model, month):
    if evidence['model'] != model or evidence['month'] != month or evidence['usage_period'] != policy.mode:
        raise ValueError('catalog reduction input usage period or scope does not match the built model')
    if inputs.get('credits_sha256') != evidence['sha256']:
        raise ValueError('built archive reduction fingerprint does not match the catalog attachment')
    if 'adjustments.json' not in archive.namelist():
        raise ValueError('attached reduction input did not produce adjustment evidence')
