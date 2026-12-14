"""Reproduce both synthetic CLI reports without writing to the source tree."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, BadZipFile

ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT / "REFERENCE-RESULTS"
CASES = {
    "capacity": (14, [
        "examples/synthetic70.rdw", "examples/evidence89.rdw",
        "--model", "examples/mvm-model.json", "--map", "examples/synthetic70-map.csv",
    ]),
    "operations": (32, [
        "samples/gp-control.rdw", "--model", "samples/committee-model.json",
        "--map", "samples/committee-job-map.csv", "--peak-jobs", "--derive-profiles",
        "--cap", "samples/defined-capacity.json", "--contract", "samples/demo-contract.json",
        "--budget", "samples/demo-budget.csv", "--show-prices", "--label", "Synthetic demo",
    ]),
}
# Raw input fingerprints depend on the original endings of these two fixtures.
CRLF = {"examples/synthetic70-map.csv", "samples/demo-budget.csv"}


def digest(data):
    return sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def build(args, work):
    for name in args:
        if not name.startswith(("examples/", "samples/")):
            continue
        source = ROOT / name
        if not source.exists():
            raise ValueError(f"Missing {name}. Check the transfer and run python native_setup.py.")
        data = source.read_bytes()
        if source.suffix != ".rdw":
            data = data.replace(b"\r\n", b"\n")
            if name in CRLF:
                data = data.replace(b"\n", b"\r\n")
        dest = work / name
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(data)
    command = [sys.executable, "-X", "utf8", str(ROOT / "cost_analyzer.py"), *args,
               "--out", "report.zip"]
    subprocess.run(command, cwd=work, check=True, stdout=subprocess.DEVNULL)
    with ZipFile(work / "report.zip") as report:
        if len(report.namelist()) != len(set(report.namelist())):
            raise ValueError("Duplicate report member")
        return {name: digest(report.read(name)) for name in report.namelist()}


def differences(expected, actual):
    for name in sorted(expected.keys() | actual.keys()):
        if name not in actual:
            yield f"{name} missing"
        elif name not in expected:
            yield f"{name} unexpected"
        elif expected[name] != actual[name]:
            yield f"{name} SHA-256 mismatch"


def main():
    case = "expected.json"
    try:
        inventory = json.loads((REFERENCE / case).read_text(encoding="utf-8"))
        if not isinstance(inventory, dict) or inventory.keys() != CASES.keys():
            raise ValueError("Restore the reference inventory from the same revision.")
        failures = 0
        for case, (size, args) in CASES.items():
            expected = inventory[case]
            if not isinstance(expected, dict) or len(expected) != size:
                raise ValueError(f"Expected {size} entries in expected.json")
            with TemporaryDirectory() as temp:
                actual = build(args, Path(temp))
            checks = [("generated", actual)]
            folder = REFERENCE / case
            if folder.exists():
                checks.append(("published", {p.relative_to(folder).as_posix(): digest(p.read_bytes())
                                              for p in folder.rglob("*") if p.is_file()}))
            for label, files in checks:
                errors = list(differences(expected, files))
                for error in errors:
                    print(f"{label} {case}/{error}", file=sys.stderr)
                failures += len(errors)
                if not errors:
                    print(f"OK {label} {case} ({size} files)")
        return int(bool(failures))
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError) as error:
        print(f"Cannot verify {case} ({error})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
