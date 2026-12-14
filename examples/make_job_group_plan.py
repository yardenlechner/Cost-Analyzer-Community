"""Generate the binary and declarations for auditable two-run group plans."""
import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.make_product_jobs import A, B, CPC, prepare_capture
from job_group_plan import RUN, SCHEMA
from make_demo import ebcdic, smf_date
from peak_jobs import ticks
from smf70 import iter_records, parse_record
from test_smf30 import fixture
from workload_peak_jobs import MAP_FIELDS

READER = datetime(2025, 1, 10, 7)
OFFSET = timedelta(hours=2)
EPOCH = datetime(1900, 1, 1)
BATCH = (CPC, A, "DM01", "MVBATCH", "JOB00100", READER.isoformat())
STC = (CPC, A, "DM01", "MVSTC", "STC00101", READER.isoformat())


def job(run, local, minutes, cpt, cps):
    row = fixture()
    row[14:18] = ebcdic(run[2], 4)
    row[240:248] = ebcdic(run[3], 8)
    row[256:264] = ebcdic("STEP01", 8)
    row[272:280] = ebcdic(run[4], 8)
    reader = datetime.fromisoformat(run[-1])
    struct.pack_into(">I", row, 304, (reader.hour*3600 + reader.minute*60) * 100)
    row[308:312] = smf_date(reader)
    start, end = local - OFFSET, local - OFFSET + timedelta(minutes=minutes)
    struct.pack_into(">QQ", row, 388, ticks(start, EPOCH), ticks(end, EPOCH))
    struct.pack_into(">II", row, 424, cpt*100, cps*100)
    struct.pack_into(">I", row, 456, (local.hour*3600 + local.minute*60) * 100)
    row[460:464] = smf_date(local)
    return row


def write_inputs(root):
    root.mkdir(parents=True, exist_ok=True)
    paths = [root / ("job-group-" + ending) for ending in
             ("capture.rdw", "model.json", "sid-map.csv", "workload-map.csv", "move.json", "scale.json")]
    binary, model, sid_map, workload_map, move, scale = paths
    with TemporaryDirectory() as temp:
        source, source_model, source_map = prepare_capture(Path(temp), derive_profiles=True)
        model.write_bytes(source_model.read_bytes())
        sid_map.write_bytes(source_map.read_bytes().replace(b"\r\n", b"\n"))
        with source.open("rb") as records, binary.open("wb") as out:
            for record in iter_records(records):
                if record[5] == 30:
                    continue
                if record[5] == 70 and record[14:18] == ebcdic("DM01", 4) and parse_record(record).start.hour == 11:
                    row = bytearray(record)
                    control = struct.unpack_from(">I", row, 36)[0]
                    struct.pack_into(">II", row, control + 224, 80, 1)  # 0.2 million SU per second, not 0.1.
                    record = row
                out.write(record)
            # 5 min at the first hour's rate and 10 min at the later writer's rate.
            cross = job(BATCH, READER.replace(hour=10, minute=55), 15, 180, 0)
            out.write(cross)
            out.write(cross)  # Repeated file fragment must not double the move.
            out.write(job(STC, READER.replace(hour=11, minute=15), 15, 45, 5))
            restart = (*BATCH[:-1], READER.replace(minute=2).isoformat())
            out.write(job(restart, READER.replace(hour=11, minute=30), 15, 30, 0))
            # A selected run has two entirely out-of-horizon rows. Neither belongs to the half-open move.
            out.write(job(STC, READER.replace(hour=7, minute=45), 15, 20, 0))
            out.write(job(STC, READER.replace(hour=16), 15, 20, 0))
    with workload_map.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(MAP_FIELDS)
        writer.writerow((*BATCH, "PLEX", "POLICY", "BATCH", "Synthetic operator assignment for MVBATCH"))
        writer.writerow((*STC, "PLEX", "POLICY", "ONLINE", "Synthetic operator assignment for MVSTC"))
    jobs = [dict(zip(RUN, row)) for row in (BATCH, STC)]
    move.write_text(json.dumps(dict(schema=SCHEMA, move=dict(
        target=dict(cpc=CPC,lpar=B), jobs=jobs,
        product_membership="fixed")), indent=2) + "\n", encoding="utf-8")
    scale.write_text(json.dumps(dict(schema=SCHEMA, scale=dict(factor="0.5", jobs=jobs,
        product_membership="fixed")), indent=2) + "\n", encoding="utf-8")
    (root/"job-group-shift.json").write_text(json.dumps(dict(schema=SCHEMA, shift=dict(
        hours=1, jobs=jobs, product_membership="fixed")), indent=2) + "\n", encoding="utf-8")
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    for item in write_inputs(args.directory):
        print(item)
    print(args.directory/"job-group-shift.json")
