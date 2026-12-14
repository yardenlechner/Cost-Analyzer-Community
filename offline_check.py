"""Run the public engine example and optionally verify offline UI packaging."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
FIXTURES = {
    "synthetic70.rdw": "3fadfd130ecdca9ecc8e6b8f0e132dca64c4be8f62c75adee46ba9b16f21eda6",
    "evidence89.rdw": "2098d50006174f863955d86d35e7758b43c0413679876372bf5218ef2c9aa066",
    "synthetic70-map.csv": "eb7e92e4ee31b406d923de36bf006f97d64ea42fe3dc202e997d33b86881bd9d",
    "mvm-model.json": "7acf9cf18df585e63de1d4613c5ec3c38cc5e5c553ecf4ae0e69680a945acc25",
}
PYODIDE = {
    "pyodide.asm.wasm": "a50dd1843f805a0b7c45b61037ee0d7b26dfe85efe0e18ef95a34ad24e401f5f",
    "python_stdlib.zip": "16611534726e5d8ac2bd8f926410b2dcb8d6f49aa24913463533b457a2115c16",
    "pyodide.js": "b4cb23a53aba19c221659b9fb40a2f18281d685691dc06647fb0afd0681baf98",
    "pyodide.asm.js": "6b4c90de5b7172873f04f21884d0e9d2274e305fe32116558fe3e4fbe3618d51",
    "pyodide-lock.json": "9c45b916001a750f4102fc287494f3eab215909c7535c626a20db80fd6333e2c",
}


def verified(path, digest):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or linked file: {path.name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return data


def fixtures():
    directory = ROOT / "examples"
    if directory.is_symlink():
        raise ValueError("linked examples directory")
    return {name: verified(directory / name, digest) for name, digest in FIXTURES.items()}


def check_engine(work):
    for name, data in fixtures().items():
        (work / name).write_bytes(data)
    result = subprocess.run(
        [sys.executable, "-B", ROOT / "cost_analyzer.py", "synthetic70.rdw", "evidence89.rdw",
         "--model", "mvm-model.json", "--map", "synthetic70-map.csv", "--out", "report.zip"],
        cwd=work, check=True, stdout=subprocess.PIPE)
    counts = json.loads(result.stdout)
    if [counts[key] for key in ("records_read", "intervals", "registrations")] != [60, 48, 12]:
        raise ValueError("unexpected engine counts")
    with ZipFile(work / "report.zip") as archive:
        report = json.loads(archive.read("capacity.json"))
        peaks = sorted((p["cpc"], p["peak_msu"], p["hours"]) for p in report["peaks"]
                       if p["product"] is None and p["coverage_complete"])
        if report["missing"] or peaks != [("CPC-A", "155", ["2025-01-10T10:00:00"]),
                                          ("CPC-B", "107", ["2025-01-10T11:00:00"])]:
            raise ValueError("unexpected CPC peaks or coverage")
    print("PASS engine: 60 records, 48 intervals, 12 registrations, CPC-A 155, CPC-B 107", flush=True)


def check_ui(work):
    from browser import build, build_runtime
    from webapp import build as web

    runtime = ROOT / "runtime-assets"
    for name, digest in PYODIDE.items():
        verified(runtime / name, digest)
    with ZipFile(runtime / "workbench-python.zip") as archive:
        if sorted(archive.namelist()) != sorted(build_runtime.SOURCES):
            raise ValueError("runtime file list differs from browser/build_runtime.py")
        for name in build_runtime.SOURCES:
            if archive.read(name) != (ROOT / name).read_bytes():
                raise ValueError(f"runtime source mismatch: {name}")
    worker = "browser-workbench-worker.js"
    if (build.build() != (ROOT / "SMF-Workbench.html").read_text(encoding="utf-8") or
            (ROOT / worker).read_bytes() != (ROOT / "browser" / worker).read_bytes()):
        raise ValueError("standalone viewer mismatch; check browser/build.py")
    site = work / "hosted"
    web.build(site, "hosted")
    if 'href="/signout-with-chatgpt"' not in (site / "index.html").read_text(encoding="utf-8"):
        raise ValueError("hosted sign-out missing")
    bundle = work / "bundle.zip"
    web.bundle(bundle)
    with ZipFile(bundle) as archive:
        archive.extractall(work)
    launcher = work / "Cost-Analyzer-Workbench" / "start.py"
    subprocess.run([sys.executable, "-B", launcher, "--check"], cwd=work, check=True)
    print("PASS runtime, viewer, hosted build and extracted portable bundle")


def main():
    sys.dont_write_bytecode = True
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-only", action="store_true", help="skip browser checks")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        check_engine(Path(directory))
        if not args.engine_only:
            check_ui(Path(directory))


if __name__ == "__main__":
    main()
