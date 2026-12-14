"""Copy selected SMF type-subtype pairs from one unblocked RDW capture."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import tempfile

from smf70 import iter_records


# These record families use the subtype field at offset 22 in our readers.
FAMILIES = {30: "Job/STC", 70: "RMF", 72: "WLM", 89: "Product usage"}


def selector(value):
    match = re.fullmatch(r"([0-9]{2})-([0-9]{1,5})", value)
    if match:
        kind, subtype = map(int, match.groups())
        if kind in FAMILIES and subtype <= 65535:
            return f"{kind}-{subtype}"
    raise argparse.ArgumentTypeError("expected TYPE-SUBTYPE for type 30, 70, 72 or 89 and subtype 0..65535")


def copy_selected(stream, output, selected):
    kept, omitted, families = Counter(), Counter(), Counter()
    for number, record in enumerate(iter_records(stream), 1):
        kind = record[5]
        if kind not in FAMILIES:
            omitted[str(kind)] += 1
            continue
        if len(record) < 24:
            raise ValueError(f"record {number}: missing subtype for SMF {kind}")
        key = f"{kind}-{int.from_bytes(record[22:24], 'big')}"
        if key in selected:
            output.write(record)
            kept[key] += 1
        else:
            omitted[key] += 1
            families[FAMILIES[kind]] += 1
    if not kept:
        raise ValueError("no matching records, output unchanged")
    return dict(records_read=kept.total() + omitted.total(), records_written=kept.total(),
                kept=kept, omitted=omitted,
                omitted_families=families)


def filter_rdw(source, destination, selected):
    if destination.exists() and source.samefile(destination):
        raise ValueError("input and output must differ")
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        target = Path(directory) / "subset.rdw"
        with source.open("rb") as stream, target.open("wb") as output:
            summary = copy_selected(stream, output, selected)
        os.replace(target, destination)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path, help="RDW destination, replaced on success")
    parser.add_argument("--keep", required=True, nargs="+", action="extend", type=selector, metavar="TYPE-SUBTYPE",
                        help="pairs to retain for SMF 30, 70, 72 or 89, e.g. 70-1 89-1")
    args = parser.parse_args()
    try:
        result = filter_rdw(args.input, args.out, set(args.keep))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
