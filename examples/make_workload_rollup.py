"""Reconstruct an auditable two-writer WLM roll-up case from the GP binary fixture."""
import argparse
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.make_product_jobs import prepare_capture
from smf70 import iter_records


def hfp_integer(value):
    exponent = (value.bit_length() + 3) // 4
    return (((64 + exponent) << 56) | (value << (56 - 4 * exponent))).to_bytes(8, "big")


def write(root):
    root.mkdir(parents=True, exist_ok=True)
    source, model, mapping = prepare_capture(root, derive_profiles=True)
    capture = root / "workload-rollup.rdw"
    with source.open("rb") as records, capture.open("wb") as out:
        for record in iter_records(records):
            if record[5] not in (70, 72) or record[14:18] != "DM02".encode("cp037"):
                out.write(record)
                continue
            row = bytearray(record)
            product, control = (struct.unpack_from(">I", row, position)[0] for position in (28, 36))
            stamp = row[product+10:product+14].hex()
            hour, minute = int(stamp[1:3]), int(stamp[3:5])
            if hour == 14:  # No B writer measurements at UTC 12:00.
                continue
            if row[5] == 70:
                # 16/1600 and 16/800 million SU per GP second on alternating quarters.
                struct.pack_into(">I", row, control + 224, 800 if minute in (15, 45) else 1600)
            else:
                if hour == 11 and minute == 15:  # Fail one UTC 09:00 RMF service pair.
                    continue
                if hour == 13:
                    row[control+4:control+12] = "ALT     ".encode("cp037")
                period = struct.unpack_from(">I", row, 60)[0]
                if row[control+80:control+88] == "BATCH   ".encode("cp037"):
                    if hour == 10:
                        # 25 GP seconds plus the original normalized specialty SU.
                        row[period+32:period+40] = hfp_integer(252000)
                    if hour == 15 and minute == 15:
                        row[period+7] &= 0x7f  # A raw zero without measured resource evidence is not zero.
            out.write(row)
    return capture, model, mapping


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    for item in write(cli.parse_args().directory):
        print(item)
