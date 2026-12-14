/* Hash source bytes before any framing or archive handling. */
"use strict";
self.onmessage = async ({data: files}) => {
  try {
    const indexURL = new URL("./runtime-assets/", self.location.href).href;
    importScripts(indexURL + "pyodide.js");
    const py = await loadPyodide({indexURL});
    py.runPython("import hashlib");
    const digests = [];
    for (const [index, file] of files.entries()) {
      py.runPython("digest = hashlib.sha256()");
      for (let offset = 0; offset < file.size;) {
        const end = Math.min(file.size, offset + 1024 * 1024);
        const chunk = new Uint8Array(await file.slice(offset, end).arrayBuffer());
        if (chunk.length !== end - offset) throw new Error("Incomplete read");
        py.globals.set("chunk", chunk);
        py.runPython("digest.update(chunk.to_py())");
        offset = end;
        self.postMessage({index, offset});
      }
      digests.push(py.runPython("digest.hexdigest()"));
    }
    self.postMessage({digests});
  } catch {
    self.postMessage({error: true});
  }
};
