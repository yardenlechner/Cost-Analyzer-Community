"""Check a local source transfer against a trusted manifest from the same release."""

from hashlib import sha256
from pathlib import Path
import re
import stat
import sys

MANIFEST = "community-files.sha256"
ENTRY = re.compile(r"([0-9a-f]{64})  ((?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*)")
DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:[.]|$)", re.I)


def read_text_bytes(name):
    path = Path(".")
    for part in name.split("/"):
        path /= part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("link or reparse point")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("expected a regular file")
    return path.read_bytes().replace(b"\r\n", b"\n")


def load_manifest():
    lines = read_text_bytes(MANIFEST).decode("ascii").split("\n")
    if len(lines) < 3 or lines[-2:] != [f"# {len(lines) - 2} files", ""]:
        raise ValueError("missing or incomplete file count")
    entries = {}
    for number, line in enumerate(lines[:-2], 1):
        match = ENTRY.fullmatch(line)
        if not match:
            raise ValueError(f"invalid entry at line {number}")
        digest, name = match.groups()
        if name in entries or name == MANIFEST or any(
            part.endswith(".") or DEVICE.match(part) for part in name.split("/")
        ):
            raise ValueError(f"duplicate or unsafe entry at line {number}")
        entries[name] = digest
    return entries


def main():
    try:
        entries = load_manifest()
    except (OSError, ValueError) as error:
        reason = str(error) if type(error) is ValueError else type(error).__name__
        print(f"Cannot verify {MANIFEST} ({reason}). Restore the complete manifest.", file=sys.stderr)
        return 1

    failures = 0
    for name, expected in entries.items():
        try:
            if sha256(read_text_bytes(name)).hexdigest() == expected:
                continue
            reason = "SHA-256 mismatch"
        except OSError as error:
            reason = type(error).__name__
        except ValueError as error:
            reason = str(error)
        print(f"{name} ({reason})", file=sys.stderr)
        failures += 1

    if failures:
        print(f"{failures} of {len(entries)} files failed. Restore them from the same release.", file=sys.stderr)
        return 1
    print(f"Verified {len(entries)} source files with SHA-256.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
