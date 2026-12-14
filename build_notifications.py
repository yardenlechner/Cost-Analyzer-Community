"""Local, opt-in model build completion inboxes stored in the catalog."""
from cost_tables import check_month

STATUSES = ('ok', 'failed', 'interrupted')
SOURCES = ('manual', 'scheduled')
FILTERS = ('model', 'month', 'status', 'source', 'job')
MAX_ID = 2**63 - 1


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS notification_subscriptions (
          name TEXT PRIMARY KEY, model TEXT NOT NULL, month TEXT,
          status TEXT CHECK(status IN ('ok','failed','interrupted')),
          source TEXT CHECK(source IN ('manual','scheduled')), job TEXT,
          enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
          CHECK(source IS NOT 'manual' OR (job IS NULL AND status IS NOT 'interrupted')));
        CREATE INDEX IF NOT EXISTS active_notification_model
          ON notification_subscriptions(model) WHERE enabled=1;
        CREATE TABLE IF NOT EXISTS notification_events (
          subscription TEXT NOT NULL REFERENCES notification_subscriptions(name),
          run_id INTEGER NOT NULL REFERENCES runs(id),
          status TEXT NOT NULL CHECK(status IN ('ok','failed','interrupted')),
          source TEXT NOT NULL CHECK(source IN ('manual','scheduled')),
          job TEXT, due TEXT, attempt INTEGER,
          PRIMARY KEY(subscription,run_id),
          CHECK((source='manual' AND job IS NULL AND due IS NULL AND attempt IS NULL AND status<>'interrupted') OR
                (source='scheduled' AND job IS NOT NULL AND due IS NOT NULL AND attempt IS NOT NULL AND attempt>0)));
    """)


def label(value, name, *, trimmed=True):
    if not isinstance(value, str) or not value.strip() or '\x00' in value or (trimmed and value != value.strip()):
        raise ValueError(f'{name} must be nonblank' + (' and trimmed' if trimmed else ''))
    return value


def subscription(db, name):
    row = db.execute('SELECT * FROM notification_subscriptions WHERE name=?', (name,)).fetchone()
    if row is None:
        raise ValueError('unknown notification subscription')
    return dict(row, enabled=bool(row['enabled']))


def subscriptions(db):
    for row in db.execute('SELECT * FROM notification_subscriptions ORDER BY name'):
        yield dict(row, enabled=bool(row['enabled']))


def subscribe(db, name, model, month=None, status=None, source=None, job=None):
    label(name, 'subscription name')
    label(model, 'model name', trimmed=False)
    if month is not None:
        check_month(month)
    if status is not None and status not in STATUSES:
        raise ValueError('invalid notification status')
    if source is not None and source not in SOURCES:
        raise ValueError('invalid notification source')
    if job is not None:
        label(job, 'schedule job')
    if job is not None or status == 'interrupted':
        if source == 'manual':
            raise ValueError('a schedule job or interrupted status requires scheduled completion')
        source = 'scheduled'
    filters = dict(model=model, month=month, status=status, source=source, job=job)
    with db:
        db.execute('BEGIN IMMEDIATE')
        prior = db.execute('SELECT * FROM notification_subscriptions WHERE name=?', (name,)).fetchone()
        if prior is None:
            db.execute('''INSERT INTO notification_subscriptions(name,model,month,status,source,job)
                          VALUES(:name,:model,:month,:status,:source,:job)''', dict(name=name, **filters))
        elif any(prior[key] != filters[key] for key in FILTERS):
            raise ValueError('subscription already exists with different filters; use a new name')
        else:
            db.execute('UPDATE notification_subscriptions SET enabled=1 WHERE name=?', (name,))
        return subscription(db, name)


def unsubscribe(db, name):
    with db:
        db.execute('UPDATE notification_subscriptions SET enabled=0 WHERE name=?', (name,))
        return subscription(db, name)


def enqueue(db, run_id, status, *, schedule=None):
    """Snapshot interested subscribers in the same transaction as the terminal run."""
    source = 'manual' if schedule is None else 'scheduled'
    job, due, attempt = (None, None, None) if schedule is None else schedule
    db.execute('''INSERT INTO notification_events(subscription,run_id,status,source,job,due,attempt)
                  SELECT s.name, r.id, :status, :source, :job, :due, :attempt
                  FROM runs AS r JOIN notification_subscriptions AS s ON s.model=r.model
                  WHERE r.id=:run AND s.enabled=1 AND (s.month IS NULL OR s.month=r.month)
                    AND (s.status IS NULL OR s.status=:status)
                    AND (s.source IS NULL OR s.source=:source) AND (s.job IS NULL OR s.job=:job)
                  ON CONFLICT(subscription,run_id) DO NOTHING''',
               dict(run=run_id, status=status, source=source, job=job, due=due, attempt=attempt))


def events(db, name, *, after=0, limit=None):
    if not 0 <= after <= MAX_ID:
        raise ValueError('after must be a nonnegative catalog run ID')
    if limit is not None and not 1 <= limit <= MAX_ID:
        raise ValueError('limit must be a positive integer')
    subscription(db, name)
    for row in db.execute('''SELECT e.subscription,e.run_id,r.model,r.month,
                                    strftime('%Y-%m-%dT%H:%M:%SZ', r.finished) AS finished_utc,
                                    e.status,e.source,e.job,e.due,e.attempt,
                                    CASE WHEN e.status='ok' THEN r.detail END AS digest,
                                    CASE WHEN e.status<>'ok' THEN r.detail END AS error
                             FROM notification_events AS e JOIN runs AS r ON r.id=e.run_id
                             WHERE e.subscription=? AND e.run_id>?
                             ORDER BY e.run_id LIMIT ?''', (name, after, -1 if limit is None else limit)):
        yield dict(row)
