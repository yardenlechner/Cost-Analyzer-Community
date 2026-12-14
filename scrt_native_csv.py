"""Decode sectioned IBM SCRT native CP037 data without changing preserved bytes."""
import csv
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Row:
    number: int
    fields: list


@dataclass(frozen=True)
class Section:
    marker: Row
    rows: list


def sections(data):
    if not data or not data.endswith(b"\x15"):
        raise ValueError("unsupported native SCRT format: expected CP037 CSV records terminated by 0x15")
    result = {}
    current = None
    for number, physical in enumerate(data[:-1].split(b"\x15"), 1):
        line = physical.decode("cp037")
        if any(not char.isprintable() for char in line):
            raise ValueError(f"unsupported native SCRT format at record {number}: unexpected control character")
        try:
            fields = next(csv.reader([line], strict=True))
        except csv.Error as exc:
            raise ValueError(f"malformed native SCRT CSV at record {number}: {exc}") from exc
        if not any(fields):
            continue
        row = Row(number, fields)
        marker = re.match(r"^==([A-Z][0-9]+)={3,}", fields[0])
        if marker:
            code = marker[1]
            if code in result or (not result and code != "B5") or len(fields) != 1:
                raise ValueError(f"unexpected or duplicate native SCRT section {code} at record {number}")
            current = Section(row, [])
            result[code] = current
        elif current is None:
            raise ValueError("unsupported native SCRT format: expected CP037 CSV with a B5 marker")
        else:
            current.rows.append(row)
    if not result:
        raise ValueError("unsupported native SCRT format: no native B5 section")
    return result
