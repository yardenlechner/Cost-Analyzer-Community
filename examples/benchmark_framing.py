"""Compare normal CLI runs on the same records in RDW, blocked VBS and SDW."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

PROJECT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT))

from examples.benchmark_month_capture import make_inputs, run_cli, verify
from smf70 import iter_records


def frame(data, flag=0):
    return (len(data) + 4).to_bytes(2, "big") + bytes([flag, 0]) + data


def wrap(source, target, blocked):
    with source.open("rb") as stream, target.open("wb") as output:
        for record in iter_records(stream):
            middle = 4 + (len(record) - 4) // 2
            for segment in (frame(record[4:middle], 1), frame(record[middle:], 2)):
                output.write(frame(segment) if blocked else segment)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True, help="checkout before streaming")
    parser.add_argument("--scratch", type=Path, default=Path(tempfile.gettempdir()))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scratch.resolve()) as tmp:
        work = Path(tmp)
        source, model, mapping, lpars = make_inputs(work, 96, 34, 5, True)
        reference = None
        for fmt in ("rdw", "bdw", "sdw"):
            capture = source.with_suffix("." + fmt)
            if fmt != "rdw":
                wrap(source, capture, fmt == "bdw")
            engines = [("candidate", PROJECT)]
            if fmt != "rdw":
                engines.insert(0, ("baseline", args.baseline.resolve()))
            for role, engine in engines:
                report, metrics = run_cli(engine, work / (role + fmt), (capture, model, mapping), input_format=fmt)
                peaks, members = verify(report, lpars, 96, 5, True)
                if reference is None:
                    reference = members
                if members != reference:
                    raise ValueError(f"{role} {fmt}: report differs from RDW")
                print(json.dumps(dict(metrics, role=role, format=fmt, source_bytes=capture.stat().st_size,
                                      peaks=peaks, equal_members=len(members))), flush=True)
            if fmt != "rdw":
                capture.unlink()


if __name__ == "__main__":
    main()
