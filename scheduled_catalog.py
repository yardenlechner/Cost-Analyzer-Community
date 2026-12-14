"""Persist and dispatch fixed-interval model catalog schedules on a local host."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3

import build_notifications
import catalog_reductions
from cost_tables import check_month

MINUTE = timedelta(minutes=1)


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS schedules (
          job TEXT PRIMARY KEY, model TEXT NOT NULL, month TEXT NOT NULL,
          first_due TEXT NOT NULL, every_minutes INTEGER NOT NULL CHECK(every_minutes > 0),
          cwd TEXT NOT NULL, builder_args TEXT NOT NULL, next_due TEXT NOT NULL,
          enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)));
        CREATE UNIQUE INDEX IF NOT EXISTS active_schedule_target
          ON schedules(model,month) WHERE enabled = 1;
        CREATE TABLE IF NOT EXISTS schedule_attempts (
          job TEXT NOT NULL REFERENCES schedules, due TEXT NOT NULL, attempt INTEGER NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('running','ok','failed','interrupted')),
          evaluated_at TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
          coalesced INTEGER NOT NULL, detail TEXT, catalog_run INTEGER REFERENCES runs,
          PRIMARY KEY(job,due,attempt));
    """)
    catalog_reductions.initialize_schedules(db)


def utc(value):
    if not isinstance(value, str) or value.strip() != value:
        raise ValueError("supply an ISO timestamp with an explicit UTC offset")
    try:
        stamp = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        if stamp.utcoffset() is None:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("supply an ISO timestamp with an explicit UTC offset") from exc


def wall_time():
    return datetime.now(timezone.utc)


def due_time(value):
    instant = utc(value)
    if instant.second or instant.microsecond:
        raise ValueError("first due time and retry occurrence must align to a whole UTC minute")
    return instant


def unique_keys(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate key in schedule recipe")
    return result


def recipe(path):
    path = Path(os.path.abspath(path))
    data = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    required = {"job", "model", "month", "first_due", "every_minutes", "builder_args"}
    if not isinstance(data, dict) or data.keys() != required:
        raise ValueError("schedule recipe requires job, model, month, first_due, every_minutes and builder_args")
    for key in ("job", "model"):
        name = data[key]
        if not isinstance(name, str) or not name or name.strip() != name or "\x00" in name:
            raise ValueError(f"schedule {key} must be nonblank and trimmed")
    check_month(data["month"])
    minutes = data["every_minutes"]
    if type(minutes) is not int or not 1 <= minutes <= 525600:
        raise ValueError("every_minutes must be an integer from 1 to 525600")
    start = due_time(data["first_due"])
    try:
        start + minutes * MINUTE
    except OverflowError as exc:
        raise ValueError("first_due leaves no room for recurrence") from exc
    args = data["builder_args"]
    if not isinstance(args, list) or not args or any(not isinstance(arg, str) or "\x00" in arg for arg in args):
        raise ValueError("builder_args must be a nonempty list of cost_analyzer arguments")
    if any(arg.split("=", 1)[0] in {"--o", "--ou", "--out"} for arg in args):
        raise ValueError("the catalog manages builder --out; do not supply it in builder_args")
    return dict(data, cwd=str(path.parent), first_due=start.isoformat())


def add(db, path):
    data = recipe(path)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM schedules WHERE job=?", (data["job"],)).fetchone():
            raise ValueError("schedule job already exists")
        check_target(db, data)
        db.execute("""INSERT INTO schedules(job,model,month,first_due,every_minutes,cwd,builder_args,next_due)
                      VALUES(:job,:model,:month,:first_due,:every_minutes,:cwd,:builder_args,:first_due)""",
                   dict(data, builder_args=json.dumps(data["builder_args"])))
        catalog_reductions.pin(db, data['job'], data['model'], data['month'], data['builder_args'])
    return schedule_data(db, get_job(db, data["job"]))


def check_target(db, target):
    if db.execute("SELECT job FROM schedules WHERE enabled=1 AND model=? AND month=? AND job<>?",
                  (target["model"],target["month"],target["job"])).fetchone():
        raise ValueError("another enabled schedule already targets this model and usage month")


def get_job(db, job):
    row = db.execute("SELECT * FROM schedules WHERE job=?", (job,)).fetchone()
    if row is None:
        raise ValueError("unknown schedule job")
    return row


def schedule_data(db, row):
    result = dict(row)
    result["builder_args"] = json.loads(row["builder_args"])
    result["enabled"] = bool(row["enabled"])
    attachment = catalog_reductions.schedule_input(db, row['job'])
    if attachment is not None:
        result['reduction_input'] = attachment
    return result


def schedules(db):
    return [schedule_data(db,row) for row in db.execute("SELECT * FROM schedules ORDER BY job")]


def toggle(db, job, enabled):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = get_job(db,job)
        if enabled:
            check_target(db,row)
        db.execute("UPDATE schedules SET enabled=? WHERE job=?", (enabled,job))
    return schedule_data(db,get_job(db,job))


def history(db, job=None):
    query = """SELECT a.*,s.model,s.month FROM schedule_attempts AS a JOIN schedules AS s USING(job)"""
    values = ()
    if job is not None:
        get_job(db,job)
        query += " WHERE job=?"
        values = (job,)
    return [dict(row) for row in db.execute(query+" ORDER BY a.rowid", values)]


def lock_path(path):
    path = Path(path).resolve()
    return path.with_name(path.name + ".schedule-lock.sqlite").resolve()


@contextmanager
def worker_lock(path):
    """A separate SQLite writer lock allows catalog reads and durable attempts while building."""
    with closing(sqlite3.connect(lock_path(path), timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if str(exc) != "database is locked":
                raise
            yield False
        else:
            try:
                yield True
            finally:
                db.rollback()


def recover_interrupted(db):
    # Only the worker holding the coordination lock can prove no other worker is still publishing.
    with db:
        db.execute("BEGIN IMMEDIATE")
        abandoned = db.execute("""SELECT a.job,a.due,a.attempt,s.model,s.month FROM schedule_attempts AS a
                                  JOIN schedules AS s USING(job) WHERE a.status='running' ORDER BY a.started_at""").fetchall()
        for row in abandoned:
            error = "scheduled worker interrupted before publication committed"
            run = db.execute("INSERT INTO runs(model,month,status,detail) VALUES(?,?,'failed',?)",
                             (row["model"],row["month"],error)).lastrowid
            finalize(db, row["job"], row["due"], row["attempt"], "interrupted", error, run)


def finalize(db, job, due, attempt, status, detail, catalog_run):
    cursor = db.execute("""UPDATE schedule_attempts SET status=?,detail=?,catalog_run=?,finished_at=?
                           WHERE job=? AND due=? AND attempt=? AND status='running'""",
                        (status,detail,catalog_run,wall_time().isoformat(),job,due,attempt))
    if cursor.rowcount != 1:
        raise sqlite3.IntegrityError("the scheduled attempt was not in progress during publication")
    build_notifications.enqueue(db, catalog_run, status, schedule=(job, due, attempt))


def claim(db, job, due, ordinal, evaluated_at, coalesced):
    db.execute("""INSERT INTO schedule_attempts(job,due,attempt,status,evaluated_at,started_at,coalesced)
                  VALUES(?,?,?,'running',?,?,?)""",
               (job,due,ordinal,evaluated_at.isoformat(),wall_time().isoformat(),coalesced))


def execute(db, rebuild, row, due, ordinal):
    def finished(connection, status, detail, catalog_run):
        finalize(connection,row["job"],due,ordinal,status,detail,catalog_run)

    try:
        rebuild(db,row["model"],row["month"],json.loads(row["builder_args"]),cwd=row["cwd"],finished=finished,
                scheduled_job=row["job"])
    except (ValueError, OSError, KeyError):
        # Expected build errors are journaled by the normal catalog builder. Do not hide storage failures.
        pass
    attempted = db.execute("""SELECT * FROM schedule_attempts WHERE job=? AND due=? AND attempt=?""",
                           (row["job"],due,ordinal)).fetchone()
    if attempted["status"] == "running":
        raise sqlite3.IntegrityError("the builder did not finalize the scheduled attempt")
    return dict(attempted, model=row["model"], month=row["month"])


def due_jobs(db, path, moment, rebuild):
    with worker_lock(path) as held:
        if not held:
            return [{"status":"busy"}]
        recover_interrupted(db)
        jobs = db.execute("SELECT job FROM schedules WHERE enabled=1 AND next_due<=? ORDER BY next_due,job",
                          (moment.isoformat(),)).fetchall()
        results = []
        for entry in jobs:
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = get_job(db,entry["job"])
                start = utc(row["next_due"])
                if not row["enabled"] or start > moment:
                    continue
                interval = row["every_minutes"] * MINUTE
                missed = (moment - start) // interval
                due = start + missed * interval
                try:
                    following = (due + interval).isoformat()
                except OverflowError as exc:
                    raise ValueError("schedule recurrence would exceed the supported calendar") from exc
                db.execute("UPDATE schedules SET next_due=? WHERE job=?", (following,row["job"]))
                claim(db,row["job"],due.isoformat(),1,moment,missed)
            results.append(execute(db,rebuild,row,due.isoformat(),1))
        return results


def retry(db, path, job, due, moment, rebuild):
    from late_catalog import later_recovery

    if due > moment:
        raise ValueError("cannot retry an occurrence before its scheduled instant")
    due = due.isoformat()
    with worker_lock(path) as held:
        if not held:
            return {"status":"busy"}
        recover_interrupted(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = get_job(db,job)
            prior = db.execute("SELECT attempt,status,started_at FROM schedule_attempts WHERE job=? AND due=? ORDER BY attempt DESC LIMIT 1",
                               (job,due)).fetchone()
            if prior is None:
                raise ValueError("no attempted occurrence at that scheduled instant")
            if prior["status"] == "ok":
                return {"job":job,"due":due,"status":"already_ok"}
            if not row["enabled"]:
                raise ValueError("resume the schedule before retrying an occurrence")
            if later_recovery(db, row['model'], row['month'], prior['started_at']):
                return {"job":job,"due":due,"status":"superseded"}
            if db.execute("""SELECT 1 FROM schedule_attempts AS a JOIN schedules AS s USING(job)
                             WHERE s.model=? AND s.month=? AND a.due>? AND a.status='ok'""",
                          (row["model"],row["month"],due)).fetchone():
                return {"job":job,"due":due,"status":"superseded"}
            ordinal = prior["attempt"] + 1
            claim(db,job,due,ordinal,moment,0)
        return execute(db,rebuild,row,due,ordinal)
