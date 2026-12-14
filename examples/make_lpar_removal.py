"""Three writers from the checked-in paired RMF source, with distinct captured peaks."""
import argparse
import csv
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_product_jobs import A, B, CPC, prepare_capture
from make_demo import ebcdic
from smf70 import iter_records, parse_record as parse_70
from smf72 import parse_record as parse_72

OTHER = "3931-02-0000000000000002"
OTHER_LPAR = "DEMOX"
SHARED = "SHARED-SCOPE"
SELECTED = "SELECTED-ONLY"
RETAINED = "RETAINED-ONLY"
GAPS = {"selected-before":("DM01","T10:15:"), "selected-after":("DM01","T12:15:"),
        "resident-after":("DM02","T13:15:")}


def write_inputs(root, *, gap=None):
    root.mkdir(parents=True, exist_ok=True)
    capture, config, mapping = (root / f"lpar-removal-{suffix}" for suffix in ("capture.rdw","model.json","sid-map.csv"))
    with TemporaryDirectory() as scratch:
        base, model, _ = prepare_capture(Path(scratch),derive_profiles=True)
        spec = json.loads(model.read_text())
        spec["cpcs"][OTHER] = [OTHER_LPAR]
        spec["registration_systems"].append(dict(cpc=OTHER,lpar=OTHER_LPAR,sid="DM03",system="SYS3"))
        spec["products"] = {
            label: {"activity": {"type":"no89","members": [dict(cpc=CPC,lpar=name) for name in names]}}
            for label,names in ((SHARED,(A,B)),(SELECTED,(A,)),(RETAINED,(B,)))
        }
        spec["products"]["OTHER-ONLY"] = {"activity": {"type":"no89","members":[dict(cpc=OTHER,lpar=OTHER_LPAR)]}}
        with base.open("rb") as stream, capture.open("wb") as output:
            for raw in iter_records(stream):
                kind = raw[5]
                if kind not in (70,72,89):
                    continue
                sid = raw[14:18].decode("cp037")
                original = bytearray(raw)
                if sid == "DM01":
                    external = bytearray(raw)
                    external[14:18] = ebcdic("DM03",4)
                    if kind == 89:
                        external[128:136] = ebcdic("SYS3",8)
                    else:
                        product = struct.unpack_from(">I",external,28)[0]
                        external[product+96:product+104] = ebcdic("SYS3",8)
                    if kind == 70:
                        control = struct.unpack_from(">I",external,36)[0]
                        external[control+78:control+94] = ebcdic("0000000000000002",16)
                    output.write(external)
                if kind == 70 and sid == "DM02":
                    # Retain the same service seconds but give this test writer a
                    # different recorded CPU adjustment factor during each block.
                    time = parse_70(raw).start.hour
                    numerator,denominator = (1,4) if time < 10 else (1,6) if time < 12 else (17,2)
                    control = struct.unpack_from(">I",original,36)[0]
                    actual,scale = struct.unpack_from(">II",original,control+224)
                    struct.pack_into(">II",original,control+224,actual*denominator,scale*numerator)
                if kind == 72 and gap:
                    writer, clock = GAPS[gap]
                    row = parse_72(raw)[0]
                    if sid == writer and clock in row["interval_start_local"] and row["class_type"] == "service" and row["workload"] == "BATCH":
                        period = struct.unpack_from(">I",original,60)[0]
                        original[period+7] &= 0x7f
                output.write(original)
    config.write_text(json.dumps(spec,indent=2)+"\n",encoding="utf-8")
    with mapping.open("w",newline="",encoding="utf-8") as output:
        writer=csv.writer(output,lineterminator="\n")
        writer.writerows([("sid","cpc","lpar"),("DM01",CPC,A),("DM02",CPC,B),("DM03",OTHER,OTHER_LPAR)])
    return capture,config,mapping


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    cli.add_argument("--gap",choices=tuple(GAPS))
    args=cli.parse_args()
    for path in write_inputs(args.directory,gap=args.gap):
        print(path)
