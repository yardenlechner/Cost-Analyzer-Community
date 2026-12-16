"""Incremental local SMF Parquet archive for SMF captures."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager, ExitStack
import csv
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby
from math import gcd
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import analyze
import attribution
from cost_analyzer import HEADERS, diagnostic
import licensing
import model_commands
import monthly
import mvm
from usage_period import Policy
from overlap_inputs import tally
import smf30
import smf70
import smf72
import smf89
import smf_encoding
import smf_intake


FRAMINGS = smf_intake.FRAMINGS
ENCODINGS = ("auto", *smf_encoding.ENCODINGS)
MAX_TERMINATIONS = 5000
SUPPORTED = {"70-1", "30-2", "30-3", "30-4", "30-5", "72-3", "89-1"}
AUTO_WARNING = "Auto uses CP037. Encoding suggestions are informational. Select a different code page if needed."


def intake_options(framing, encoding):
    if framing not in FRAMINGS or encoding not in ENCODINGS:
        raise ValueError("invalid SMF intake options")
    return dict(framing=framing, encoding="cp037" if encoding == "auto" else encoding,
                warning=AUTO_WARNING if encoding == "auto" else "")


@contextmanager
def _input_number(number):
    try:
        yield
    except smf_intake.IntakeError as exc:
        raise smf_intake.IntakeError(f"Input {number}, {exc}") from None


def _label(key):
    kind, subtype = key
    return str(kind) if subtype is None else f"{kind}-{subtype}"


def _decode_reason(error):
    # Never echo identifiers, paths, or raw decoder exceptions into Studio.
    reason = str(error)
    if reason.startswith(("cannot identify CPC", "no supplied identity")):
        return "Writer identity unavailable. Supply a complete SID map."
    if reason.startswith("conflicting SMF 70-1"):
        return "Conflicting SMF 70-1 writer. Check duplicate intervals and the SID map."
    if isinstance(error, UnicodeError):
        return "Text decoding failed. Check the selected code page."
    if reason.startswith("unsupported legacy SMF70LAC"):
        return "Unsupported legacy LAC semantics. Supply current RMF 70-1 data."
    if "reassembly" in reason or "split RMF" in reason:
        return "Cannot assemble the RMF record. Supply complete logical records."
    return "Unsupported or malformed record layout. Check the directory and section bounds."


def _metrics():
    return dict(decoded=Counter(), rows=Counter(), issues={})


def _measure(metrics, label, rows, issue=None):
    if rows:
        metrics["decoded"][label] += 1
        metrics["rows"][label] += rows
    if issue:
        metrics["issues"].setdefault(label, issue)


def _summarize_members(stats, metrics):
    combined = _metrics()
    for member in stats["members"]:
        data = metrics[member["member"]]
        member.update(data)
        combined["decoded"].update(data["decoded"])
        combined["rows"].update(data["rows"])
        for label, issue in data["issues"].items():
            combined["issues"].setdefault(label, issue)
    if stats.get("incomplete_split_records"):
        combined["issues"].setdefault("70-1", "Incomplete RMF splits in this input.")
    stats.update(combined)
    for item in [stats, *stats["members"]]:
        unsupported = dict(item["unknown"])
        unsupported.update({k: v for k, v in item["types"].items() if k not in SUPPORTED})
        item["unsupported"] = unsupported
        item["supported"] = item["records"] - sum(unsupported.values())


def inspect_inputs(inputs, framing="auto", encoding="auto"):
    """Dry-run supported decoders without creating a store or assuming a SID map."""
    summary = intake_options(framing, encoding)
    files = []
    combinations = expanded = 0
    for number, path in enumerate(inputs, 1):
        stats, metrics = {}, {}
        probe = smf_encoding.Probe()
        assembler = smf70.SampleAssembler()
        with _input_number(number), smf_encoding.use(summary["encoding"]):
            for record in smf_intake.stream(path, framing=framing, stats=stats, expanded_before=expanded):
                member = stats["member"]
                if member not in metrics:
                    metrics[member] = _metrics()
                key = smf_intake._header(record)[:2]
                label = _label(key)
                if label not in SUPPORTED or not smf_intake.known_layout(record, *key):
                    continue
                probe.observe(record)
                try:
                    rows, issue = _process_record(record, key, assembler)
                except (ValueError, IndexError, ArithmeticError) as exc:
                    rows, issue = 0, _decode_reason(exc)
                if issue:
                    issue = f"Byte offset {stats['offset']}. {issue}"
                _measure(metrics[member], label, rows, issue)
        incomplete = assembler.finish()
        if incomplete:
            stats["incomplete_split_records"] = incomplete
        expanded += stats["expanded"]
        combinations += sum(len(item["types"]) for item in stats["members"])
        if combinations > 65536:
            raise smf_intake.IntakeError("Too many SMF type combinations for one preview. Select fewer files.")
        _summarize_members(stats, metrics)
        files.append(dict(stats, **probe.result()))
    return dict(summary, files=files)


def _process_record(record, key, assembler, db=None, origin=None, writers=None, counts=None):
    """Apply the same field checks in a dry run and when writing the archive."""
    if key in ((30, 4), (30, 5)):
        if _record_termination(db, record, key[1]):
            return 1, None
        return 0, "Ending identification unavailable. Check the identification section and timestamp."
    produced, issue = 0, None
    for family, row in _decode(record, assembler, db, origin):
        if writers is not None:
            writers[family].writerow(row)
            counts[family] += 1
        produced += 1
        if family == "workloads":
            if row[smf72.COLUMNS.index("tcb_su")] is None or row[smf72.COLUMNS.index("srb_su")] is None:
                issue = "Period decoded but service units unavailable. Check RMF activity flags."
        elif family == "jobs":
            if row[smf30.FIELDS.index("step_cpu_seconds")] is None or row[smf30.FIELDS.index("step_srb_seconds")] is None:
                issue = "Job decoded but a CPU timer is unavailable. Check timer flags."
    if not produced and key in ((30, 2), (30, 3)):
        issue = "No processor accounting section. Check for continuation records."
    return produced, issue


VERSION = "site-parquet-1"
TIME = dict(intervals="timestamp", jobs="interval_start_local",
            workloads="interval_start_local", registrations="usage_start_local")
SCHEMA = """
CREATE TABLE IF NOT EXISTS scope (metadata TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (digest TEXT PRIMARY KEY, metadata TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen (digest BLOB PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS unresolved (digest BLOB PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS writers (
    cpc TEXT, lpar TEXT, start TEXT, origin TEXT, PRIMARY KEY(cpc,lpar,start)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS terminations (
    stamp TEXT NOT NULL, sid TEXT NOT NULL, job TEXT NOT NULL, job_id TEXT NOT NULL,
    step TEXT NOT NULL, subtype INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS termination_time ON terminations(stamp);
CREATE TABLE IF NOT EXISTS parts (path TEXT PRIMARY KEY, family TEXT, month TEXT);
"""


@contextmanager
def _engine():
    try:
        import duckdb
    except ImportError as exc:
        raise ValueError("install duckdb to use the site store") from exc
    config = {"threads": 2, "memory_limit": "512MB", "preserve_insertion_order": False}
    try:
        with closing(duckdb.connect(config=config)) as engine:
            yield engine
    except duckdb.Error as exc:
        raise ValueError(f"site store Parquet error: {exc}") from exc


def check_history_engine():
    """Probe the running interpreter without opening a store or reading any capture."""
    with _engine() as engine:
        engine.execute("SELECT 1").fetchone()


def _root(path):
    path = Path(path).resolve()
    # DuckDB expands globs even when the filename is a bound parameter.
    if any(char in str(path) for char in "*?["):
        raise ValueError("choose a store path without glob characters")
    return path


def _fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _inventory(db):
    row = db.execute("SELECT metadata FROM scope").fetchone()
    if not row:
        raise ValueError("no committed capture")
    info = json.loads(row[0])
    if info["version"] != VERSION:
        raise ValueError("unsupported site store version")
    counts = Counter(dict.fromkeys(HEADERS, 0))
    by_type, physical, jobs = Counter(), Counter(), Counter()
    uncounted = set()
    skipped = Counter()
    sources = []
    for (metadata,) in db.execute("SELECT metadata FROM sources ORDER BY rowid"):
        entry = json.loads(metadata)
        sources.append(entry)
        counts.update(entry["counts"])
        jobs.update(entry.get("job_rows", {}))
        skipped.update(entry.get("unknown_unique", {}))
        for item in entry["physical_by_type"]:
            physical[item["type"], item["subtype"]] += item["records"]
        for item in entry["unique_by_type"]:
            if "job_rows" not in entry and item["type"] == 30 and item["subtype"] in (2, 3):
                uncounted.add(item["subtype"])
            by_type[item["type"], item["subtype"]] += item["records"]
    # Source counts describe the original import. Complete replays can resolve
    # earlier fragments. Older catalogs have only the source metadata.
    if "incomplete_split_records" in counts and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='unresolved'").fetchone():
        counts["incomplete_split_records"] = db.execute("SELECT count(*) FROM unresolved").fetchone()[0]
    endings = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='terminations'").fetchone():
        endings = dict(db.execute("SELECT subtype, count(*) FROM terminations GROUP BY subtype"))
    # Physical input includes overlapping captures, while decoding is per
    # unique contribution. Multiple split pieces give one capacity interval.
    stages = []
    for row in tally(physical):
        kind, subtype = key = row["type"], row["subtype"]
        decoded = stored = 0
        if key == (70, 1):
            decoded = by_type[key] - skipped[_label(key)] - counts["incomplete_split_records"]
            stored = counts["intervals"]
        elif key in ((72, 3), (89, 1)):
            decoded = by_type[key] - skipped[_label(key)]
            stored = counts["workloads" if kind == 72 else "registrations"]
        elif kind == 30 and subtype in (4, 5):
            decoded = stored = endings.get(subtype, 0)
        elif kind == 30 and subtype in (2, 3):
            decoded = stored = None if subtype in uncounted else jobs[_label(key)]
        stages.append(dict(type=kind, subtype=subtype, observed=row["records"],
                           decoded=decoded, stored=stored, selected=None, displayed=None))
    return dict(info, counts=dict(counts), sources=sources, unique_by_type=tally(by_type), stages=stages)


def _read_terminations(db, info, window):
    """Report store-wide decoding coverage separately from the selected local window."""
    observed = sum(row["records"] for row in info["unique_by_type"]
                   if row["type"] == 30 and row["subtype"] in (4, 5))
    available = selected = 0
    selected_by_type = {}
    rows = []
    # Catalogs written before ending details were retained have inventory only.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='terminations'").fetchone():
        available = selected = db.execute("SELECT count(*) FROM terminations").fetchone()[0]
        where, bounds = "", ()
        if window:
            where = " WHERE stamp >= ? AND stamp < ?"
            bounds = tuple(licensing.local_time(window[key]).isoformat() for key in ("start", "end"))
        selected_by_type = dict(db.execute(
            "SELECT subtype, count(*) FROM terminations" + where + " GROUP BY subtype", bounds))
        selected = sum(selected_by_type.values())
        cursor = db.execute("SELECT stamp, sid, job, job_id, step, subtype FROM terminations" +
                            where + " ORDER BY stamp, rowid LIMIT ?", (*bounds, MAX_TERMINATIONS))
        fields = [field[0] for field in cursor.description]
        rows = [dict(zip(fields, row)) for row in cursor]
    return dict(terminationSelection=selected_by_type, terminations=rows, terminationsTruncated=selected > len(rows),
                terminationInventory=observed, terminationAvailable=available, terminationCount=selected)


def _snapshot(root, *, endings=None, window=None):
    index = root / "catalog.sqlite"
    if not index.is_file():
        raise ValueError("site store not found")
    with closing(sqlite3.connect(index)) as db:
        db.execute("BEGIN")
        info = _inventory(db)
        if endings is not None:
            endings.update(_read_terminations(db, info, window))
        return info, db.execute("SELECT path,family,month FROM parts").fetchall()


def inventory(root):
    """Return a committed snapshot of source, record and decoded row counts."""
    return _snapshot(_root(root))[0]


def _service_seconds(record, rows):
    """Optional per-period GP observations, independent of capacity reconciliation."""
    unknown = [None] * len(rows)
    if not rows:
        return unknown
    first = rows[0]
    if (first["class_type"] != "service" or smf72.name(record[18:22]) != "RMF"
            or not first["policy_available"] or not first["activity_available"]
            or not all(first[field] for field in ("policy", "class_name", "workload"))
            or not 1 <= len(rows) <= 8
            or {row["period"] for row in rows} != set(range(1, len(rows) + 1))):
        return unknown
    try:
        attribution.interval_id(record, first["sid"], datetime.fromisoformat(first["interval_start_local"]),
                                timedelta(milliseconds=first["duration_ms"]))
        control = attribution.section_bytes(record, 1, 248)
        # Validate the whole directory before retaining any part of a class.
        measured = attribution.class_period_seconds(record, rows, control, require_measured=True)
        return [float(seconds) for _, seconds in measured]
    except ValueError:
        return unknown


def _record_termination(db, record, subtype):
    """Keep identification only. Ending counters overlap the 30-2/3 intervals."""
    if len(record) < 64:
        return
    try:
        start, end = smf30.section(record, 32, 40)
        ident = record[start:end]
        stamp = smf30.stamp(record[10:14], record[6:10])
        sid, job = smf30.text(record[14:18]), smf30.text(ident[:8])
        step, job_id = smf30.text(ident[16:24]), smf30.text(ident[32:40])
    except ValueError:
        # Keep the record in inventory even when it has no usable identification.
        return
    if sid and (job or job_id):
        if db is not None:
            db.execute("INSERT INTO terminations VALUES (?,?,?,?,?,?)",
                       (stamp, sid, job, job_id, step, subtype))
        return True


def _decode(record, assembler, db, origin):
    kind = record[5]
    if kind == 70:
        sample = assembler.feed(record)
        if sample:
            key = sample.cpc, sample.lpar, sample.start.isoformat()
            try:
                if db is not None:
                    db.execute("INSERT INTO writers VALUES (?,?,?,?)", (*key, origin))
            except sqlite3.IntegrityError as exc:
                first = db.execute("SELECT origin FROM writers WHERE cpc=? AND lpar=? AND start=?", key)
                raise ValueError(f"conflicting SMF 70-1 writer {key}, first at {first.fetchone()[0]}") from exc
            yield "intervals", (*key, sample.r4ha, sample.duration.total_seconds())
    elif kind == 30:
        job = smf30.parse_record(record)
        if job:
            yield "jobs", tuple(job[k] for k in smf30.FIELDS)
    elif kind == 72:
        rows = smf72.parse_record(record)
        for workload, seconds in zip(rows, _service_seconds(record, rows)):
            yield "workloads", (*[workload[k] for k in smf72.COLUMNS], seconds)
    elif kind == 89:
        for row in smf89.rows(record):
            yield "registrations", row


def _append(db, path, mapping, writers, progress, options, expanded_before):
    stats, metrics = {}, {}
    input_size = path.stat().st_size
    reported = 0
    digest = sha256()
    size = 0
    counts = Counter(records_read=0, physical_input_records=0, overlapping_duplicate_records=0)
    physical, unique, job_rows = Counter(), Counter(), Counter()
    assembler = smf70.SampleAssembler(mapping)
    unknown_unique = Counter()

    def emit(stage):
        nonlocal reported
        if progress:
            # ZIP members may be listed out of physical order.
            consumed = input_size if stage in ("staged", "duplicate") else stats.get("input_bytes", size)
            reported = max(reported, min(input_size, consumed))
            progress(dict(stage=stage, name=path.name, bytes=reported, records=counts["physical_input_records"]))

    emit("input")
    with ExitStack() as stack:
        if options:
            records = smf_intake.stream(path, framing=options["framing"], stats=stats, expanded_before=expanded_before)
            stack.enter_context(closing(records))
        else:
            records = smf70.iter_records(stack.enter_context(path.open("rb")))
        for number, record in enumerate(records, 1):
            digest.update(record)
            size += len(record)
            counts["physical_input_records"] += 1
            if number % 10000 == 0:
                emit("reading")
            if options:
                # Unsubtyped records can carry arbitrary payload in bytes 22:24.
                key = smf_intake._header(record)[:2]
            else:
                key = record[5], int.from_bytes(record[22:24], "big") if len(record) >= 24 else None
            if options and stats["member"] not in metrics:
                metrics[stats["member"]] = _metrics()
            physical[key] += 1
            identity = sha256(record).digest()
            if db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (identity,)).rowcount:
                unique[key] += 1
                counts["records_read"] += 1
                if not smf_intake.known_layout(record, *key):
                    unknown_unique[_label(key)] += 1
                    continue
            else:
                counts["overlapping_duplicate_records"] += 1
                # Retry a quarantined piece once per stream, preserving distinct counts.
                if key != (70, 1) or not db.execute(
                        "DELETE FROM unresolved WHERE digest=?", (identity,)).rowcount:
                    continue
            origin = f"{path.name} record {number}"
            try:
                produced, issue = _process_record(record, key, assembler, db, origin, writers, counts)
                if options:
                    _measure(metrics[stats["member"]], _label(key), produced, issue)
                if key in ((30, 2), (30, 3)):
                    job_rows[_label(key)] += produced
            except (ValueError, IndexError, ArithmeticError) as exc:
                if options:
                    member = f"ZIP member {stats['member']}, " if stats["compression"] == "zip" else ""
                    unread = stats.get("unread")
                    remainder = "unknown" if unread is None else f"{unread} bytes"
                    raise smf_intake.IntakeError(
                        f"{member}byte offset {stats['offset']}, {number} verified framed records. "
                        f"SMF {_label(key)} decode failed. {_decode_reason(exc)} "
                        f"Unverified remainder from this record: {remainder}. Import rolled back.") from None
                raise ValueError(f"{origin}: {exc}") from exc
    # Excluded fragments must not block a subsequent complete capture.
    for pending in assembler.pending_records():
        db.execute("INSERT INTO unresolved VALUES (?)", (sha256(pending).digest(),))
    incomplete = assembler.finish()
    if incomplete:
        counts["incomplete_split_records"] = incomplete
        stats["incomplete_split_records"] = incomplete
    if not size:
        raise ValueError(f"{path.name}: empty input")
    entry = dict(name=path.name, bytes=size, sha256=digest.hexdigest(), counts=dict(counts),
                 physical_by_type=tally(physical), unique_by_type=tally(unique), job_rows=dict(job_rows),
                 unknown_unique=dict(unknown_unique))
    if options:
        # Source identity covers normalized RDWs so wrappers do not defeat replay detection.
        _summarize_members(stats, metrics)
        entry["intake"] = dict(options, **stats)
    added = db.execute("INSERT OR IGNORE INTO sources VALUES (?,?)",
                       (entry["sha256"], json.dumps(entry))).rowcount
    emit("staged" if added else "duplicate")
    return counts, stats


def _sync(path):
    if path.is_dir() and os.name == "nt":
        return
    # Windows FlushFileBuffers requires write access to the file handle.
    fd = os.open(path, os.O_RDWR if os.name == "nt" else os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(db, root, work, rows):
    # All SQL identifiers here and below are constants from the decoder schemas.
    # Keep the CSV representation (including leading zeroes) plus a typed local clock.
    segment = work / uuid4().hex
    segment.mkdir()
    with _engine() as engine:
        for family, column in TIME.items():
            if not rows[family]:
                continue
            copied = engine.execute(f"""
                COPY (SELECT *, CAST("{column}" AS TIMESTAMP) AS local_start,
                             substr("{column}",1,7) AS month
                      FROM read_csv(?, hive_partitioning=false, header=true, all_varchar=true, delim=',',
                                    quote='"', escape='"', parallel=false))
                TO ? (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (month))
            """, [str(work / (family + ".csv")), str(segment / family)]).fetchone()[0]
            if copied != rows[family]:
                raise ValueError(f"Parquet count mismatch for {family}")
            files = []
            for folder in (segment / family).iterdir():
                if not re.fullmatch(r"month=[0-9]{4}-(0[1-9]|1[0-2])", folder.name):
                    raise ValueError(f"unexpected partition for {family}")
                for part in folder.iterdir():
                    if part.suffix != ".parquet" or not part.is_file():
                        raise ValueError(f"unexpected partition file for {family}")
                    _sync(part)
                    files.append(str(part))
                    relative = Path(segment.name) / part.relative_to(segment)
                    db.execute("INSERT INTO parts VALUES (?,?,?)",
                               (relative.as_posix(), family, folder.name[6:]))
                _sync(folder)
            # Check the exact paths entering the catalog, independent of COPY's count.
            if not files or engine.execute(
                "SELECT count(*) FROM read_parquet(?, hive_partitioning=false)", [files]
            ).fetchone()[0] != copied:
                raise ValueError(f"incomplete Parquet partitions for {family}")
            _sync(segment / family)
    _sync(segment)
    segment.rename(root / segment.name)
    _sync(root)


# Reviewed LF and CRLF sets. Earlier decoders rejected split 70-1 outright,
# so committed intervals only used the unchanged unsplit field interpretation.
_PRE_SPLIT = {
    "d49f90ee07f57d84e119ab9706ee29155fd5ef6237ae86293b6768fb234f2b54":
        "c073ef76a1cfe0d952893852100407ac835cf43199dd4bccc540df6b04a41e3d",
    "e066740edc9d628873a6bb2e58a4f862fe7514c11735630e2ef03aa7d7bcec28":
        "e773458ecc6d27321722c50bec2e5670ff3835f8469097810b7126b3b31de858",
}
_LEGACY_UPGRADE = {
    "877721206b1abe4205f899bd0aa221f9cb5e601c66420b66c3e4d943eb78d434":
        "d49f90ee07f57d84e119ab9706ee29155fd5ef6237ae86293b6768fb234f2b54",
    "2fd73061f304dd5431e47c6384ebfe55660ac84d77f14391c45fd582dccfbd10":
        "e066740edc9d628873a6bb2e58a4f862fe7514c11735630e2ef03aa7d7bcec28",
}


def _upgradeable(old, scope):
    if set(old) == {"version", "mapping_sha256", "decoders"}:
        old = dict(old, encoding="cp037")
        previous = _LEGACY_UPGRADE.get(_fingerprint(old["decoders"]))
    elif set(old) == set(scope):
        previous = _fingerprint(old["decoders"])
    else:
        return False
    return (dict(old, decoders=scope["decoders"]) == scope
            and _PRE_SPLIT.get(previous) == _fingerprint(scope["decoders"]))


def ingest(root, inputs, mapping=None, progress=None, *, scratch=None, framing=None, encoding=None, on_input=None):
    """Commit the entire iterable atomically. Call progress(event) during staging."""
    options = None
    if framing is not None or encoding is not None:
        options = intake_options("auto" if framing is None else framing,
                                 "auto" if encoding is None else encoding)
    check_history_engine()
    codepage = options["encoding"] if options else "cp037"
    root = _root(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    identity = smf70.read_mapping(mapping) if mapping is not None else None
    scope = dict(version=VERSION, encoding=codepage, mapping_sha256=_fingerprint(identity),
                 decoders={module.__name__: sha256(Path(module.__file__).read_bytes()).hexdigest()
                           for module in (smf30, smf70, smf72, smf89, smf_encoding)})
    with closing(sqlite3.connect(root / "catalog.sqlite")) as db, db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT metadata FROM scope").fetchone()
        if not previous:
            db.execute("INSERT INTO scope VALUES (?)", (json.dumps(scope),))
        elif json.loads(previous[0]) != scope:
            if not _upgradeable(json.loads(previous[0]), scope):
                raise ValueError("store mapping or decoder changed, check encoding or use a separate store")
            db.execute("UPDATE scope SET metadata=?", (json.dumps(scope),))
        rows = Counter()
        with TemporaryDirectory(dir=scratch or root, prefix=".import-") as temp:
            work = Path(temp)
            with smf_encoding.use(codepage), ExitStack() as stack:
                writers = {}
                for family, fields in HEADERS.items():
                    stream = stack.enter_context((work / (family + ".csv")).open("w", newline="", encoding="utf-8"))
                    writers[family] = csv.writer(stream)
                    writers[family].writerow((*fields, "gp_seconds") if family == "workloads" else fields)
                expanded = 0
                for number, path in enumerate(inputs, 1):
                    with _input_number(number):
                        counts, stats = _append(db, Path(path), identity, writers, progress, options, expanded)
                        rows.update(counts)
                        if options:
                            expanded += stats["expanded"]
                            if on_input:
                                on_input(stats)
            if not rows["physical_input_records"]:
                raise ValueError("supply at least one RDW input")
            if any(rows[family] for family in HEADERS):
                _publish(db, root, work, rows)
            elif not previous and not db.execute("SELECT 1 FROM terminations LIMIT 1").fetchone():
                if options:
                    raise smf_intake.IntakeError(
                        "No supported rows found. Inspect each input for unsupported types, missing sections "
                        "or incomplete 70-1 splits. Supply complete 70-1, 72-3, 30-2/3/4/5 or 89-1 data.")
                raise ValueError("no supported rows found")
        return _inventory(db)


def _select(root, parts, work, model, inferred=False):
    start, end = (licensing.local_time(model[k]) for k in ("start", "end"))
    if start >= end or any(t.minute or t.second or t.microsecond for t in (start, end)):
        raise ValueError("use increasing local whole-hour boundaries")
    # Include the previous partition when a nominal midnight start is early.
    early = timedelta(seconds=29 if inferred else 2)
    first, last = (start - early).isoformat()[:7], (end - early).isoformat()[:7]
    counts = {}
    with _engine() as engine:
        for family, fields in HEADERS.items():
            files = [str(root / path) for path, name, month in parts if name == family and first <= month <= last]
            export = family in ("intervals", "registrations")
            if not files:
                counts[family] = 0
                if export:
                    (work / (family + ".csv")).write_text(",".join(fields) + "\n", encoding="utf-8")
                continue
            # Older workload partitions predate the optional GP column.
            union = ", union_by_name=true" if family == "workloads" else ""
            source = f"FROM read_parquet(?, hive_partitioning=false{union}) WHERE local_start >= ? AND local_start < ?"
            if family == "intervals":
                source += " ORDER BY cpc, lpar, local_start"
                params = [files, start - early, end - early]
            else:
                params = [files, start, end]
            if export:
                sql = f"COPY (SELECT * EXCLUDE (local_start) {source}) TO ? (FORMAT CSV, HEADER)"
                params.append(str(work / (family + ".csv")))
            else:
                sql = f"SELECT count(*) {source}"
            counts[family] = engine.execute(sql, params).fetchone()[0]
    return counts


def _minutes(seconds):
    measured = analyze.amount(seconds)
    minutes = round(measured / 60)
    if not minutes or 60 % minutes or abs(measured - minutes * 60) > Decimal("2.1"):
        return None
    return minutes


def _nearest(t):
    return (t + timedelta(seconds=29)).replace(second=0, microsecond=0)


def _staggered(actual, width):
    minute = _nearest(actual)
    return (width == 30 and minute.minute in (15, 45)
            and abs((minute - actual).total_seconds()) <= 2)


def _infer(root, parts):
    files = [str(root / path) for path, family, _ in parts if family == "intervals"]
    if not files:
        return None
    roster = {}
    start = end = None
    step = 60
    phases = {}
    staggered_last = None
    with _engine() as engine:
        rows = engine.execute("""
            SELECT cpc, lpar, local_start, duration_seconds
            FROM read_parquet(?, hive_partitioning=false)
            ORDER BY cpc, lpar, local_start
        """, [files])
        records = (row for batch in iter(lambda: rows.fetchmany(4096), []) for row in batch)
        for member, samples in groupby(records, key=lambda row: row[:2]):
            cpc, lpar = member
            roster.setdefault(cpc, []).append(lpar)
            # Require a single repeatable clock phase and cadence, with at
            # least three adjacent pairs. Isolated samples are checked again below.
            offsets = set()
            pairs = 0
            previous = previous_staggered = None
            for _, _, actual, seconds in samples:
                minute = _nearest(actual)
                start = minute if start is None else min(start, minute)
                end = minute if end is None else max(end, minute)
                width = _minutes(seconds)
                if _staggered(actual, width):
                    if previous_staggered == minute:
                        # The last occupied quarter can fall in the next hour.
                        last = minute + timedelta(minutes=15)
                        staggered_last = max(staggered_last or last, last)
                    previous_staggered = minute + timedelta(minutes=30)
                else:
                    previous_staggered = None
                if width is None:
                    previous = None
                    continue
                step = gcd(step, width)
                shift = int((minute - actual).total_seconds())
                offsets.add((width, shift))
                if minute.minute % width:
                    offsets.add(None)
                if previous == actual:
                    pairs += 1
                previous = actual + timedelta(minutes=width)
            if len(offsets) == 1 and pairs >= 3:
                width, shift = offsets.pop()
                if 2 < abs(shift) <= 29:
                    phases[member] = (width, shift)

    if step == 15 and staggered_last:
        end = max(end, staggered_last)
    start = start.replace(minute=0)
    end = end.replace(minute=0) + timedelta(hours=1)
    slots = (end - start) // timedelta(minutes=step)
    if end - start > timedelta(days=3 * 366) or slots * sum(map(len, roster.values())) > 2_000_000:
        raise ValueError("automatic analysis window too large, supply a model with a narrower range or roster")
    return dict(start=start.isoformat(), end=end.isoformat(), interval_minutes=step, cpcs=roster), phases


def _measurements(rows):
    for row in rows:
        actual = datetime.fromisoformat(row["timestamp"])
        yield actual, _minutes(row["duration_seconds"]), row


def _classify(rows, phase, auto_step):
    """Check adjacent measurements within a single, chronologically sorted writer."""
    samples = _measurements(rows)
    prior = None
    current = next(samples, None)
    while current:
        following = next(samples, None)
        actual, width, row = current
        minute = _nearest(actual)
        shift = int((minute - actual).total_seconds())
        reason = None
        if width is None:
            reason = "partial or unsupported duration"
        elif auto_step == 15 and _staggered(actual, width):
            if not any(peer and _staggered(*peer[:2])
                       and abs(_nearest(peer[0]) - minute) == timedelta(minutes=30)
                       for peer in (prior, following)):
                reason = "off-grid start"
        elif minute.minute % width or abs(shift) > 2:
            if phase != (width, shift) or not any(
                    peer and peer[1] == width and abs(peer[0] - actual) == timedelta(minutes=width)
                    for peer in (prior, following)):
                reason = "off-grid start"
        yield actual, minute, width, shift, row, reason
        prior, current = current, following


def _accepted(rows, member, phase, auto_step, excluded):
    samples = _classify(rows, phase, auto_step)
    current = next(samples, None)
    excluded_until = None
    tolerance = timedelta(seconds=2.1)
    while current:
        following = next(samples, None)
        actual, minute, width, shift, row, reason = current
        if reason:
            if auto_step is None:
                raise ValueError(f"partial or variable interval or unexpected interval start {actual} for {member}")
            excluded[reason] += 1
            until = actual + timedelta(seconds=float(row["duration_seconds"]))
            excluded_until = max(excluded_until or until, until)
        elif ((excluded_until and excluded_until > actual + tolerance) or
              (following and following[-1] and following[0] < actual + timedelta(minutes=width) - tolerance)):
            # Discarding a partial record must not hide conflicting coverage.
            excluded["overlapping measurement"] += 1
        else:
            yield minute, width, shift, row
        current = following


def _prepare_intervals(work, model, phases):
    """Project observed spans onto equal weights for analyze.run, only in scratch."""
    inferred = phases is not None
    step = model["interval_minutes"]
    if type(step) is not int or step < 1 or 60 % step:
        raise ValueError("interval_minutes must divide 60")
    members = {(c, l) for c, lpars in model["cpcs"].items() for l in lpars}
    target = work / "weighted.csv"
    totals, excluded, shifts = Counter(), Counter(), Counter()
    corrections = staggered = outside_members = 0
    # Windows cannot remove intervals.csv if validation leaves the reader suspended.
    with (target.open("w", newline="", encoding="utf-8") as output,
          closing(analyze.rows(work / "intervals.csv", HEADERS["intervals"])) as rows):
        writer = csv.writer(output)
        writer.writerow(HEADERS["intervals"])
        for member, samples in groupby(rows, key=lambda r: (r["cpc"], r["lpar"])):
            if member not in members:
                # _select orders by CPC and LPAR, so each group is one member.
                outside_members += 1
                excluded["outside model roster"] += sum(1 for _ in samples)
                continue
            previous = None
            phase = phases.get(member) if inferred else None
            for minute, width, shift, row in _accepted(samples, member, phase, step if inferred else None, excluded):
                if width % step or (not inferred and width != step):
                    raise ValueError(f"partial or variable interval for {member}")
                if previous and minute < previous:
                    raise ValueError(f"overlapping intervals for {member} at {minute}")
                previous = minute + timedelta(minutes=width)
                totals[width] += 1
                if minute.minute % width:
                    staggered += 1
                duration = Decimal(row["duration_seconds"])
                if abs(shift) > 2:
                    shifts[shift] += 1
                elif shift or abs(duration - width * 60) >= 1:
                    corrections += 1
                # Retain the standard analyzer's subsecond adjustment diagnostics.
                seconds = duration if width == step and abs(duration - width * 60) < 1 else step * 60
                for offset in range(0, width, step):
                    stamp = minute + timedelta(minutes=offset)
                    writer.writerow((*member, stamp.isoformat(), row["r4ha"], seconds))
    return target, totals, corrections, excluded, shifts, staggered, outside_members


def _activity_coverage(report, endings, window=None):
    """Displayed counts are source rows represented in the returned report."""
    activity = report["historyActivity"]
    terminations = endings.pop("terminationSelection")
    activity.update(endings)
    displayed = Counter(row["subtype"] for row in endings["terminations"])
    info = report["provenance"]
    stages = []
    workload = None
    for source in info["stages"]:
        stage = source.copy()
        stages.append(stage)
        kind, subtype = key = source["type"], source["subtype"]
        if key == (70, 1):
            accepted = report.get("counts", {}).get("intervals", 0)
            excluded = sum(info.get("excluded_intervals", {}).values())
            stage.update(selected=accepted + excluded, displayed=accepted)
        elif key in ((72, 3), (89, 1)):
            family = "workloads" if kind == 72 else "products"
            stage.update(selected=activity["counts"][family],
                         displayed=sum(row["rows"] for row in activity[family]))
            if kind == 72:
                workload = stage
        elif kind == 30 and subtype in (2, 3):
            stage.update(selected=activity["jobSelection"][str(subtype)],
                         displayed=activity["jobDisplay"][str(subtype)])
            if not window and stage["stored"] is None:
                stage["decoded"] = stage["stored"] = stage["selected"]
        elif kind == 30 and subtype in (4, 5):
            stage.update(selected=terminations.get(subtype, 0), displayed=displayed[subtype])
        else:
            stage.update(selected=0, displayed=0)
    activity["stages"] = stages
    reason = ""
    if workload is None:
        reason = ("No SMF 72-3 records in saved History. Import an RMF workload activity "
                  "extract containing 72-3 for the same systems and hours.")
    elif not workload["stored"]:
        reason = "SMF 72-3 observed without saved class periods. Inspect and re-export complete records."
    elif not workload["selected"] and window:
        reason = (f"No SMF 72-3 periods start in the local window [{window['start']}, {window['end']}). "
                  "Widen the model window or run automatic analysis on saved History.")
    elif not workload["displayed"]:
        reason = "No SMF 72-3 periods reached the hourly view. Check the window and query saved History again."
    activity["workloadReason"] = reason


def query_auto(root, output=None, *, scratch=None, summarize=None):
    """Analyze the observed roster. Studio may request activity even without 70-1."""
    root = _root(root)
    endings = {} if summarize else None
    info, parts = _snapshot(root, endings=endings)
    inferred = _infer(root, parts)
    if inferred is None:
        if summarize is None:
            return None
        report = dict(provenance=info)
    else:
        model, phases = inferred
        report = _query(root, info, parts, model, output, None, scratch, phases=phases)
    if summarize:
        # Automatic queries cover the full capture, including activity outside 70-1 coverage.
        report["historyActivity"] = summarize(root, parts)
        _activity_coverage(report, endings)
    return report


def query(root, model, output=None, *, activity=None, scratch=None, summarize=None):
    """Analyze a half-open local model window, optionally publishing a new report directory."""
    root = _root(root)
    if not isinstance(model, dict):
        _, model, _ = model_commands.load(Path(model))
    endings = {} if summarize else None
    info, parts = _snapshot(root, endings=endings, window=model)
    report = _query(root, info, parts, model, output, activity, scratch, phases=None)
    if summarize:
        report["historyActivity"] = summarize(root, parts, model["start"], model["end"])
        _activity_coverage(report, endings, model)
    return report


def _query(root, info, parts, model, output, activity, scratch, *, phases):
    inferred = phases is not None
    info["model_sha256"] = _fingerprint(model)
    automatic = any("activity" in spec for spec in model.get("products", {}).values())
    if automatic and activity is not None:
        raise ValueError("manual and derived activity cannot be combined")
    with TemporaryDirectory(dir=scratch or root) as temp:
        work = Path(temp)
        counts = _select(root, parts, work, model, inferred)
        if automatic:
            activity = work / "activity.csv"
            counts["licensing_evidence"] = licensing.derive_activity(
                work / "registrations.csv", model, activity, work / "audit.csv")
        elif activity is not None:
            source, activity = Path(activity), work / "manual.csv"
            digest = sha256()
            with source.open("rb") as stream, activity.open("wb") as copy:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                    copy.write(chunk)
            info["manual_activity_sha256"] = digest.hexdigest()
        intervals, totals, corrections, excluded, shifts, staggered, outside_members = _prepare_intervals(work, model, phases)
        counts["intervals"] = sum(totals.values())
        result = analyze.run(intervals, model, activity, allow_unknown_activity=automatic,
                             include_job_scope=bool(model.get("products")))
        if inferred:
            info["inferred_model"] = True
            info["interval_counts_by_minutes"] = dict(sorted(totals.items()))
            result["basis"] += (" Automatic capacity analysis uses observed LPARs only. "
                                "Unseen partitions may be missing. Hourly means weight LAC by nominal duration.")
        if staggered:
            info["staggered_intervals"] = staggered
            result["basis"] += (f" Exploratory weighting used {staggered} staggered 30-minute intervals "
                                "on the observed 15-minute grid. Each covered quarter uses the same reading. "
                                "These are approximate hours, unsuitable for billing.")
        if excluded:
            info["excluded_intervals"] = dict(excluded)
            details = ", ".join(f"{n} {reason}" for reason, n in sorted(excluded.items()))
            result["basis"] += f" Excluded {sum(excluded.values())} stored intervals ({details})."
        if outside_members:
            info["outside_roster_members"] = outside_members
            result["basis"] += (f" The model omits {outside_members} observed CPC/LPAR member(s) in this window. "
                                "Peaks cover only the selected roster.")
        if shifts:
            info["phase_adjustments_seconds"] = dict(shifts)
            details = ", ".join(f"{n} intervals by {shift:+d} s" for shift, n in sorted(shifts.items()))
            result["basis"] += (f" Exploratory clock alignment shifted {details} to nominal boundaries. "
                                "These are approximate hours, unsuitable for billing.")
        if inferred and not any(h["complete"] for h in result["hours"]):
            result["basis"] += " No complete CPC hours available."
        if corrections:
            info["timing_adjustments"] = corrections
            result["basis"] += (f" Aligned {corrections} intervals to nominal timing "
                                "(start tolerance 2 s, duration tolerance 2.1 s).")
        if "usage_period" in model:
            result["usage_period"] = Policy(model).mode
        result["group_peaks"] = licensing.aggregate_groups(result, model)
        mvm.withhold_period_prices(result, model)
        report = dict(model=model, capacity=result, monthly=monthly.build(result, model),
                      counts=counts, provenance=info)
        report = json.loads(json.dumps(report, default=str, allow_nan=False))
    if output is not None:
        output = Path(output)
        if output.exists():
            raise ValueError("choose a new report directory")
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as temp:
            stage = Path(temp) / "report"
            stage.mkdir()
            for key, value in report.items():
                (stage / (key + ".json")).write_text(json.dumps(value, indent=2), encoding="utf-8")
            stage.rename(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("ingest")
    add.add_argument("store")
    add.add_argument("inputs", nargs="+")
    add.add_argument("--map")
    add.add_argument("--framing", choices=FRAMINGS, default="auto",
                     help="Auto-detect each member by default, or force a framing.")
    add.add_argument("--encoding", choices=ENCODINGS, help=AUTO_WARNING)
    commands.add_parser("inventory").add_argument("store")
    run = commands.add_parser("query")
    run.add_argument("store")
    run.add_argument("--model", required=True)
    run.add_argument("--activity")
    run.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.command == "ingest":
            result = ingest(args.store, args.inputs, args.map, lambda event: print(json.dumps(event), file=sys.stderr),
                            framing=args.framing, encoding=args.encoding)
        elif args.command == "inventory":
            result = inventory(args.store)
        else:
            result = query(args.store, args.model, args.out, activity=args.activity)["counts"]
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, sqlite3.Error) as exc:
        parser.exit(2, f"error: {diagnostic(exc)}\n")


if __name__ == "__main__":
    main()
