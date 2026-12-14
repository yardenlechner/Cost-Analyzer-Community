"""Reproduce one validation finding using hash-checked synthetic examples only."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from offline_check import ROOT, fixtures
from smf70 import iter_records, parse_record

GAP_CHECKS = ("MODEL_COVERAGE", "MEASUREMENT_START", "HOURLY_LAC")
CASES = {
    "RDW_BOUNDARIES": "FAIL",
    "DUPLICATE_INTERVALS": "WARNING",
    "CONFLICTING_INTERVALS": "FAIL",
    "SID_MAPPING": "FAIL",
    **dict.fromkeys(GAP_CHECKS, "WARNING"),
}


def example(code):
    files = fixtures()
    raw = files["synthetic70.rdw"]
    rows = list(iter_records(BytesIO(raw)))
    if code == "RDW_BOUNDARIES":
        raw = raw[:-1]
    elif code == "DUPLICATE_INTERVALS":
        raw += rows[0]
    elif code == "CONFLICTING_INTERVALS":
        other = bytearray(rows[0])
        cpu = int.from_bytes(other[36:40], "big")
        other[cpu + 39] ^= 1  # LAC low bit, same interval identity
        raw += other
    elif code == "SID_MAPPING":
        key = "synthetic70-map.csv"
        files[key] = b"".join(line for line in files[key].splitlines(True)
                              if not line.startswith(b"DM01,"))
    elif code in GAP_CHECKS:
        raw = b"".join(row for row in rows if parse_record(row).start.hour != 10)
    else:
        raise ValueError("unsupported case")
    files["synthetic70.rdw"] = raw
    return files


def replay(code, destination):
    files = example(code)
    with TemporaryDirectory() as directory:
        work = Path(directory)
        for name, data in files.items():
            (work / name).write_bytes(data)
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "validate_site.py", "synthetic70.rdw", "evidence89.rdw",
             "--model", "mvm-model.json", "--mapping", "synthetic70-map.csv", "--report", "local.json"],
            cwd=work, stdout=subprocess.PIPE)
        if result.returncode not in (0, 1):
            raise ValueError("synthetic validation could not run")
        report = json.loads((work / "local.json").read_bytes())
        statuses = [row["status"] for row in report["checks"] if row["code"] == code]
        if statuses != [CASES[code]]:
            raise ValueError("selected finding was not reproduced")
        # The baseline already warns on a partial month. Require the internal gap too.
        if code in GAP_CHECKS:
            warnings = {row["code"] for row in report["checks"] if row["status"] == "WARNING"}
            if not warnings.issuperset(GAP_CHECKS):
                raise ValueError("missing hour was not detected")
    # Keep the transient private report out of the reproducer.
    destination.mkdir(mode=0o700)
    for name, data in files.items():
        with (destination / name).open("xb") as stream:
            stream.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("code", choices=CASES)
    parser.add_argument("new_directory", type=Path)
    args = parser.parse_args()
    try:
        replay(args.code, args.new_directory)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Replay failed: {error}\n")
    print("REPRODUCED", args.code, CASES[args.code])


if __name__ == "__main__":
    main()
