"""Build invented dispatch evidence for the bundled synthetic committee workload.

The first logical processor belongs to another partition; the writer owns a
zIIP and a standard CP. The name directory contains CP (type index 1) and IIP (type index 6).
"""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from smf70 import iter_records


def with_dispatch(record, quarter):
    data = bytearray(record)
    data[4] |= 1  # PR/SM mode
    control = struct.unpack_from(">I", data, 36)[0]
    data[control+4] = 0x18  # LPAR management time support and extended DIAG204
    part, width, count = struct.unpack_from(">IHH", data, 60)
    assert count == 2
    struct.pack_into(">HI", data, part+10, 2, 1)
    struct.pack_into(">HI", data, part+width+10, 1, 0)
    # SMT disabled and separate shared logical engines. Use unequal total and
    # effective dispatch to catch accidental inclusion of PR/SM overhead.
    logical_width = 96
    pos = len(data)
    data.extend(bytes(3 * logical_width))
    struct.pack_into(">IHH", data, 68, pos, logical_width, 3)
    cp_seconds = (125, 125, 250, 300, 25, 50, 100, 50)[quarter//4]
    for index, (type_index, dispatch_seconds) in enumerate(((1, 700), (6, 600), (1, cp_seconds))):
        at = pos + index*logical_width
        struct.pack_into(">QHH", data, at, (dispatch_seconds+2)*1000000, index, 100)
        struct.pack_into(">H", data, at+14, type_index)
        struct.pack_into(">Q", data, at+16, dispatch_seconds*1000000)
        struct.pack_into(">Q", data, at+40, 900*1000000)
    # The final hour loses its standard CP comparator when a CP is dedicated.
    if quarter//4 == 7:
        struct.pack_into(">H", data, pos + 2*logical_width+10, 65535)
    names = len(data)
    for name in ("CP", "SAP", "AAP", "IFL", "ICF", "IIP"):
        data.extend(name.ljust(16).encode("cp037"))
    struct.pack_into(">IHH",data,76,names,16,6)
    struct.pack_into(">H",data,0,len(data))
    return bytes(data)


def capture():
    rows = []
    quarter = 0
    with (ROOT/"examples"/"committee.rdw").open("rb") as source:
        for record in iter_records(source):
            if record[5] == 70:
                record = with_dispatch(record, quarter)
                quarter += 1
            rows.append(record)
    return b"".join(rows)


if __name__ == "__main__":
    (ROOT/"examples"/"gp-control.rdw").write_bytes(capture())
