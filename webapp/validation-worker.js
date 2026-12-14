/* One isolated Python runtime per check. Only fixed, same-origin assets are fetched. */
"use strict";
async function asset(path) {
  const response = await fetch(path, {mode: "same-origin", redirect: "error"});
  if (!response.ok) throw new Error();
  return response.blob();
}

const validate = `
import sys, json
from pathlib import Path
sys.path.insert(0, '/workbench-src')
import validate_site
inputs = [Path(f'/capture-{i}.rdw') for i in range(capture_count)]
options = {key: Path('/' + key) for key in ('model', 'mapping', 'activity', 'monthly_reference')
           if Path('/' + key).exists()}
report = validate_site.validate(inputs, full=run_full, **options)
json.dumps(dict(report=report, sanitized=validate_site.sanitized(report)), allow_nan=False)
`;

self.onmessage = async ({data: {demo, full, files, extras}}) => {
  try {
    if (demo) {
      files = await Promise.all([asset("./demo/synthetic70.rdw"), asset("./demo/evidence89.rdw")]);
      extras = {model: await asset("./demo/mvm-model.json"), mapping: await asset("./demo/synthetic70-map.csv")};
    }
    const indexURL = new URL("./runtime-assets/", self.location.href).href;
    importScripts(indexURL + "pyodide.js");
    const py = await loadPyodide({indexURL, stdout() {}, stderr() {}});
    const archive = await asset("./runtime-assets/workbench-python.zip");
    py.unpackArchive(await archive.arrayBuffer(), "zip", {extractDir: "/workbench-src"});
    const write = async (path, file) => py.FS.writeFile(path, new Uint8Array(await file.arrayBuffer()));
    for (const [i, file] of files.entries()) await write("/capture-" + i + ".rdw", file);
    for (const key of ["model", "mapping", "activity", "monthly_reference"]) {
      if (extras[key]) await write("/" + key, extras[key]);
    }
    py.globals.set("capture_count", files.length);
    py.globals.set("run_full", full);
    self.postMessage({running: true});
    self.postMessage(JSON.parse(py.runPython(validate)));
  } catch {
    // Runtime exceptions may contain private identifiers or input fragments.
    self.postMessage({error: true});
  }
};
