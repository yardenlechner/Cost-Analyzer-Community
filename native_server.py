"""Authenticated loopback bridge between Studio and the CPython engine."""
import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from native_history import History
from webapp import serve

MAX_BODY = 8 * 1024**3
MAX_HISTORY_BODY = 64 * 1024**3
MAX_METADATA = 16 * 1024**2
MAX_FILES = 4096
BINARY = "application/octet-stream"


def read_exact(source, count):
    chunk = source.read(count)
    if len(chunk) != count:
        raise ValueError("Incomplete upload.")
    return chunk


def stage(source, length, directory):
    """Read a uint32 big-endian JSON length, UTF-8 descriptor and ordered file bytes."""
    size = int.from_bytes(read_exact(source, 4), "big")
    if not 0 < size <= min(MAX_METADATA, length - 4):
        raise ValueError("Invalid metadata length.")
    request = json.loads(read_exact(source, size).decode("utf-8"))
    files = request.get("files") if isinstance(request, dict) else None
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise ValueError("Invalid file list.")
    sizes = [item.get("size") if isinstance(item, dict) else None for item in files]
    if any(type(n) is not int or n < 0 for n in sizes) or sum(sizes) != length - 4 - size:
        raise ValueError("Invalid file sizes.")
    paths = []
    for index, remaining in enumerate(sizes):
        path = directory / f"upload-{index}.bin"
        with path.open("xb") as target:
            while remaining:
                chunk = read_exact(source, min(remaining, 1024**2))
                target.write(chunk)
                remaining -= len(chunk)
        paths.append(path)
    return request, paths


class NativeHandler(serve.Handler):
    @staticmethod
    def login_page(message=""):
        return serve.login_page(message).replace(
            b"SMF files and analysis stay in your browser.",
            b"Selected files are processed by local Python on this computer.")

    def do_GET(self):
        if self.route() == "/api/history" or self.route().startswith("/api/history/"):
            if not self.correct_host():
                return self.respond(400, b"Use the address printed by Workbench.")
            if "Origin" in self.headers and self.headers.get_all("Origin") != [self.server.origin]:
                return self.respond(403, b"Use the Workbench address.")
            if not self.session():
                return self.respond(401, b"Sign in to use Workbench.")
            return self.server.history.get(self)
        return super().do_GET()

    do_HEAD = do_GET

    def post_same_origin(self):
        if self.route() not in ("/api/run", "/api/history", "/api/history/query", "/api/history/inspect"):
            return super().post_same_origin()
        if not self.session():
            return self.respond(401, b"Sign in to use Workbench.")
        if self.headers.get_all("Content-Type") != [BINARY]:
            return self.respond(415, b"Expected application/octet-stream.")
        lengths = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                or not lengths[0].isascii() or not lengths[0].isdigit()
                or len(lengths[0]) > 15 or int(lengths[0]) < 4):
            return self.respond(400, b"Invalid upload length.")
        length = int(lengths[0])
        if self.route() in ("/api/history", "/api/history/inspect"):
            if length > MAX_HISTORY_BODY:
                return self.respond(413, b"Upload exceeds the 64 GiB request limit.")
        elif length > MAX_BODY:
            return self.respond(413, b"Upload exceeds the 8 GiB request limit.")
        if self.route() != "/api/run":
            return self.server.history.post(self, length, stage)
        if not self.server.busy.acquire(blocking=False):
            return self.respond(409, b"Another analysis is running. Try again when it finishes.")
        try:
            with TemporaryDirectory(prefix="studio-run-") as temp:
                root = Path(temp)
                try:
                    metadata, paths = stage(self.rfile, length, root)
                except (ValueError, RecursionError):
                    return self.respond(400, b"Invalid analysis request or incomplete upload.")
                try:
                    result, archive = self.server.run(metadata, paths, root)
                except ValueError as error:
                    return self.respond(422, str(error).encode("utf-8", "replace"))
                data = json.dumps(result, separators=(",", ":"), allow_nan=False).encode()
                prefix = len(data).to_bytes(4, "big") + data
                return self.respond(200, archive or b"", BINARY, prefix=prefix)
        except (ConnectionError, TimeoutError):
            return
        except Exception:
            return self.respond(500, b"Local processing failed. Check inputs and temporary disk space.")
        finally:
            self.server.busy.release()


class NativeServer(serve.Server):
    # Let active runs finish cleanup on Ctrl+C.
    daemon_threads = False

    def __init__(self, port, site, code, run, store=None):
        super().__init__(("127.0.0.1", port), site, code, None, handler=NativeHandler)
        self.history = History(store)
        self.run = run
        self.busy = threading.Lock()
