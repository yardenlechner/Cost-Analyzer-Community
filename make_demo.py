"""Generate a small synthetic RDW file for local SMF 70-1 decoder testing.

All values and identifiers are invented. This is a partial-field binary fixture,
not output from z/OS or an input qualified for use with IBM SCRT. Documented
field offsets include the RDW at byte zero. No third-party sample bytes are used.
"""

import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct

# Only the fields needed by this demonstration are populated.
HEADER_LENGTH = 156
PRODUCT_LENGTH = 128
CPU_CONTROL_LENGTH = 128
PARTITION_LENGTH = 96
START = datetime(2025, 1, 10, 8)
QUARTER_HOUR = timedelta(minutes=15)
DELTAS = (-3, -1, 1, 3)
# CPC alias, made-up sequence, SID, reporting LPAR name and partition number.
SYSTEMS = (
    ("CPC-A", 1, "DM01", "DEMOA1", 1, (70, 85, 100, 80)),
    ("CPC-A", 1, "DM02", "DEMOA2", 2, (65, 60, 55, 65)),
    ("CPC-B", 2, "DM03", "DEMOB1", 1, (85, 76, 93, 107)),
)


def packed(digits):
    return bytes.fromhex(digits + "F")


def smf_date(moment):
    return packed(f"0{moment.year - 1900:03d}{moment.timetuple().tm_yday:03d}")


def ebcdic(label, width):
    if len(label) > width:
        raise ValueError(f"label does not fit: {label}")
    return label.ljust(width).encode("cp037")


def rdw_record(system, start, lac):
    cpc, sequence, sid, _, reporting_partition, _ = system
    partitions = [s for s in SYSTEMS if s[0] == cpc]
    product = HEADER_LENGTH
    cpu = product + PRODUCT_LENGTH
    partition = cpu + CPU_CONTROL_LENGTH
    record = bytearray(partition + len(partitions) * PARTITION_LENGTH)
    end = start + QUARTER_HOUR
    struct.pack_into(">H", record, 0, len(record))
    record[4:6] = bytes((0xDE, 70))
    hundredths = ((end.hour * 60 + end.minute) * 60 + end.second) * 100
    struct.pack_into(">I", record, 6, hundredths)
    record[10:14] = smf_date(end)
    record[14:18] = ebcdic(sid, 4)
    record[18:22] = ebcdic("RMF", 4)
    struct.pack_into(">HH", record, 22, 1, (HEADER_LENGTH - 28) // 8)
    struct.pack_into(">IHH", record, 28, product, PRODUCT_LENGTH, 1)
    struct.pack_into(">IHH", record, 36, cpu, CPU_CONTROL_LENGTH, 1)
    struct.pack_into(">IHH", record, 60, partition, PARTITION_LENGTH, len(partitions))
    record[product + 2:product + 10] = ebcdic("RMF", 8)
    record[product + 10:product + 14] = packed("0" + start.strftime("%H%M%S"))
    record[product + 14:product + 18] = smf_date(start)
    record[product + 18:product + 22] = packed("1500000")
    struct.pack_into(">I", record, product + 24, 900)
    record[product + 50] = reporting_partition
    struct.pack_into(">H", record, cpu, 0x3931)
    record[cpu + 5] = 0x90  # STSI available and LPAR rolling utilization provided.
    struct.pack_into(">II", record, cpu + 32, 256, lac)
    record[cpu + 74:cpu + 78] = ebcdic("02", 4)
    record[cpu + 78:cpu + 94] = ebcdic(f"{sequence:016d}", 16)
    for index, entry in enumerate(partitions):
        position = partition + index * PARTITION_LENGTH
        record[position:position + 8] = ebcdic(entry[3], 8)
        record[position + 8] = entry[4]
    return bytes(record)


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "synthetic70.rdw").open("wb") as binary:
        for hour in range(4):
            for quarter, delta in enumerate(DELTAS):
                start = START + timedelta(hours=hour) + quarter * QUARTER_HOUR
                for system in SYSTEMS:
                    binary.write(rdw_record(system, start, system[5][hour] + delta))

    with (directory / "synthetic70-map.csv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(("sid", "cpc", "lpar"))
        for cpc, _, sid, lpar, _, _ in SYSTEMS:
            writer.writerow((sid, cpc, lpar))

    # Hand-calculated expected data, independent of the analysis engine.
    expected = {
        "source": "synthetic, purpose-built for this demonstration",
        "date": START.date().isoformat(),
        "raw_70_1_record_count": 48,
        "hour_start_labels": ["08:00", "09:00", "10:00", "11:00"],
        "interval_minutes": 15,
        "quarter_hour_deltas_from_hour_mean": list(DELTAS),
        "lpar_hourly_msu": {"DEMOA1": [70, 85, 100, 80], "DEMOA2": [65, 60, 55, 65], "DEMOB1": [85, 76, 93, 107]},
        "cpc_hourly_msu": {"CPC-A": [135, 145, 155, 145], "CPC-B": [85, 76, 93, 107]},
        "peak_msu": {"CPC-A": 155, "CPC-B": 107},
        "sum_of_independent_lpar_maxima": {"CPC-A": 165, "CPC-B": 107},
        "omitted": "SMF 89 coverage, IBM-approved product or invoice semantics, unused optional sections",
        "sources": {
            "header": "https://www.ibm.com/docs/en/zos/3.1.0?topic=rm-headerself-defining-section-56",
            "product": "https://www.ibm.com/docs/en/zos/3.2.0?topic=mapping-rmf-product-section",
            "cpu_control": "https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-cpu-control-section",
            "partition": "https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-prsm-partition-data-section",
        },
    }
    (directory / "synthetic70-expected.json").write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", nargs="?", type=Path, default=Path(__file__).parent / "examples")
    generate(cli.parse_args().directory)
