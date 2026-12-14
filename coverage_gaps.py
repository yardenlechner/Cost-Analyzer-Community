"""Calculate exact SMF 70-1 writer interval coverage on half-open UTC hours."""
from collections import defaultdict
from datetime import datetime, timedelta

HOUR = timedelta(hours=1)
MICROSECOND = timedelta(microseconds=1)


def status(missing, total):
    if missing == 0:
        return "complete"
    if missing == total:
        return "absent"
    return "partial"


def append_gap(runs, start, end):
    # Adjacent missing sections, even on different dates, describe one gap.
    if runs and runs[-1][1] == start:
        runs[-1] = (runs[-1][0], end)
    else:
        runs.append((start, end))


def writer_coverage(machine, rows, buckets, start, end):
    runs = []
    overlaps, skips = [], []
    sids = set()
    for row in rows:
        label = row["hour_utc"]
        hour = datetime.fromisoformat(label)
        stop = hour + HOUR
        cursor = hour
        missing = 0
        overlap = False
        entries = sorted(buckets.get((machine, hour), ()), key=lambda e: e[1])
        hour_sids = sorted({entry[-1][0] for entry in entries})
        sids.update(hour_sids)
        for entry in entries:
            first = max(hour, entry[1])
            last = min(stop, entry[1] + entry[2])
            # The caller buckets each record into every hour it actually touches.
            if first > cursor:
                append_gap(runs, cursor, first)
                missing += (first - cursor) // MICROSECOND
            elif first < cursor:
                overlap = True
            cursor = max(cursor, last)
        if cursor < stop:
            append_gap(runs, cursor, stop)
            missing += (stop - cursor) // MICROSECOND
        if overlap:
            overlaps.append(label)
        if any(entry[9] for entry in entries):
            skips.append(label)
        row.update(temporal_missing_microseconds=missing,
                   temporal_coverage=status(missing, HOUR // MICROSECOND),
                   observed_sids=hour_sids)

    gaps = [dict(start_utc=first.isoformat(), end_utc_exclusive=last.isoformat(),
                 duration_microseconds=(last - first) // MICROSECOND) for first, last in runs]
    window = (end - start) // MICROSECOND
    total_missing = sum(gap["duration_microseconds"] for gap in gaps)
    return dict(cpc=machine[0], lpar=machine[1], observed_sids=sorted(sids),
                status=status(total_missing, window), window_microseconds=window,
                covered_microseconds=window - total_missing, missing_microseconds=total_missing,
                gap_count=len(gaps), gaps=gaps, overlap_hours_utc=overlaps,
                skipped_sample_hours_utc=skips)


def apply_coverage(rows, buckets, start, end):
    """Annotate chronological hourly rows, returning one gap history per CPC/LPAR."""
    writers = defaultdict(list)
    for row in rows:
        writers[row["cpc"], row["lpar"]].append(row)
    return [writer_coverage(machine, writers[machine], buckets, start, end)
            for machine in sorted(writers)]
