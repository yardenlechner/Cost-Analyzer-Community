"""Stage and audit an exact-record union of local unblocked SMF inputs."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import smf70

SCHEMA = 'workbench-overlap-inputs-v1'


def tally(counts):
    keys = sorted(counts,key=lambda key:(key[0],-1 if key[1] is None else key[1]))
    return [{'type': kind, 'subtype': subtype, 'records': counts[kind,subtype]} for kind,subtype in keys]


def origin(paths, source, number, offset):
    return f'{paths[source]} (input {source+1}, record {number}, byte {offset})'


def stage(sources, destination, mapping):
    """Return source and record counts for the staged capture, or reject its conflict."""
    paths = [Path(path) for path in sources]
    raw, unique = Counter(), Counter()
    audit_sources = []
    try:
        with TemporaryDirectory(dir=destination.parent) as temp, closing(sqlite3.connect(Path(temp)/'records.db')) as index:
            # The database is scratch storage discarded on failure. Rows are
            # streamed back in digest order so input order cannot choose results.
            index.executescript('''
                PRAGMA journal_mode=OFF;
                CREATE TABLE records (
                    digest BLOB PRIMARY KEY, content BLOB NOT NULL
                ) WITHOUT ROWID;
                CREATE TABLE writers (
                    cpc TEXT, lpar TEXT, start TEXT, sid TEXT NOT NULL,
                    source INTEGER NOT NULL, number INTEGER NOT NULL, offset INTEGER NOT NULL,
                    PRIMARY KEY (cpc,lpar,start)
                ) WITHOUT ROWID;
            ''')
            for source, path in enumerate(paths):
                raw_source, retained = Counter(), Counter()
                checksum = sha256()
                offset = 0
                with path.open('rb') as stream:
                    try:
                        for number, record in enumerate(smf70.iter_records(stream),1):
                            key = record[5], int.from_bytes(record[22:24],'big') if len(record)>=24 else None
                            raw_source[key] += 1
                            checksum.update(record)
                            digest = sha256(record).digest()
                            first = index.execute('INSERT OR IGNORE INTO records VALUES (?,?)',(digest,record)).rowcount
                            if not first and index.execute('SELECT content FROM records WHERE digest=?',(digest,)).fetchone()[0] != record:
                                raise ValueError(f'different RDW records share a digest at {origin(paths,source,number,offset)}')
                            if first:
                                sample = smf70.parse_record(record,mapping) if key==(70,1) else None
                                if sample is not None:
                                    writer = sample.cpc,sample.lpar,sample.start.isoformat()
                                    previous = index.execute('SELECT sid,source,number,offset FROM writers '
                                                             'WHERE cpc=? AND lpar=? AND start=?',writer).fetchone()
                                    if previous is not None:
                                        cpc,lpar,start = writer
                                        sid,*location = previous
                                        raise ValueError(f'conflicting SMF 70-1 writer {cpc}/{lpar} at {start}: '
                                                         f'SID {sid} in {origin(paths,*location)} and '
                                                         f'SID {sample.sid} in {origin(paths,source,number,offset)}')
                                    index.execute('INSERT INTO writers VALUES (?,?,?,?,?,?,?)',
                                                  (*writer,sample.sid,source,number,offset))
                                retained[key] += 1
                            offset += len(record)
                    except smf70.RecordError as exc:
                        raise ValueError(f'{path} (input {source+1}, byte {offset}): {exc}') from exc
                raw.update(raw_source)
                unique.update(retained)
                audit_sources.append(dict(input=source+1, name=path.name, sha256=checksum.hexdigest(), bytes=offset,
                                          physical_records=sum(raw_source.values()), first_seen_records=sum(retained.values()),
                                          duplicate_records=sum((raw_source-retained).values()), physical_by_type=tally(raw_source)))
            merged = sha256()
            with destination.open('wb') as stream:
                for (record,) in index.execute('SELECT content FROM records ORDER BY digest'):
                    stream.write(record)
                    merged.update(record)
    except sqlite3.Error as exc:
        raise ValueError(f'could not stage overlapping SMF inputs: {exc}') from exc
    return dict(schema=SCHEMA, order='sha256_of_complete_rdw_record', physical_records=sum(raw.values()),
                unique_records=sum(unique.values()), duplicate_records=sum((raw-unique).values()),
                physical_by_type=tally(raw), unique_by_type=tally(unique), duplicate_by_type=tally(raw-unique),
                inputs=audit_sources, logical_rdw_sha256=merged.hexdigest())
