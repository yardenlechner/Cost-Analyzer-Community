"""Look up RMF software-service rates for a mapped writer and local time window."""
from bisect import bisect_right
from collections import defaultdict

import smf70
from attribution import physical_service_rate


class RateIndex:
    def __init__(self, intervals):
        self.writers = {}
        for writer, entries in intervals.items():
            # A repeated observation with identical timing, identity and factor
            # adds no information. Retain conflicting observations as overlaps.
            rows = sorted(set(entries), key=lambda r: (r[0], r[1]))
            starts = [r[0] for r in rows]
            max_ends = []
            for row in rows:
                max_ends.append(max(row[1], max_ends[-1]) if max_ends else row[1])
            self.writers[writer] = starts, max_ends, rows

    @classmethod
    def from_inputs(cls, paths, mapping=None):
        intervals = defaultdict(list)
        for path in paths:
            with smf70.open_capture(path) as stream:
                for record in smf70.iter_records(stream):
                    sample = smf70.parse_record(record, mapping)
                    if sample is None:
                        continue
                    sections = smf70._sections(record)
                    product = smf70._single(record, sections[0], 76, 'RMF product section')
                    cpu = smf70._single(record, sections[1], 40, 'CPU control section')
                    rate = None if product[30] & 0x40 else physical_service_rate(cpu)
                    # Detect offset changes or different physical writers hidden by a site alias.
                    identity = (bytes(product[60:68]), bytes(product[88:104]), product[50], smf70._machine(cpu))
                    intervals[sample.cpc, sample.lpar, sample.sid].append(
                        (sample.start, sample.start + sample.duration, rate, identity))
        return cls(intervals)

    def lookup(self, cpc, lpar, sid, start_local, end_local):
        writer = self.writers.get((cpc, lpar, sid))
        if not writer or end_local <= start_local:
            return None, "rate_coverage_missing"
        starts, max_ends, rows = writer
        index = bisect_right(max_ends, start_local)
        cursor = start_local
        terms = set()
        while index < len(rows) and starts[index] < end_local:
            left, right, rate, identity = rows[index]
            index += 1
            if right <= start_local:
                continue
            if max(left, start_local) < cursor:
                return None, "rate_coverage_overlaps"
            if left > cursor or rate is None:
                return None, "rate_coverage_missing"
            terms.add((rate, identity))
            cursor = min(right, end_local)
        if cursor != end_local:
            return None, "rate_coverage_missing"
        if len(terms) != 1:
            return None, "rate_or_writer_changed"
        return next(iter(terms))[0], None
