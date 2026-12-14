"""Restore missing synthetic native demos in a writable project copy, offline."""
import argparse
import json
from hashlib import sha256
from pathlib import Path
import runpy
import shutil
import sys
from tempfile import TemporaryDirectory


PROJECT = Path(__file__).resolve().parent
DUCKDB = "2.0.1"
GP = "889cf395d7a651d96326c9fed426aaa916037f0f7585f8ab100c6d1078a3f539"
DEMOS = {
    "examples/synthetic70.rdw": "3fadfd130ecdca9ecc8e6b8f0e132dca64c4be8f62c75adee46ba9b16f21eda6",
    "examples/evidence89.rdw": "2098d50006174f863955d86d35e7758b43c0413679876372bf5218ef2c9aa066",
    "examples/gp-control.rdw": GP,
    "samples/gp-control.rdw": GP,
}
TEXT = {
    "examples/raw-model.json": "2e9b62c28b23cf154eaafb71d7e612e289b5ccb2298d579f15bb52d5f67dd87e",
    "examples/mvm-model.json": "7acf9cf18df585e63de1d4613c5ec3c38cc5e5c553ecf4ae0e69680a945acc25",
    "examples/synthetic70-map.csv": "1726506fffb7fa031a8fb4bc63812fa9c3f067ddb10c92b553c83bd827e9c053",
}


def verify(root, *, allow_missing=False):
    missing = []
    for name, digest in (TEXT | DEMOS).items():
        path = root / name
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError(f"Unexpected symlink for {name}")
        if name in DEMOS and not path.exists():
            if not allow_missing:
                raise ValueError(f"Missing {name}. Run python native_setup.py in a writable project copy.")
            missing.append(name)
            continue
        if not path.is_file() or path.stat().st_size > 200_000:
            raise ValueError(f"Expected a small synthetic file at {name}")
        data = path.read_bytes()
        if name in TEXT:
            data = data.replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected SHA-256 for {name}. Restore the approved demo.")
    return missing


def generate(root, stage):
    import make_demo
    from test_attribution import demo_records

    examples = stage / "examples"
    make_demo.generate(examples)
    shutil.copyfile(root / "examples/raw-model.json", examples / "raw-model.json")
    (examples / "attribution.rdw").write_bytes(b"".join(demo_records()))
    # These scripts write next to __file__ and import siblings by name.
    original = sys.path[:]
    try:
        sys.path.insert(0, str(examples))
        for name in ("make_evidence.py", "make_committee.py", "make_gp_control.py"):
            script = examples / name
            shutil.copyfile(root / "examples" / name, script)
            runpy.run_path(str(script), run_name="__main__")
    finally:
        sys.path[:] = original


def prepare(root):
    missing = verify(root, allow_missing=True)
    if not missing:
        return
    with TemporaryDirectory(prefix="native-demos-") as tmp:
        examples = Path(tmp) / "examples"
        generate(root, Path(tmp))
        for name, digest in DEMOS.items():
            if sha256((examples / Path(name).name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"Generator SHA-256 mismatch for {name}")
        for name in missing:
            target = root / name
            with target.open("xb") as out:
                out.write((examples / target.name).read_bytes())
    verify(root)


def smoke_test(site, work):
    import native_engine
    import site_store

    for path in site.rglob("*"):
        if path.is_file() and not path.stat().st_size:
            raise ValueError(f"Empty Studio asset: {path.name}")
    if '<meta name="native-engine" content="1">' not in (site / "index.html").read_text(encoding="utf-8"):
        raise ValueError("Missing native Studio entry point")
    for name in ("studio-icons.json", "studio-demo.json"):
        json.loads((PROJECT / "webapp" / name).read_text(encoding="utf-8"))
    paths = [site / "demo" / name for name in
             ("synthetic70.rdw", "evidence89.rdw", "mvm-model.json", "synthetic70-map.csv")]
    store = work / "store"
    site_store.ingest(store, paths[:2], paths[3])
    report = site_store.query(store, paths[2])
    request = dict(files=[dict(key=k) for k in ("smf", "smf", "model", "mapping")],
                   formats=["rdw", "rdw"])
    studio, archive = native_engine.run(request, paths, work)
    for source, result in (("Store", report), ("Studio", studio)):
        counts = result["counts"]
        if (counts["intervals"], counts["registrations"]) != (48, 12):
            raise ValueError(f"Unexpected {source} demo counts")
    if not archive.is_file() or not studio["pages"].get("summary.html"):
        raise ValueError("Missing Studio demo report")
    print("Site check passed · 48 intervals, 12 registrations in Store and Studio")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        prepare(PROJECT)
    except (OSError, ImportError, ValueError) as error:
        sys.exit(f"Demo setup failed: {error}")
    print("Native synthetic demo files verified.")
