"""Generate the synthetic two-LPAR Job/STC report used by the demo and acceptance tests."""
import csv
import json
import struct
from datetime import datetime
from pathlib import Path

from cost_analyzer import build
from examples.make_evidence import record as registration_record
from smf70 import iter_records, parse_record


EXAMPLES = Path(__file__).resolve().parent
CPC = "3931-02-0000000000000001"
PRODUCT = "DEMO <REGISTERED>"
A, B = "DEMOA1", "DEMOA2"


def clock(hour):
    return datetime(2025, 1, 10, hour)


def prepare_capture(directory, *, missing_registration=False, zero_b=False, ranking=False, derive_profiles=False):
    model = json.loads((EXAMPLES / "committee-model.json").read_text())
    model["cpcs"][CPC].append(B)
    model["registration_systems"].append(dict(cpc=CPC, lpar=B, sid="DM02", system="SYS2"))
    model["products"][PRODUCT] = model["products"].pop("DEMO-REGISTERED")
    model["products"]["NEVER"] = {"activity": {"type": "no89", "members": "NONE"}}
    model["products"]["B-ONLY"] = {"activity": {"type": "no89", "members": [{"cpc": CPC, "lpar": B}]}}
    config = directory / "config.json"
    config.write_text(json.dumps(model))
    mapping = directory / "map.csv"
    with mapping.open("w", newline="") as stream:
        csv.writer(stream).writerows([("sid", "cpc", "lpar"), ("DM01", CPC, A), ("DM02", CPC, B)])

    capture = directory / "two-lpars.rdw"
    source_name = "gp-control.rdw" if derive_profiles else "committee.rdw"
    with (EXAMPLES / source_name).open("rb") as source, capture.open("wb") as out:
        for original in iter_records(source):
            if original[5] not in ((30, 70, 72) if derive_profiles else (30, 70)):
                continue
            a = bytearray(original)
            b = bytearray(original)
            b[14:18] = "DM02".encode("cp037")
            if a[5] in (70, 72):
                product = struct.unpack_from(">I", b, 28)[0]
                b[product + 50] = 2  # Writer partition index.
                b[product + 96:product + 104] = "SYS2    ".encode("cp037")
            if a[5] == 70:
                sample = parse_record(a)
                control = struct.unpack_from(">I", b, 36)[0]
                if ranking:
                    # 16/1600 = 0.01 million SU / CPU second, versus 0.1 on A.
                    struct.pack_into(">II", b, control + 224, 1600, 1)
                # B's isolated product peak ties A at 14, but its CPC peak is at 15.
                lac = 1
                if sample.start.hour == 14:
                    lac = (68, 69, 69, 69)[sample.start.minute // 15]
                elif sample.start.hour == 15:
                    lac = 250
                struct.pack_into(">I", b, control + 36, 0 if zero_b else lac)
                if derive_profiles and sample.start.hour == 14:
                    engines = struct.unpack_from(">I", b, 68)[0]
                    struct.pack_into(">H", b, engines + 10, 65535)  # B loses shared-CP evidence.
            elif a[5] == 30:
                ident = struct.unpack_from(">I", a, 32)[0]
                if ranking:
                    cpu = struct.unpack_from(">I", a, 56)[0]
                    local_time = struct.unpack_from(">I", a, cpu + 36)[0]
                    if local_time == 12 * 360000 and a[ident:ident+8] == "ONLINE01".encode("cp037"):
                        for prefix, base, template in (("A", 0, a), ("B", 100, b)):
                            for index in range(1, 27):
                                run = bytearray(template)
                                run[ident:ident+8] = f"{prefix}{index:07d}".encode("cp037")
                                struct.pack_into(">I", run, cpu + 4, (base + index) * 100)
                                out.write(run)
                        a[ident:ident+8] = "MISSINGS".encode("cp037")
                        struct.pack_into(">H", a, cpu + 2, 0xa000)  # CPS timer unavailable.
                        out.write(a)
                    continue
                if a[ident:ident+8] == "ONLINE01".encode("cp037"):
                    a[ident+32:ident+40] = "STC00002".encode("cp037")
                b[ident:ident+8] = "OTHERJOB".encode("cp037")
            out.write(a)
            out.write(b)
        for hour in range(8, 16):
            for sid, system, active in (("DM01", "SYS1", hour == 11),
                                         ("DM02", "SYS2", hour in (8, 14))):
                if missing_registration and sid == "DM02" and hour == 9:
                    continue
                row = registration_record(sid, clock(hour), int(active))
                row[128:136] = system.ljust(8).encode("cp037")
                out.write(row)
    return capture, config, mapping


def build_capture(directory, *, missing_registration=False, zero_b=False, ranking=False,
                  job_hours=(), all_job_hours=False, derive_profiles=False):
    capture, config, mapping = prepare_capture(directory, missing_registration=missing_registration,
                                               zero_b=zero_b, ranking=ranking, derive_profiles=derive_profiles)
    output = directory / "output.zip"
    build([capture], output, config, mapping=mapping, job_windows=True,
          job_hours=job_hours, all_job_hours=all_job_hours, derive_profiles=derive_profiles)
    return output
