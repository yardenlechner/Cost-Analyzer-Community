"""Create a three-hour synthetic 70-1 capture with independently known writer gaps."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_historical_peak_demo import CPC, make_record
from make_demo import HEADER_LENGTH


def write_inputs(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    capture = directory / "writer-gaps.rdw"
    # make_record's first local hour starts at 22:00 UTC. Begin one hour later.
    with capture.open("wb") as stream:
        for hour in range(1, 4):
            for quarter in range(4):
                for writer in range(2):
                    if writer == 0 and (hour, quarter) in {(1, 3), (2, 0), (2, 1)}:
                        continue
                    record = make_record(hour, quarter, writer)
                    if writer == 1 and (hour, quarter) == (2, 3):
                        record[HEADER_LENGTH + 30] |= 0x40
                    stream.write(record)
                    if (writer, hour, quarter) == (1, 1, 0):
                        stream.write(record)
    start = datetime(2025, 1, 10, 23, tzinfo=timezone.utc)
    end = start + timedelta(hours=3)
    local = timezone(timedelta(hours=2))
    config = directory / "writer-gaps-model.json"
    config.write_text(json.dumps({
        "start": start.astimezone(local).replace(tzinfo=None).isoformat(),
        "end": end.astimezone(local).replace(tzinfo=None).isoformat(),
        "interval_minutes": 15,
        "cpcs": {CPC: ["DEMOA1", "DEMOA2", "ABSENT"]},
        "products": {},
        "planning_bounds_utc": {"start": start.isoformat(), "end": end.isoformat()},
    }, indent=2) + "\n", encoding="utf-8")
    return capture, config


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output_directory", type=Path)
    write_inputs(cli.parse_args().output_directory)
