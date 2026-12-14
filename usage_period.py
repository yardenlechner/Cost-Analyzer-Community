"""Shared site-local month boundaries for reports, MVM and the archive catalog."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
import re

CALENDAR = "calendar"
BMC = "bmc"
CLOCK_BASES = {
    CALENDAR: "Site-local calendar month, first day inclusive to first day of next month exclusive.",
    BMC: "Site-local usage period, second day inclusive to second day of next month exclusive.",
}
HOUR = timedelta(hours=1)


def period_label(mode):
    """Display the model's boundary rule while keeping serialized identifiers stable."""
    return "Day-2" if mode == BMC else "Calendar" if mode == CALENDAR else mode


def site_hour(value):
    # Python 3.10 does not support the ISO UTC suffix. Use the equivalent
    # offset for parsing, but never accept the marked input as site-local.
    utc_suffix = isinstance(value, str) and value.endswith("Z")
    try:
        instant = datetime.fromisoformat(value[:-1] + "+00:00" if utc_suffix else value)
    except (ValueError, TypeError) as exc:
        raise ValueError("expected a whole site-local hour") from exc
    # For a bare date followed by +00:00, the sign can be the date/time
    # separator rather than an offset. A date by itself cannot take a zone.
    if utc_suffix and instant.tzinfo is None:
        raise ValueError("expected a whole site-local hour")
    if instant.tzinfo is not None or any((instant.minute, instant.second, instant.microsecond)):
        raise ValueError("expected a whole site-local hour without a time zone")
    return instant


def month_start(value, day):
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}", value) is None:
        raise ValueError("expected a YYYY-MM usage month")
    return datetime.fromisoformat(f"{value}-{day:02d}")


def adjacent(instant, direction, day):
    year, month = divmod(instant.year * 12 + instant.month - 1 + direction, 12)
    return datetime(year, month + 1, day)


@dataclass(frozen=True)
class Window:
    usage: str
    basis: str
    start: datetime
    end: datetime

    @property
    def expected(self):
        return (self.end - self.start) // HOUR

    def metadata(self):
        return dict(usage_period=self.basis, period_start=self.start.isoformat(),
                    period_end_exclusive=self.end.isoformat(), expected_hours=self.expected)


class Policy:
    def __init__(self, model):
        mode = model.get("usage_period", CALENDAR)
        if mode not in (CALENDAR, BMC):
            raise ValueError('usage_period must be "calendar" or "bmc"')
        self.mode = mode
        self.day = 1 if mode == CALENDAR else 2

    @property
    def clock_basis(self):
        return CLOCK_BASES[self.mode]

    def key(self, hour):
        return self._key(site_hour(hour))

    def _key(self, instant):
        if instant.day < self.day:
            instant = adjacent(instant, -1, self.day)
        return instant.isoformat()[:7]

    def window(self, usage):
        start = month_start(usage, self.day)
        return Window(usage, self.mode, start, adjacent(start, 1, self.day))

    def grouped(self, hours):
        """Group the complete modeled hour grid by usage key, then CPC."""
        indexed = []
        seen = set()
        for row in hours:
            instant = site_hour(row["hour"])
            cpc = row["cpc"]
            if (cpc, instant) in seen:
                raise ValueError(f"duplicate site-local capacity hour: {cpc}/{row['hour']}")
            seen.add((cpc, instant))
            usage = self._key(instant)
            indexed.append((usage, cpc, instant, row))
        indexed.sort(key=lambda item: item[:3])
        for usage, group in groupby(indexed, key=lambda item: item[0]):
            yield self.window(usage), (item[3] for item in group)
