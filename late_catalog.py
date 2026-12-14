"""Checksum-bound local publication for a late input crossing saved usage months."""
import csv
from datetime import datetime
import json
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from io import BytesIO, TextIOWrapper
from zipfile import BadZipFile, ZipFile

import catalog_reductions
import completed_catalog
import scheduled_catalog
from cost_tables import check_month
from usage_period import Policy, site_hour

SCHEMA = 'workbench-late-input-plan-v1'
PROVENANCE_CHANGES = {'logical_rdw_sha256', 'logical_rdw_order', 'overlap_audit_file',
                      'catalog_reduction_input', 'catalog_late_input'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS late_input_batches (
          digest TEXT PRIMARY KEY, model TEXT NOT NULL, attempts INTEGER NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('running','failed','ok')),
          result TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS late_input_publications (
          model TEXT NOT NULL, month TEXT NOT NULL, published_at TEXT NOT NULL,
          batch TEXT NOT NULL REFERENCES late_input_batches(digest), PRIMARY KEY(model,month));
    """)


def later_recovery(db, model, month, earlier):
    return db.execute("""SELECT 1 FROM late_input_publications
                         WHERE model=? AND month=? AND published_at>?""",
                      (model, month, earlier)).fetchone() is not None


def arguments(commands):
    parser = commands.add_parser('late-inputs', help='review and atomically rebuild saved months affected by late data')
    actions = parser.add_subparsers(dest='late_action', required=True)
    review = actions.add_parser('plan', help='write file checksums and current publication fingerprints for review')
    review.add_argument('--start', required=True, help='first affected site-local hour')
    review.add_argument('--end', required=True, help='exclusive end of affected site-local hours')
    review.add_argument('model')
    review.add_argument('plan', type=Path)
    review.add_argument('builder_args', nargs='*')
    actions.add_parser('publish', help='publish all affected months from the reviewed plan').add_argument('plan', type=Path)
    actions.add_parser('retry', help='explicitly retry an unsuccessful publication of the same plan').add_argument('plan', type=Path)


def recipe(cwd, args):
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise ValueError('late-input plan requires an absolute builder working directory')
    if not isinstance(args, list) or not args or any(not isinstance(value, str) or '\x00' in value for value in args):
        raise ValueError('late-input plan requires ordinary Workbench builder arguments')
    end = args.index('--') if '--' in args else len(args)
    if any(value.split('=', 1)[0] in {'--o', '--ou', '--out'} for value in args[:end]):
        raise ValueError('the catalog manages builder --out')
    return completed_catalog.Recipe(dict(cwd=cwd, builder_args=json.dumps(args)))


def affected(db, model, policy, start, end):
    rows = db.execute("SELECT month,digest FROM reports WHERE model=? ORDER BY month", (model,)).fetchall()
    targets = {}
    for month, digest in rows:
        window = policy.window(month)
        if window.start < end and start < window.end:
            row = catalog_reductions.registration(db, model, month)
            targets[month] = dict(archive_sha256=digest, reduction_sha256=catalog_reductions.metadata(row)['sha256'] if row else None)
    return targets


def bounds(start, end):
    start, end = site_hour(start), site_hour(end)
    if start >= end:
        raise ValueError('late input bounds require an increasing site-local span')
    return start, end


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def make_plan(db, args):
    model, path = args.model, args.plan
    if not model.strip():
        raise ValueError('model name is required')
    start, end = bounds(args.start, args.end)
    cwd = str(Path.cwd())
    parsed = recipe(cwd, args.builder_args)
    model_path = completed_catalog.absolute(cwd, parsed.parsed['model'])
    if path.resolve() in {args.db, scheduled_catalog.lock_path(args.db), *(item.resolve() for item in parsed.inputs)}:
        raise ValueError('plan output collides with catalog or builder input')
    expected = {str(item): completed_catalog.fingerprint(item) for item in sorted(parsed.inputs)}
    policy = Policy(json.loads(model_path.read_bytes()))
    if completed_catalog.fingerprint(model_path) != expected[str(model_path)]:
        raise ValueError('model changed while preparing the late-input plan')
    targets = affected(db, model, policy, start, end)
    if not targets:
        raise ValueError('no saved usage months intersect the supplied late-input span')
    plan = dict(schema=SCHEMA, model=model, usage_period=policy.mode, start=start.isoformat(), end_exclusive=end.isoformat(),
                cwd=cwd, builder_args=args.builder_args, inputs=expected, targets=targets)
    with path.open('x', encoding='utf-8') as out:
        json.dump(plan, out, indent=2)
        out.write('\n')
    return dict(plan=str(path), plan_sha256=sha256(canonical(plan).encode()).hexdigest(), affected_months=list(targets))


def read_plan(path):
    data = json.loads(path.read_bytes(), object_pairs_hook=scheduled_catalog.unique_keys)
    fields = {'schema', 'model', 'usage_period', 'start', 'end_exclusive', 'cwd', 'builder_args', 'inputs', 'targets'}
    if not isinstance(data, dict) or data.keys() != fields or data['schema'] != SCHEMA:
        raise ValueError('use a reviewed Workbench late-input plan')
    if not isinstance(data['model'], str) or not data['model'].strip():
        raise ValueError('model name is required')
    bounds(data['start'], data['end_exclusive'])
    Policy(data)
    parsed = recipe(data['cwd'], data['builder_args'])
    if not isinstance(data['inputs'], dict) or any(
        not Path(path).is_absolute() or not isinstance(value, str) or not completed_catalog.DIGEST.fullmatch(value)
        for path, value in data['inputs'].items()
    ):
        raise ValueError('late-input plan requires absolute paths and their SHA-256 fingerprints')
    expected = {Path(path): digest for path, digest in data['inputs'].items()}
    if parsed.inputs != expected.keys():
        raise ValueError('late-input plan no longer names the exact builder files')
    if not isinstance(data['targets'], dict) or not data['targets']:
        raise ValueError('late-input plan has no saved months')
    for month, target in data['targets'].items():
        check_month(month)
        if (not isinstance(target, dict) or target.keys() != {'archive_sha256', 'reduction_sha256'} or
            not isinstance(target['archive_sha256'], str) or not completed_catalog.DIGEST.fullmatch(target['archive_sha256']) or
            (target['reduction_sha256'] is not None and
             (not isinstance(target['reduction_sha256'], str) or not completed_catalog.DIGEST.fullmatch(target['reduction_sha256'])))):
            raise ValueError('invalid late-input publication fingerprints')
    return data, parsed, expected


def check_current(db, plan):
    start, end = bounds(plan['start'], plan['end_exclusive'])
    current = affected(db, plan['model'], Policy(plan), start, end)
    if current != plan['targets']:
        raise ValueError('late-input plan is stale: an affected publication or reduction changed; prepare a new plan')


def previous(db, month, target):
    row = db.execute("SELECT payload,inputs FROM archives WHERE digest=?", (target['archive_sha256'],)).fetchone()
    if row is None:
        raise ValueError(f'{month}: the prior publication changed while rebuilding')
    raw, inputs = row
    if sha256(raw).hexdigest() != target['archive_sha256']:
        raise ValueError(f'{month}: original catalog archive fingerprint mismatch')
    with ZipFile(BytesIO(raw)) as archive:
        return json.loads(archive.read('capacity.json')), json.loads(inputs), detail(archive)


def evidence_rows(archive, name, time_field):
    if name not in archive.namelist():
        return set()
    with archive.open(name) as source:
        rows = csv.DictReader(TextIOWrapper(source, encoding='utf-8-sig', newline=''))
        return {(datetime.fromisoformat(row[time_field]), tuple(sorted(row.items()))) for row in rows}


def detail(archive):
    hourly = json.loads(archive.read('hourly-msu.json'))
    hours = {(series['cpc'], series['lpar'], site_hour(row['hour_local'])): row
             for series in hourly['series'] for row in series['hours']}
    return (hours, evidence_rows(archive, 'registrations.csv', 'usage_start_local'),
            evidence_rows(archive, 'intervals.csv', 'timestamp'))

def coverage(capacity):
    hours = {}
    for row in capacity['hours']:
        hour = site_hour(row['hour'])
        hours[row['cpc'], hour] = row
    missing = set()
    for row in capacity['missing']:
        for stamp in row['timestamps']:
            hour = datetime.fromisoformat(stamp).replace(minute=0, second=0, microsecond=0)
            missing.add((row['cpc'], row['lpar'], stamp, hour))
    return hours, missing


def compare(previous, candidate, plan, month, reduction):
    previous_capacity, previous_inputs, previous_detail = previous
    capacity, inputs, candidate_detail = candidate
    if Policy(previous_capacity).mode != plan['usage_period'] or Policy(capacity).mode != plan['usage_period']:
        raise ValueError(f'{month}: the approved usage period differs from the report')
    ignored = PROVENANCE_CHANGES | ({'credits_sha256'} if reduction else set())
    if ({k: v for k, v in previous_inputs.items() if k not in ignored} !=
        {k: v for k, v in inputs.items() if k not in ignored}):
        raise ValueError(f'{month}: the rebuilt model or auxiliary inputs differ from the prior report')
    old_credits = previous_inputs.get('credits_sha256')
    if old_credits is not None and inputs.get('credits_sha256') != old_credits:
        raise ValueError(f'{month}: the rebuilt reduction input differs from the prior report')
    old_attachment = previous_inputs.get('catalog_reduction_input')
    if old_attachment and (reduction is None or reduction['sha256'] != old_attachment['sha256']):
        raise ValueError(f'{month}: a prior pinned reduction input would be lost')
    window = Policy(plan).window(month)
    start, end = bounds(plan['start'], plan['end_exclusive'])
    old_hours, old_missing = coverage(previous_capacity)
    new_hours, new_missing = coverage(capacity)
    if old_hours.keys() != new_hours.keys() or new_missing - old_missing:
        raise ValueError(f'{month}: the late capture introduces gaps or changes modeled hours')
    repaired = old_missing - new_missing
    if any(not start <= gap[-1] < end for gap in repaired):
        raise ValueError(f'{month}: the late capture repairs intervals outside the approved span')
    for (cpc, hour), row in old_hours.items():
        if not start <= hour < end and new_hours[cpc, hour] != row:
            raise ValueError(f'{month}: the late capture changes capacity or product activity outside the approved span at {cpc}/{hour.isoformat()}')

    old_detail, old_registrations, old_intervals = previous_detail
    new_detail, new_registrations, new_intervals = candidate_detail
    if old_detail.keys() != new_detail.keys():
        raise ValueError(f'{month}: the late capture changes the writer roster or hourly time grid')
    for (cpc, lpar, hour), row in old_detail.items():
        after = new_detail[cpc, lpar, hour]
        if not start <= hour < end and after != row:
            raise ValueError(f'{month}: the late capture changes UTC, capacity or product evidence outside the approved span at {cpc}/{lpar}/{hour.isoformat()}')
        if row['hour_utc'] is not None and row['hour_utc'] != after['hour_utc']:
            raise ValueError(f'{month}: the late capture changes or loses a known UTC hour at {cpc}/{lpar}/{hour.isoformat()}')
        if any(row[key] is not None and after[key] is None for key in ('dispatch_msu_per_hour', 'raw_mean_lac_msu_per_hour')):
            raise ValueError(f'{month}: the late capture loses measured writer evidence at {cpc}/{lpar}/{hour.isoformat()}')
        if set(after['unknown_products']) - set(row['unknown_products']):
            raise ValueError(f'{month}: the late capture loses known product evidence at {cpc}/{lpar}/{hour.isoformat()}')
    for label, before, after in (('SMF 89 registration', old_registrations, new_registrations),
                                 ('RMF 70-1 interval', old_intervals, new_intervals)):
        if any(not start <= stamp < end for stamp, _ in before ^ after):
            raise ValueError(f'{month}: the late capture changes {label} evidence outside the approved span')

    def count(gaps):
        return sum(window.start <= hour < window.end for _, _, _, hour in gaps)
    return dict(previous_missing_intervals=count(old_missing), remaining_missing_intervals=count(new_missing), restored_intervals=count(repaired))

def stage(db, api, plan, digest, parsed, expected, work):
    name = plan['model']
    candidates, counts = {}, {}
    base = work / 'shared-report.zip'
    with completed_catalog.snapshot_files(parsed, expected) as args:
        for month, target in sorted(plan['targets'].items()):
            old = previous(db, month, target)
            reduction, csv = catalog_reductions.resolve(db, name, month, args)
            if csv is not None:
                report = work / f'{month}.zip'
                api.generate(report, args, csv, cwd=plan['cwd'])
            else:
                if not base.exists():
                    api.generate(base, args, cwd=plan['cwd'])
                report = base
            capacity, inputs = api.inspect_archive(report, name, month, reduction)
            with ZipFile(report) as archive:
                counts[month] = compare(old, (capacity, inputs, detail(archive)), plan, month, reduction)
            candidates[month] = report, inputs, reduction
    if not any(item['restored_intervals'] for item in counts.values()):
        raise ValueError('the approved input does not restore any missing interval in the affected months')
    evidence = dict(schema=SCHEMA, plan_sha256=digest, model=name, start=plan['start'], end_exclusive=plan['end_exclusive'],
                    usage_period=plan['usage_period'], previous_publications=plan['targets'], coverage=counts)
    prepared, shared = {}, None
    for month, (report, inputs, reduction) in candidates.items():
        if report == base:
            if shared is None:
                shared = api.archive_payload(report, inputs, late_input=evidence)
            payload = shared
        else:
            payload = api.archive_payload(report, inputs, reduction, evidence)
        prepared[month] = payload, reduction
    return prepared, counts


def publish(db, db_path, api, plan, parsed, expected, *, retry):
    digest = sha256(canonical(plan).encode()).hexdigest()
    name = plan['model']
    with scheduled_catalog.worker_lock(db_path) as held:
        if not held:
            raise ValueError('a catalog input worker is already running; retry this command after it finishes')
        with db:
            db.execute('BEGIN IMMEDIATE')
            prior = db.execute('SELECT attempts,status,result FROM late_input_batches WHERE digest=?', (digest,)).fetchone()
            if prior and prior[1] == 'ok':
                return dict(json.loads(prior[2]), status='already_ok')
            if retry and prior is None:
                raise ValueError('no unsuccessful attempt for this plan; publish it first')
            if prior and not retry:
                raise ValueError('this plan already has an unsuccessful attempt; run late-inputs retry')
            check_current(db, plan)
            attempt = prior[0] + 1 if prior else 1
            if prior and prior[1] == 'running':
                for month in plan['targets']:
                    api.store_failure(db, name, month, f'late-input attempt {prior[0]} interrupted before publication committed')
            db.execute("""INSERT INTO late_input_batches VALUES(?,?,?,'running','{}')
                          ON CONFLICT(digest) DO UPDATE SET attempts=excluded.attempts,status='running',result='{}'""",
                       (digest, name, attempt))
        try:
            with TemporaryDirectory(prefix='cost-analyzer-late-', ignore_cleanup_errors=True) as directory:
                prepared, counts = stage(db, api, plan, digest, parsed, expected, Path(directory))
            with db:
                db.execute('BEGIN IMMEDIATE')
                check_current(db, plan)
                published = {}
                moment = scheduled_catalog.wall_time().isoformat()
                for month, (payload, reduction) in prepared.items():
                    published[month] = api.store_archive(db, name, month, payload, reduction)
                    db.execute("""INSERT INTO late_input_publications VALUES(?,?,?,?)
                                  ON CONFLICT(model,month) DO UPDATE SET published_at=excluded.published_at,batch=excluded.batch""",
                               (name, month, moment, digest))
                api.remove_unpublished(db)
                result = dict(status='ok', attempts=attempt, plan_sha256=digest, published=published, coverage=counts)
                db.execute("UPDATE late_input_batches SET status='ok',result=? WHERE digest=?", (canonical(result), digest))
        except (ValueError, OSError, KeyError, BadZipFile, sqlite3.Error) as error:
            with db:
                db.execute('BEGIN IMMEDIATE')
                for month in plan['targets']:
                    api.store_failure(db, name, month, str(error))
                result = dict(status='failed', attempts=attempt, plan_sha256=digest, detail=str(error))
                db.execute("UPDATE late_input_batches SET status='failed',result=? WHERE digest=?", (canonical(result), digest))
        return result


def run(db, args, api):
    if args.late_action == 'plan':
        print(json.dumps(make_plan(db, args)))
        return 0
    plan, parsed, expected = read_plan(args.plan)
    result = publish(db, args.db, api, plan, parsed, expected, retry=args.late_action == 'retry')
    print(json.dumps(result))
    return int(result['status'] == 'failed')
