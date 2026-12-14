"""Generate repeating LPAR means for the hosted Overview regression."""
from pathlib import Path
import struct
import sys

from examples.benchmark_month_capture import make_inputs
from make_demo import HEADER_LENGTH, PRODUCT_LENGTH


def make_capture(directory, numeric=False, include_order=False):
    # Crossing the monthly boundary adds the comparison roster to the report.
    hours = 745 if include_order else 744
    capture, model, mapping, names = make_inputs(directory, hours, 4, 20, True)
    if numeric:
        # Object property enumeration would put 2 before 3.
        for path in (model, mapping):
            text = path.read_text(encoding="utf-8")
            for name, alias in zip(names, ("1", "3", "2", "4")):
                text = text.replace(name, alias)
            path.write_text(text, encoding="utf-8")
    data = bytearray(capture.read_bytes())
    offset = index = 0
    while offset < len(data):
        if data[offset + 5] == 70:
            hour, slot = divmod(index, 12)
            lp = slot % 4 + 1
            # Hour 0 has three 2/3 means plus 1. Hour 1 has two eligible
            # odd writers at 2/3 each. Later samples are all zero.
            value = (hour == 0 and (lp == 4 or slot < 8)) or (hour == 1 and lp % 2 and slot < 8)
            if numeric:
                value = int(hour == 0 and (lp == 4 or slot < 8)) + int(hour == 0 and lp == 3)
            struct.pack_into(">I", data, offset + HEADER_LENGTH + PRODUCT_LENGTH + 36, int(value))
            index += 1
        offset += struct.unpack_from(">H", data, offset)[0]
    assert index == hours * 12
    capture.write_bytes(data)


if __name__ == "__main__":
    make_capture(Path(sys.argv[1]), "--numeric" in sys.argv, "--order" in sys.argv)
