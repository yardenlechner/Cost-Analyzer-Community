"""Context-local SMF text decoding and advisory code page clues."""
from contextlib import contextmanager
from contextvars import ContextVar
import re
import struct

ENCODINGS = ("cp037", "cp1047", "cp500", "cp1140", "cp424")
_current = ContextVar("smf_encoding", default="cp037")
# All six differences from CP037, checked against iconv IBM1047.
_1047 = str.maketrans("¬Ý^[]¨", "^[¬Ý¨]")


@contextmanager
def use(encoding):
    """Select a code page only for this import. Auto retains legacy CP037."""
    if encoding in (None, "auto"):
        encoding = "cp037"
    if encoding not in ENCODINGS:
        raise ValueError("Unsupported SMF code page")
    token = _current.set(encoding)
    try:
        yield
    finally:
        _current.reset(token)


def decode(data):
    page = _current.get()
    if page == "cp1047":
        return data.decode("cp037").translate(_1047)
    return data.decode(page)


# Directory position, minimum section size and identifier slices for each layout.
_NAMES = {
    (30, 2): (32, 164, ((0, 8), (16, 24))),
    (30, 3): (32, 164, ((0, 8), (16, 24))),
    (70, 1): (60, 9, ((0, 8),)),
    (72, 3): (36, 128, ((4, 12), (80, 88), (120, 128))),
    (89, 1): (44, 72, ((0, 16), (16, 32), (40, 48))),
}


def _names(record, layout):
    kind = record[5]
    pos, minimum, slices = layout
    if kind in (70, 72):
        header = 28 + 8 * int.from_bytes(record[24:26], "big")
        if header < 68:
            return
    elif kind == 89:
        header = max(52, 24 + int.from_bytes(record[24:28], "big"))
    else:
        header = 64
    if len(record) < header:
        return
    yield record[14:18]
    offset, size, count = struct.unpack_from(">IHH", record, pos)
    if offset < header or size < minimum or offset + count * size > len(record):
        return
    for i in range(min(count, 4)):
        start = offset + i * size
        for a, b in slices:
            yield record[start + a:start + b]


class Probe:
    """Look only for distinctive patterns. Never store identifiers or change decoding."""

    def __init__(self):
        self._remaining = 256
        self._clues = set()

    def observe(self, record):
        # Constant-time header filter so unrelated traffic cannot exhaust the sample.
        if not self._remaining or len(record) < 24 or record[5] not in (30, 70, 72, 89):
            return
        layout = _NAMES.get((record[5], int.from_bytes(record[22:24], "big")))
        if not layout or int.from_bytes(record[:2], "big") != len(record) or record[2:4] != bytes(2):
            return
        self._remaining -= 1
        for field in _names(record, layout):
            # Common letters and digits alone cannot distinguish these pages.
            hebrew = field.decode("cp424", errors="replace")
            if re.search(r"[\u05d0-\u05ea]{3}", hebrew) and "\ufffd" not in hebrew:
                self._clues.add(("cp424", "a run of Hebrew letters"))
            if re.search(rb"\xad[^\xad\xbd]+\xbd", field):
                self._clues.add(("cp1047", "paired square brackets"))
            if re.search(rb"\x4a[^\x4a\x5a]+\x5a", field):
                self._clues.add(("cp500", "paired square brackets"))

    def result(self):
        if len(self._clues) == 1:
            page, reason = next(iter(self._clues))
            return dict(suggested=page, message=(
                f"Sampled names show {reason} under {page.upper()}. "
                "Confirm with the source site before switching. Auto keeps CP037."))
        return dict(suggested=None, message=(
            "No unique code page clue in sampled names. Auto keeps CP037. "
            "Check the source code page if names look wrong."))
