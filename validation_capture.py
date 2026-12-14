"""Bounded, local preflight of whole unblocked SMF RDWs."""
from collections import Counter
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
import csv
import struct
from time import perf_counter

import smf30
import smf70
import smf72
import smf89

MAX_STARTS = 100_000
MAX_WRITERS = 100_000
MAX_TYPES = 512
SUPPORTED = {"70-1", "89-1", "30-2", "30-3", "72-3"}


class Findings:
    """Retain only a few locations, even on densely damaged captures."""
    def __init__(self):
        self.count = 0
        self.examples = []

    def add(self, text):
        self.count += 1
        if len(self.examples) < 3:
            self.examples.append(text)

    def summary(self):
        return f"{self.count}" + (" (" + ", ".join(self.examples) + ")" if self.examples else "")


def _decode(record, key, mapping):
    if key == "70-1":
        return smf70.parse_record(record, mapping)
    if key == "89-1":
        # Exhaust the generator to validate later usage entries too.
        for _ in smf89.rows(record):
            pass
        return True
    if key == "72-3":
        return smf72.parse_record(record)
    return smf30.parse_record(record)


def _gaps(starts):
    gaps = Findings()
    previous = None
    for writer, start in sorted(starts):
        sample, _, location = starts[writer, start]
        if previous and previous[:2] == writer:
            duration = previous[2].duration
            elapsed = start - previous[2].start
            # A whole-second start can differ from an RMF duration by <1s.
            if elapsed - duration >= timedelta(seconds=1):
                expected = previous[2].start + timedelta(seconds=round(duration.total_seconds()))
                gaps.add(f"{expected.isoformat()} before {location}")
        previous = (*writer, sample)
    return gaps


def scan(inputs, mapping=None):
    """Scan local paths. Offsets are zero-based within each one-based file."""
    begin = perf_counter()
    boundaries, malformed, identities = Findings(), Findings(), Findings()
    repeats, conflicts = Findings(), Findings()
    counts, decoded = Counter(), Counter()
    starts, writers = {}, {}
    limited = False
    opaque = continuations = total_bytes = files = 0
    if isinstance(mapping, (str, Path)):
        try:
            mapping = smf70.read_mapping(mapping)
        except (OSError, ValueError, csv.Error):
            identities.add("unreadable or invalid SID CSV")
            mapping = {}

    if isinstance(inputs, (str, Path)):
        inputs = [inputs]
    for files, path in enumerate(inputs, 1):
        offset = 0
        try:
            with open(path, "rb") as stream:
                try:
                    for record in smf70.iter_records(stream):
                        location = f"file {files} offset {offset}"
                        offset += len(record)
                        kind = record[5]
                        subtype = int.from_bytes(record[22:24], "big") if len(record) >= 24 else "?"
                        key = f"{kind}-{subtype}"
                        if key not in SUPPORTED and key not in counts and len(counts) >= MAX_TYPES:
                            key = "other"
                        counts[key] += 1
                        if subtype == "?" and kind in (30, 70, 72, 89):
                            malformed.add(f"{location} short type {kind} header")
                            continue
                        if key not in SUPPORTED:
                            opaque += 1
                            continue
                        try:
                            sample = _decode(record, key, mapping)
                        except (ValueError, OverflowError, struct.error) as exc:
                            # Never return paths, raw SIDs or untrusted parser messages.
                            if key == "70-1" and str(exc).startswith(("no supplied identity", "cannot identify CPC")):
                                identities.add(location)
                            else:
                                malformed.add(f"{location} {key}")
                            continue
                        if not sample:
                            continuations += 1
                            continue
                        decoded[key] += 1
                        if key != "70-1":
                            continue
                        writer = sample.cpc, sample.lpar
                        # SID consistency still matters after the interval index fills.
                        if sample.sid not in writers and len(writers) >= MAX_WRITERS:
                            identities.add(f"{location} SID index limit reached")
                        elif not sample.sid or writers.setdefault(sample.sid, writer) != writer:
                            identities.add(location)
                        position = writer, sample.start
                        digest = sha256(record).digest()
                        if position in starts:
                            _, first_digest, first_location = starts[position]
                            issue = repeats if first_digest == digest else conflicts
                            issue.add(f"{first_location} and {location}")
                        elif len(starts) < MAX_STARTS:
                            starts[position] = sample, digest, location
                        else:
                            limited = True
                finally:
                    total_bytes += stream.tell()
            if not offset:
                boundaries.add(f"file {files} offset 0 empty")
        except smf70.RecordError as exc:
            boundaries.add(f"file {files} {exc}")
        except OSError:
            boundaries.add(f"file {files} offset {offset} read failed")
    if not files:
        boundaries.add("no files")

    gaps = _gaps(starts)
    checks = []

    def check(code, status, detail, action, source="Local RDW scan"):
        checks.append(dict(code=code, status=status, detail=detail, action=action, source=source))

    records = sum(counts.values())
    accepted = sum(decoded.values())
    check("RDW_BOUNDARIES", "FAIL" if boundaries.count else "PASS",
          f"{files} files, {records} whole records. Boundary errors {boundaries.summary()}.",
          "Supply whole unblocked RDWs. Counts stop at each broken boundary." if boundaries.count
          else "Verify source provenance separately.")
    inventory = ", ".join(f"{k} × {counts[k]}" for k in sorted(counts)[:12])
    check("RECORD_INVENTORY", "WARNING" if opaque else "PASS" if records else "NOT_TESTED",
          f"{inventory or 'No records'}. Opaque or unsupported records {opaque}."
          + (" Additional types omitted." if len(counts) > 12 else ""),
          "Check unsupported layouts with the producer. Header subtype bytes can be opaque.")
    check("SUPPORTED_DECODE", "FAIL" if malformed.count or not accepted else "PASS",
          f"{accepted} decoded records. Parser errors {malformed.summary()}. "
          f"{continuations} accounting continuations skipped. Parser acceptance cannot verify versions or integrity.",
          "Supply decodable 70-1, 89-1, 30-2/3 or 72-3 records. Review SID mapping separately.",
          "Workbench SMF parsers")

    scope = f"{len(starts)} distinct writer starts."
    if limited:
        scope += " Index limit reached. Results are partial."
    base = "WARNING" if limited else "PASS" if starts else "NOT_TESTED"
    check("MEASUREMENT_START", "WARNING" if gaps.count else base,
          f"{scope} Internal gaps {gaps.summary()}.",
          "Check expected writer windows separately. Gaps use the preceding duration only.",
          "Decoded 70-1 measurements")
    check("DUPLICATE_INTERVALS", "WARNING" if repeats.count else base,
          f"{scope} Repeats matching the first RDW SHA-256 {repeats.summary()}.",
          "Review overlapping input selections before analysis.", "Decoded 70-1 measurements")
    check("CONFLICTING_INTERVALS", "FAIL" if conflicts.count else base,
          f"{scope} Different RDWs at the same CPC, LPAR and start {conflicts.summary()}.",
          "Resolve conflicting source records before analysis.", "Decoded 70-1 measurements")
    check("SID_MAPPING", "FAIL" if identities.count else base,
          f"{len(writers)} observed SID bindings. Identity errors {identities.summary()}. "
          + ("Supplied map." if mapping is not None else "Native writer identity."),
          "Verify site assignments and supply one sid,cpc,lpar row per 70-1 SID.",
          "70-1 writer identity")
    return dict(checks=checks, metrics=dict(records_read=records, input_bytes=total_bytes,
                counts=dict(counts), decoded=dict(decoded), elapsed_seconds=perf_counter() - begin))
