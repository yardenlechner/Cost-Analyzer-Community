"""Build, index and recover monthly report archives in a local SQLite catalog."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import build_notifications
import catalog_reductions
from contract import month_key
from cost_tables import check_month
import scheduled_catalog
from usage_period import Policy

BUILDER = Path(__file__).resolve().with_name("cost_analyzer.py")


def initialize(db):
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS archives (
          digest TEXT PRIMARY KEY, payload BLOB NOT NULL, inputs TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reports (
          model TEXT NOT NULL, month TEXT NOT NULL, digest TEXT NOT NULL REFERENCES archives,
          PRIMARY KEY(model, month));
        CREATE TABLE IF NOT EXISTS runs (
          id INTEGER PRIMARY KEY, finished TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          model TEXT NOT NULL, month TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
    """)
    build_notifications.initialize(db)
    catalog_reductions.initialize(db)
    import late_catalog
    late_catalog.initialize(db)


def inspect_archive(source, name, month, reduction_input=None):
    with ZipFile(source) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError("damaged archive member " + bad)
        capacity = json.loads(archive.read("capacity.json"))
        policy = Policy(capacity)
        if not any(policy.key(h["hour"]) == month for h in capacity["hours"]):
            raise ValueError("requested usage month is outside the built model")
        inputs = json.loads(archive.read("input-digests.json"))
        archive.getinfo("summary.html")
        if reduction_input is not None:
            catalog_reductions.verify_archive(archive, reduction_input, inputs, policy, name, month)
    return capacity, inputs


def archive_payload(source, inputs, reduction_input=None, late_input=None):
    if reduction_input is not None or late_input is not None:
        with ZipFile(source, 'a', compression=ZIP_DEFLATED) as archive:
            if reduction_input is not None:
                archive.writestr(catalog_reductions.ARTIFACT, json.dumps(reduction_input, indent=2) + '\n')
                inputs['catalog_reduction_input'] = reduction_input
            if late_input is not None:
                archive.writestr('catalog-late-input.json', json.dumps(late_input, indent=2) + '\n')
                inputs['catalog_late_input'] = late_input
    raw = source.read_bytes()
    return sha256(raw).hexdigest(), raw, inputs


def store_archive(db, name, month, payload, reduction_input=None, finished=None):
    """Publish an already checked archive inside the caller's transaction."""
    digest, raw, inputs = payload
    catalog_reductions.verify_current(db, name, month, reduction_input)
    db.execute("INSERT OR IGNORE INTO archives VALUES(?,?,?)", (digest, raw, json.dumps(inputs)))
    db.execute("INSERT OR REPLACE INTO reports VALUES(?,?,?)", (name, month, digest))
    run = db.execute("INSERT INTO runs(model,month,status,detail) VALUES(?,?,'ok',?)", (name, month, digest)).lastrowid
    if finished is not None:
        finished(db, "ok", digest, run)
    else:
        build_notifications.enqueue(db, run, "ok")
    return digest


def remove_unpublished(db):
    db.execute("DELETE FROM archives WHERE digest NOT IN (SELECT digest FROM reports)")


def publish(db, name, month, source, *, finished=None, reduction_input=None):
    _, inputs = inspect_archive(source, name, month, reduction_input)
    payload = archive_payload(source, inputs, reduction_input)
    with db:
        db.execute('BEGIN IMMEDIATE')
        digest = store_archive(db, name, month, payload, reduction_input, finished)
        remove_unpublished(db)
    return digest


def store_failure(db, name, month, detail, finished=None):
    run = db.execute("INSERT INTO runs(model,month,status,detail) VALUES(?,?,'failed',?)",
                     (name, month, detail)).lastrowid
    if finished is not None:
        finished(db, "failed", detail, run)
    else:
        build_notifications.enqueue(db, run, "failed")


def record_failure(db, name, month, detail, *, finished=None):
    with db:
        store_failure(db, name, month, detail, finished)


def generate(report, args, reduction_payload=None, *, cwd=None):
    managed = ['--out', str(report)]
    if reduction_payload is not None:
        csv_path = report.with_suffix('.reductions.csv')
        csv_path.write_bytes(reduction_payload)
        managed += ['--reductions', str(csv_path)]
    args = list(args)
    insertion = args.index('--') if '--' in args else len(args)
    args[insertion:insertion] = managed
    result = subprocess.run([sys.executable, str(BUILDER), *args], capture_output=True, text=True, cwd=cwd)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "report generation failed")


def rebuild(db, name, month, args, *, cwd=None, finished=None, scheduled_job=None):
    check_month(month)
    if not name.strip():
        raise ValueError("model name is required")
    try:
        reduction_input, reduction_payload = catalog_reductions.resolve(db, name, month, args, job=scheduled_job)
        with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            report = Path(temp).resolve() / "report.zip"
            generate(report, args, reduction_payload, cwd=cwd)
            return publish(db, name, month, report, finished=finished, reduction_input=reduction_input)
    except (ValueError, OSError, KeyError, BadZipFile) as exc:
        record_failure(db, name, month, str(exc), finished=finished)
        if isinstance(exc, BadZipFile):
            raise ValueError(str(exc)) from exc
        raise

def export(db, name, month, dest):
    row = db.execute("SELECT digest, payload FROM reports JOIN archives USING(digest) "
                     "WHERE model=? AND month=?", (name, month)).fetchone()
    if row is None:
        raise ValueError("no published model for that month")
    digest, data = row
    if sha256(data).hexdigest() != digest:
        raise ValueError("archive fingerprint mismatch")
    with TemporaryDirectory(dir=dest.parent) as temp:
        staged = Path(temp) / "report.zip"
        staged.write_bytes(data)
        os.replace(staged,dest)
    return digest


def health(db, name, first, last):
    """Read current publications and completed runs from one catalog snapshot."""
    if not name.strip():
        raise ValueError("model name is required")
    check_month(first)
    check_month(last)
    if first > last:
        raise ValueError("first usage month must precede or equal last usage month")

    db.execute("BEGIN")
    db.row_factory = sqlite3.Row
    latest = {row["month"]: dict(row) for row in db.execute("""
        SELECT month, id, finished, status, detail FROM runs WHERE id IN (
            SELECT MAX(id) FROM runs WHERE model=? AND month BETWEEN ? AND ? GROUP BY month
        )
    """, (name, first, last))}
    for key in range(month_key(first), month_key(last) + 1):
        year, index = divmod(key, 12)
        month = f"{year:04d}-{index + 1:02d}"
        row = db.execute("""
            SELECT reports.digest, CASE WHEN typeof(payload)='blob' THEN payload END AS payload
            FROM reports LEFT JOIN archives USING(digest)
            WHERE model=? AND month=?
        """, (name, month)).fetchone()
        publication = "missing"
        if row is not None:
            valid = row["payload"] is not None and sha256(row["payload"]).hexdigest() == row["digest"]
            publication = "available" if valid else "damaged"
        yield dict(model=name, month=month, publication=publication,
                   digest=row["digest"] if row else None, latest_run=latest.get(month))


def schedule_arguments(commands):
    parser = commands.add_parser("schedule", help="persist and run local fixed-interval model builds")
    actions = parser.add_subparsers(dest="schedule_action", required=True)
    add = actions.add_parser("add", help="register an immutable JSON build recipe")
    add.add_argument("recipe", type=Path)
    actions.add_parser("list", help="show stored recipe paths, recurrence and next occurrence")
    history = actions.add_parser("history", help="show durable attempted occurrences and retries")
    history.add_argument("job", nargs="?")
    due = actions.add_parser("run-due", help="run the latest eligible occurrence per enabled schedule")
    retry = actions.add_parser("retry", help="retry an exact failed or interrupted occurrence")
    for action in (due,retry):
        action.add_argument("--at", help="override the UTC evaluation instant for a repeatable run")
    retry.add_argument("job")
    retry.add_argument("due", help="the attempted scheduled instant, with UTC offset")
    for name in ("pause", "resume"):
        actions.add_parser(name, help=f"{name} a saved job without changing its recipe").add_argument("job")


def run_schedule(db, args):
    db.row_factory = sqlite3.Row
    scheduled_catalog.initialize(db)
    action = args.schedule_action
    if action == "add":
        rows = [scheduled_catalog.add(db,args.recipe)]
    elif action == "list":
        rows = scheduled_catalog.schedules(db)
    elif action == "history":
        rows = scheduled_catalog.history(db,args.job)
    elif action in ("pause","resume"):
        rows = [scheduled_catalog.toggle(db,args.job,action == "resume")]
    else:
        moment = scheduled_catalog.utc(args.at) if args.at is not None else scheduled_catalog.wall_time()
        if action == "retry":
            rows = [scheduled_catalog.retry(db,args.db,args.job,scheduled_catalog.due_time(args.due),moment,rebuild)]
        else:
            rows = scheduled_catalog.due_jobs(db,args.db,moment,rebuild)
    for row in rows:
        print(json.dumps(row))
    return int(action in ("run-due","retry") and any(row.get("status") == "failed" for row in rows))


def completion_arguments(commands):
    parser = commands.add_parser('completion', help='accept checksum-bound input-completion receipts for registered jobs')
    actions = parser.add_subparsers(dest='completion_action', required=True)
    actions.add_parser('submit', help='record a receipt and run its first attempt').add_argument('receipt', type=Path)
    retry = actions.add_parser('retry', help='retry a failed or interrupted receipt against its original checksums')
    retry.add_argument('job')
    retry.add_argument('completion_id')
    actions.add_parser('history', help='inspect receipts and attempts').add_argument('job', nargs='?')


def run_completion(db, args):
    import completed_catalog as completion

    db.row_factory = sqlite3.Row
    scheduled_catalog.initialize(db)
    completion.initialize(db)
    if args.completion_action == 'history':
        for row in completion.history(db, args.job):
            print(json.dumps(row))
        return 0
    retry = args.completion_action == 'retry'
    if retry:
        receipt = completion.get_receipt(db, args.job, args.completion_id)
        if receipt is None:
            raise ValueError('unknown completion ID for this job')
    else:
        receipt = completion.admit(db, completion.read_receipt(args.receipt))
    row = completion.dispatch(db, args.db, receipt, rebuild, record_failure, retry=retry)
    print(json.dumps(row))
    return int(row['status'] == 'failed')


def notification_arguments(commands):
    parser = commands.add_parser("notify", help="manage local opt-in model-build completion inboxes")
    actions = parser.add_subparsers(dest="notify_action", required=True)
    add = actions.add_parser("subscribe", help="enable a named subscription for one catalog model")
    add.add_argument("name")
    add.add_argument("model")
    add.add_argument("--month", help="optionally match only this usage month")
    add.add_argument("--status", choices=build_notifications.STATUSES, help="optionally match only this outcome")
    add.add_argument("--source", choices=build_notifications.SOURCES, help="optionally match only this invocation type")
    add.add_argument("--job", help="optionally match only this schedule job")
    actions.add_parser("subscriptions", help="list local notification subscriptions")
    remove = actions.add_parser("unsubscribe", help="stop future deliveries while retaining prior messages")
    remove.add_argument("name")
    read = actions.add_parser("events", help="read one local inbox as JSON lines, in catalog run order")
    read.add_argument("name")
    read.add_argument("--after", type=int, default=0, metavar="RUN_ID", help="only read messages after this catalog run ID")
    read.add_argument("--limit", type=int, metavar="COUNT", help="maximum number of messages to print")


def run_notifications(db, args):
    db.row_factory = sqlite3.Row
    action = args.notify_action
    if action == "subscribe":
        rows = [build_notifications.subscribe(db, args.name, args.model, args.month, args.status, args.source, args.job)]
    elif action == "unsubscribe":
        rows = [build_notifications.unsubscribe(db, args.name)]
    elif action == "subscriptions":
        rows = build_notifications.subscriptions(db)
    else:
        rows = build_notifications.events(db, args.name, after=args.after, limit=args.limit)
    for row in rows:
        print(json.dumps(row))


def reduction_arguments(commands):
    parser = commands.add_parser('reduction', help='manage immutable model/usage-month reduction inputs')
    actions = parser.add_subparsers(dest='reduction_action', required=True)
    attach = actions.add_parser('attach', help='store a validated Workbench reduction CSV by model and usage month')
    attach.add_argument('model')
    attach.add_argument('month')
    attach.add_argument('csv', type=Path)
    attach.add_argument('--usage-period', choices=('calendar','bmc'), required=True)
    actions.add_parser('list', help='list model/month reduction attachments').add_argument('--model')


def run_reduction(db, args):
    if args.reduction_action == 'attach':
        rows = [catalog_reductions.attach(db, args.model, args.month, args.usage_period, args.csv)]
    else:
        rows = catalog_reductions.listing(db, args.model)
    for row in rows:
        print(json.dumps(row))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    build = commands.add_parser("build")
    extract = commands.add_parser("export")
    for command in (build, extract):
        command.add_argument("name")
        command.add_argument("month")
    build.add_argument("arguments", nargs=argparse.REMAINDER)
    extract.add_argument("destination", type=Path)
    commands.add_parser("list")
    commands.add_parser("history")
    monitor = commands.add_parser("health", help="check publications and latest runs over inclusive usage months")
    monitor.add_argument("name")
    monitor.add_argument("first", metavar="FIRST_YYYY-MM")
    monitor.add_argument("last", metavar="LAST_YYYY-MM")
    compare = commands.add_parser("compare", help="export an offline comparison of saved usage months")
    compare.add_argument("name")
    compare.add_argument("destination", type=Path)
    compare.add_argument("--month", action="append", default=[], help="include a saved usage month (repeatable)")
    schedule_arguments(commands)
    completion_arguments(commands)
    notification_arguments(commands)
    reduction_arguments(commands)
    import late_catalog
    late_catalog.arguments(commands)
    args = parser.parse_args()
    args.db = args.db.resolve()
    if args.action == "health":
        with closing(sqlite3.connect(args.db.as_uri() + '?mode=ro', uri=True, timeout=30)) as db:
            for item in health(db, args.name, args.first, args.last):
                print(json.dumps(item))
        return 0
    if args.action == "compare":
        from saved_month_comparison import write_comparison
        protected = {args.db, scheduled_catalog.lock_path(args.db)}
        protected.update(Path(str(args.db) + suffix) for suffix in ('-wal', '-shm', '-journal'))
        if args.destination.resolve() in protected:
            raise ValueError("output collides with catalog")
        with closing(sqlite3.connect(args.db.as_uri() + '?mode=ro', uri=True, timeout=30)) as db:
            print(write_comparison(db, args.name, args.month, args.destination))
        return 0
    with closing(sqlite3.connect(args.db, timeout=30)) as db:
        initialize(db)
        if args.action == "build":
            print(rebuild(db,args.name,args.month,args.arguments))
        elif args.action == "export":
            if args.destination.resolve() in {args.db,scheduled_catalog.lock_path(args.db)}:
                raise ValueError("output collides with catalog")
            print(export(db,args.name,args.month,args.destination))
        elif args.action == "schedule":
            return run_schedule(db,args)
        elif args.action == 'completion':
            return run_completion(db,args)
        elif args.action == "notify":
            return run_notifications(db,args)
        elif args.action == 'reduction':
            return run_reduction(db,args)
        elif args.action == 'late-inputs':
            return late_catalog.run(db, args, sys.modules[__name__])
        else:
            db.row_factory = sqlite3.Row
            query = ("SELECT model,month,digest,inputs FROM reports JOIN archives USING(digest) ORDER BY model,month"
                     if args.action == "list" else "SELECT * FROM runs ORDER BY id")
            for row in db.execute(query):
                item = dict(row)
                if "inputs" in item:
                    item["inputs"] = json.loads(item["inputs"])
                print(json.dumps(item))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, sqlite3.Error) as exc:
        sys.exit(str(exc))
