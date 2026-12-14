"""Generate the self-contained SMF browser dashboard from maintained sources."""
from base64 import b64encode
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent

def build():
    source = (HERE / "index.html").read_text(encoding="utf-8")
    app = (HERE / "app.js").read_text(encoding="utf-8").replace(
        "/* FULL_APP */", (HERE / "full-app.js").read_text(encoding="utf-8")
    )
    return (source
            .replace("/* INLINE_CSS */", (HERE / "app.css").read_text(encoding="utf-8"))
            .replace("/* INLINE_ENGINE */", (HERE / "smf-engine.js").read_text(encoding="utf-8"))
            .replace("/* INLINE_APP */", app)
            .replace("/* DEMO_BINARY */", b64encode((PROJECT / "examples" / "gp-control.rdw").read_bytes()).decode("ascii")))

if __name__ == "__main__":
    (PROJECT / "SMF-Workbench.html").write_text(build(), encoding="utf-8")
    (PROJECT / "browser-workbench-worker.js").write_bytes((HERE / "browser-workbench-worker.js").read_bytes())
