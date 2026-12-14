"""Build an auditable workload Job/STC case from the checked-in GP capture."""
import argparse
import csv
from datetime import datetime
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_product_jobs import A, B, CPC, prepare_capture
from smf30 import parse_record
from smf70 import iter_records
from smf72 import parse_record as parse_wlm
from workload_peak_jobs import MAP_FIELDS

START = "2025-01-10T08:00:00"
RESTART = "2025-01-10T11:00:00"
TICKS_PER_MINUTE = 60 * 1_000_000 * 4096


def write(root):
    root.mkdir(parents=True, exist_ok=True)
    source, config, sids = prepare_capture(root, derive_profiles=True)
    capture = root / "workload-peak-jobs.rdw"
    assignments = root / "workload-job-map.csv"
    with source.open("rb") as records, capture.open("wb") as out:
        for row in iter_records(records):
            if row[5] == 72 and row[14:18].decode("cp037") == "DM02":
                sample = parse_wlm(row)[0]
                if sample["class_type"] == "service" and sample["workload"] == "BATCH" and sample["interval_start_local"].endswith("13:15:00"):
                    continue  # Keep the product peak evidence but break the hour's WLM match.
            if row[5] != 30:
                out.write(row)
                continue
            job = parse_record(row)
            stamp = datetime.fromisoformat(job["interval_start_local"])
            if job["sid"] != "DM01":
                out.write(row)
                continue

            record = bytearray(row)
            ident, cpu = (struct.unpack_from(">I", record, pos)[0] for pos in (32, 56))
            if job["job"] == "BATCH001" and stamp.hour >= 11:
                struct.pack_into(">I", record, ident + 64, 11 * 360000)
            out.write(record)
            if job["job"] != "ONLINE01":
                continue
            if (stamp.hour, stamp.minute) == (10, 45):
                # Independent 15-minute job from 10:55 to 11:10 with 90 CPT and 30 CPS seconds.
                record[ident:ident+8] = "CROSSJOB".encode("cp037")
                record[ident+32:ident+40] = "JOB00003".encode("cp037")
                start, end = struct.unpack_from(">QQ", record, ident + 148)
                shift = 10 * TICKS_PER_MINUTE
                struct.pack_into(">QQ", record, ident + 148, start + shift, end + shift)
                struct.pack_into(">I", record, cpu + 36, (10 * 60 + 55) * 6000)
                struct.pack_into(">II", record, cpu + 4, 9000, 3000)
                out.write(record)
                out.write(record)  # Exact repeat must not double any counter.
            if (stamp.hour, stamp.minute) == (11, 15):
                record[ident:ident+8] = "NOCLASS ".encode("cp037")
                struct.pack_into(">II", record, cpu + 4, 3000, 200)
                out.write(record)
                record[ident:ident+8] = "NORUNID ".encode("cp037")
                record[ident+64:ident+72] = bytes(8)
                struct.pack_into(">II", record, cpu + 4, 700, 100)
                out.write(record)
    with assignments.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(MAP_FIELDS)
        for lpar, sid, job, jes, reader, workload, evidence in (
            (A, "DM01", "BATCH001", "JOB00001", START, "BATCH", "Synthetic scheduler record A1"),
            (A, "DM01", "BATCH001", "JOB00001", RESTART, "ONLINE", "Synthetic restart assignment A2"),
            (A, "DM01", "ONLINE01", "STC00002", START, "ONLINE", "Synthetic started task declaration"),
            (A, "DM01", "CROSSJOB", "JOB00003", START, "BATCH", "Synthetic crossing job"),
            (B, "DM02", "OTHERJOB", "JOB00001", START, "BATCH", "Synthetic scheduler record B1"),
        ):
            writer.writerow((CPC, lpar, sid, job, jes, reader, "PLEX", "POLICY", workload, evidence))
    return capture, config, sids, assignments


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    for item in write(cli.parse_args().directory):
        print(item)
