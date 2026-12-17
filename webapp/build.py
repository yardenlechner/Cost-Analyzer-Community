"""Build the private-hosted static site or a self-contained Python launcher ZIP."""
from argparse import ArgumentParser
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import hashlib
import json
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
RUNTIME = ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "pyodide-lock.json",
           "python_stdlib.zip", "workbench-python.zip", "NOTICE.txt", "LICENSE-Pyodide.txt",
           "LICENSE-Python.txt")
DEMO = ("synthetic70.rdw", "evidence89.rdw", "mvm-model.json", "synthetic70-map.csv", "demo-contract-product-costs.csv")
LEGACY_DEMO = ("gp-control.rdw", "committee-model.json", "committee-job-map.csv",
               "defined-capacity.json", "demo-contract.json", "demo-budget.csv")
ASSETS = ("studio-coverage.js", "studio-evidence-data.js", "studio-billing.js", "studio-evidence.js", "studio-investigation.js", "studio-optimization.js", "studio-advisor.js", "studio-advisor-history.js", "studio-advisor-products.js", "studio-advisor-window.js", "studio.js",
          "studio.css", "studio-machines.js", "trends.js", "trends.css", "inter.woff2",
          "LICENSE-Inter.txt", "LICENSE-Lucide.txt", "app.css", "app.js", "validation-center.js", "validation-worker.js", "analysis.js", "prepare-worker.js", "scan-worker.js", "diagnose.js", "hash-worker.js", "saved-worker.js", "site-model.js", "daily-coverage.js", "mark.svg", "report-nav.js")


def native_workbench():
    """Adapt the maintained specialized form for the loopback launcher only."""
    from browser.build import build as build_workbench

    html = build_workbench()
    for old, new in (
        ("<head>", '<head><meta name="native-engine" content="1">'),
        ("Choose an SMF file to explore CPU usage, WLM classes, product registrations and job activity. Check how much of each hour the records cover.",
         "Use the files selected in Studio. To change the selection, return to Studio and reopen this form."),
        ("./browser-workbench-worker.js", "./native-worker.js"),
        ("in your browser without sending them to a server", "on this device"),
        ("Processed in your browser", "Local Python · On this device"),
        ("Full analysis uses the original Python engine.",
         "Quick and full analysis send inputs to Python on this computer. "
         "No files go to a remote service."),
        ("Loading the local Workbench engine… The first load may take a moment.",
         "Preparing files for local Python…"),
    ):
        if html.count(old) != 1:
            raise ValueError(f"Update the native Workbench adapter for {old!r}")
        html = html.replace(old, new)
    return html


def jcl_templates():
    """Package the two reviewed jobs with slots for literal data set names."""
    templates = {}
    for profile in ("base", "full"):
        name = f"CA{profile.upper()}.jcl"
        job = (PROJECT / "docs" / "smf" / name).read_text(encoding="ascii")
        source, output = "YOUR.SMF.DAILY", f"&SYSUID..CA.{profile.upper()}.D001"
        if job.count(source) != 1 or job.count(output) != 1 or job.index(source) >= job.index(output):
            raise ValueError(f"Update the Studio DSN slots for {name}")
        before, rest = job.split(source)
        middle, after = rest.split(output)
        longest = before + "X" * 44 + middle + "X" * 44 + after
        if any(len(line) > 71 for line in longest.splitlines()):
            raise ValueError(f"JCL exceeds column 71 in {name}")
        templates[profile] = dict(name=name, before=before, middle=middle, after=after)
    return templates


def build(output, mode):
    """Write only allowlisted public code, runtime and checked-in synthetic fixtures."""
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Build destination must be empty: {output}")
    output.mkdir(parents=True, exist_ok=True)
    native = mode == "native"
    if native:
        mode = "local"
        copyfile(HERE / "native-worker.js", output / "native-worker.js")
        copyfile(HERE / "site-history.js", output / "site-history.js")
    for name in ASSETS:
        if native and name == "inter.woff2" and not (HERE / name).is_file():
            continue
        copyfile(HERE / name, output / name)
    if native:
        import smf_encoding
        from native_engine import character_table
        tables = {}
        for encoding in smf_encoding.ENCODINGS:
            with smf_encoding.use(encoding):
                tables[encoding] = character_table()
        with (output / "scan-worker.js").open("a", encoding="utf-8") as worker:
            worker.write(f"\nself.characterTables = {json.dumps(tables)};\n")
    # Keep the static Lucide icons and synthetic examples separate from application code.
    icons = (HERE / "studio-icons.json").read_text(encoding="utf-8")
    demos = (HERE / "studio-demo.json").read_text(encoding="utf-8")
    (output / "studio-data.js").write_text(
        f"const studioIcons = {icons};\nconst studioDemos = {demos};\n"
        f"const studioJcl = {json.dumps(jcl_templates())};\n", encoding="utf-8")
    logout = {'hosted': '/signout-with-chatgpt', 'local': '/logout'}[mode]
    action = (f'<form action="{logout}" method="post"><button class="session-action" type="submit">Sign out</button></form>'
              if mode == "local" else f'<a class="session-action" href="{logout}">Sign out</a>')
    html = (HERE / "index.html").read_text(encoding="utf-8").replace("<!-- SESSION_ACTION -->", action)
    if native:
        html = html.replace('<script defer src="./studio.js"></script>',
                            '<script defer src="./site-history.js"></script>\n  <script defer src="./studio.js"></script>')
        html = html.replace("<head>", '<head>\n  <meta name="native-engine" content="1">', 1)
    (output / "index.html").write_text(html, encoding="utf-8")
    name = "SMF-Workbench.html"
    legacy = native_workbench() if native else (PROJECT / name).read_text(encoding="utf-8")
    # Normal submission is handled by the legacy JS. Do not fall back to
    # a network request containing selected file names if the handler is absent.
    (output / name).write_text(legacy.replace('<form id="full-form">', '<form id="full-form" method="dialog">'), encoding="utf-8")
    if not native:
        copyfile(PROJECT / "browser-workbench-worker.js", output / "browser-workbench-worker.js")
    copyfile(PROJECT / "browser/smf-engine.js", output / "smf-engine.js")
    for folder, files in (("runtime-assets", RUNTIME), ("samples", LEGACY_DEMO), ("demo", DEMO)):
        if native and folder == "runtime-assets":
            continue
        (output / folder).mkdir()
        source = PROJECT / ("examples" if folder == "demo" else folder)
        for name in files:
            copyfile(source / name, output / folder / name)
    for name in ("demo-contract.json", "demo-budget.csv"):
        copyfile(PROJECT / "samples" / name, output / "demo" / name)


def bundle(output):
    """Create a relocatable archive with no checked-out repository or install needed."""
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temporary:
        dist = Path(temporary) / "site"
        build(dist, "local")
        entries = {"start.py": HERE / "serve.py", "README.md": HERE / "README.md",
                   "LICENSE": PROJECT / "LICENSE", "NOTICE": PROJECT / "NOTICE"}
        entries.update({path.relative_to(dist.parent).as_posix(): path for path in dist.rglob("*") if path.is_file()})
        names = tuple(sorted(entries))
        manifest = []
        with ZipFile(output, "w") as archive:
            def write(name, data):
                archive.writestr(ZipInfo(f"Cost-Analyzer-Workbench/{name}"), data,
                                 compress_type=ZIP_DEFLATED, compresslevel=9)

            for name in names:
                data = entries[name].read_bytes()
                if name == "start.py":
                    # Keep the expected inventory independent of the copied manifest.
                    data = data.replace(b"BUNDLE_FILES = ()", f"BUNDLE_FILES = {names!r}".encode())
                write(name, data)
                manifest.append([name, len(data), hashlib.sha256(data).hexdigest()])
            write("manifest.json", json.dumps(manifest, indent=2).encode())


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("hosted", "local", "bundle"), default="hosted")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "bundle":
            bundle(args.out or "Cost-Analyzer-Workbench.zip")
        else:
            build(args.out or "dist", args.mode)
    except (ValueError, OSError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
