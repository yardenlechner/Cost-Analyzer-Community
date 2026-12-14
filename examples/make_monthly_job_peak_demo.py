"""Add hand-authored SMF 30 jobs to the two complete day-2 peak-contributor usage months."""
import argparse
from datetime import datetime, timedelta
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_job_group_plan import job
from examples.make_monthly_peak_contributors_demo import write_inputs as contributors

REF, COMP = datetime(2024, 2, 1), datetime(2024, 3, 1)


def write_inputs(root, *, variant=None):
    binary, config, mapping, activity = contributors(root, variant=variant if variant != "job-clock" else None)

    def row(sid, day, hour, minute, minutes, cpt, cps, *, is_stc=False, restart=None, invalid=False):
        start = day + timedelta(hours=hour, minutes=minute)
        reader = day.replace(hour=17) if restart is None else day.replace(hour=restart)
        # Same name and JES ID are intentionally recycled on both dates, and the reader
        # start distinguishes multiple runs on the same date as well.
        fragment = job((None, None, sid, "SAMENAME", "STC00001" if is_stc else "JOB00001", reader.isoformat()),
                       start, minutes, cpt, cps)
        if invalid:
            struct.pack_into(">H", fragment, 422, 0xa000)  # Unable to measure CPS; CPT remains valid.
        if variant == "job-clock" and sid == "A001" and day == REF:
            left, right = struct.unpack_from(">QQ", fragment, 388)
            shift = 3600 * 1_000_000 * 4096
            struct.pack_into(">QQ", fragment, 388, left + shift, right + shift)
        return fragment

    with binary.open("ab") as out:
        out.write(row("A001", REF, 19, 50, 20, 12, 4))  # Left clip at 20:00 for the 23:00 tie.
        out.write(row("A001", REF, 20, 15, 10, 10, 2))
        out.write(row("A001", REF, 21, 15, 10, 0, 0))
        crosses = row("A001", REF, 22, 45, 30, 60, 12)
        out.write(crosses)
        out.write(crosses)  # Exact repeat.
        out.write(row("A001", REF, 23, 15, 10, 20, 4, restart=23))
        out.write(row("A001", REF, 23, 30, 60, 80, 16, restart=23))  # Right clip at midnight.
        for hour, cpt, cps in ((20, 8, 1), (21, 10, 2), (22, 20, 3), (23, 30, 4)):
            out.write(row("A001", COMP, hour, 15, 10, cpt, cps, restart=22 if hour >= 22 else None))
        for hour in range(19, 24):
            out.write(row("A002", REF, hour, 15, 10, 0, 0, is_stc=True))
            out.write(row("A003", REF, hour, 15, 10, 0, 0, is_stc=True))
            out.write(row("A003", COMP, hour, 15, 10, 0, 0, is_stc=True))
        for hour, cpt, cps in ((20, 4, 1), (22, 8, 2), (23, 12, 3)):
            out.write(row("A002", COMP, hour, 15, 10, cpt, cps, is_stc=True))
        out.write(row("A002", COMP, 22, 30, 10, 3, 400, is_stc=True, invalid=True))
        for day in (REF, COMP):
            out.write(row("B001", day, 22, 15, 10, 900, 900))  # Same name, unrelated CPC.
    return binary, config, mapping, activity


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--variant", choices=("gap", "machine", "clock", "rename", "job-clock"))
    args = cli.parse_args()
    for path in write_inputs(args.directory, variant=args.variant):
        print(path)
