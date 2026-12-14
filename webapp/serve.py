"""Launch Cost Analyzer Workbench on localhost or behind an approved HTTPS proxy."""
from argparse import ArgumentParser
from collections import deque
from http import HTTPStatus
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import secrets
import shutil
import sys
import threading
import time
import webbrowser

HERE = Path(__file__).resolve().parent
BUNDLE_FILES = ()  # Populated by build.py in the portable launcher.
COOKIE = "workbench_session"
SESSION_SECONDS = 8 * 60 * 60
MIME = {".wasm": "application/wasm", ".js": "text/javascript", ".json": "application/json",
        ".html": "text/html; charset=utf-8", ".css": "text/css", ".svg": "image/svg+xml"}
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
       "connect-src 'self'; worker-src 'self'; frame-src 'self' blob:; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")


def login_page(message=""):
    notice = f'<p class="login-error" role="alert">{message}</p>' if message else ""
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in · Cost Analyzer Workbench</title><link rel="icon" href="/mark.svg"><link rel="stylesheet" href="/app.css"></head>
<body class="login-page"><main class="login-card"><img src="/mark.svg" alt="" height="52" width="52"><p class="eyebrow">IBM Z / SMF</p>
<h1>Cost Analyzer Workbench</h1><p>Sign in with the access code shown in your Workbench terminal or provided by your administrator.</p>{notice}
<form method="post" action="/login"><label for="code">Access code</label><input id="code" name="code" required type="password" maxlength="256" autocomplete="current-password">
<button class="primary" type="submit">Sign in</button></form><p class="login-note">SMF files and analysis stay in your browser.</p></main></body></html>'''.encode()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, site, code, origin, handler=None):
        super().__init__(address, handler or Handler)
        self.site = site
        self.code_digest = hashlib.sha256(code.encode()).digest()
        self.origin = origin or f"http://127.0.0.1:{self.server_port}"
        self.public_host = urlsplit(self.origin).netloc
        self.secure = self.origin.startswith("https://")
        self.cookie_name = "__Host-" + COOKIE if self.secure else COOKIE
        self.sessions = {}
        self.bad_logins = deque()
        self.lock = threading.Lock()
        self.files = {"/" + path.relative_to(site).as_posix(): path for path in site.rglob("*") if path.is_file()}
        self.files["/"] = self.files["/index.html"]

    def sign_in(self, code):
        with self.lock:
            now = time.monotonic()
            while self.bad_logins and self.bad_logins[0] <= now - 60:
                self.bad_logins.popleft()
            if len(self.bad_logins) >= 12:
                return HTTPStatus.TOO_MANY_REQUESTS, None
            if not hmac.compare_digest(hashlib.sha256(code.encode()).digest(), self.code_digest):
                self.bad_logins.append(now)
                return HTTPStatus.UNAUTHORIZED, None
            self.sessions = {token: expires for token, expires in self.sessions.items() if expires > now}
            if len(self.sessions) >= 256:
                del self.sessions[next(iter(self.sessions))]
            token = secrets.token_urlsafe(32)
            self.sessions[token] = now + SESSION_SECONDS
            return HTTPStatus.SEE_OTHER, token


class Handler(BaseHTTPRequestHandler):
    server_version = "Workbench"
    sys_version = ""

    login_page = staticmethod(login_page)

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def log_message(self, *_args):
        # Do not log request targets, headers, access codes or form bodies.
        pass

    def respond(self, status, body=b"", kind="text/plain; charset=utf-8", *, prefix=b"", **headers):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(prefix) + (body.stat().st_size if isinstance(body, Path) else len(body))))
        for key, value in headers.items():
            self.send_header(key.replace("_", "-"), value)
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            if prefix:
                self.wfile.write(prefix)
            if isinstance(body, Path):
                with body.open("rb") as source:
                    shutil.copyfileobj(source, self.wfile)
            else:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def correct_host(self):
        return self.headers.get_all("Host") == [self.server.public_host]

    def cookie_token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        entry = cookie.get(self.server.cookie_name)
        return entry.value if entry else ""

    def session(self):
        token = self.cookie_token()
        with self.server.lock:
            return self.server.sessions.get(token, 0) > time.monotonic()

    def set_cookie(self, token, max_age):
        suffix = "; Secure" if self.server.secure else ""
        return f"{self.server.cookie_name}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}{suffix}"

    def route(self):
        return self.path.split("?", 1)[0]

    def do_GET(self):
        if not self.correct_host():
            return self.respond(HTTPStatus.BAD_REQUEST, b"Use the address printed by Workbench.")
        path = self.route()
        if path == "/login":
            if self.session():
                return self.respond(HTTPStatus.SEE_OTHER, Location="/")
            return self.respond(HTTPStatus.OK, self.login_page(), MIME[".html"])
        if path not in ("/app.css", "/mark.svg") and not self.session():
            if path in ("/", "/index.html"):
                return self.respond(HTTPStatus.SEE_OTHER, Location="/login")
            return self.respond(HTTPStatus.UNAUTHORIZED, b"Sign in to use Workbench.")
        entry = self.server.files.get(path)
        if entry is None:
            return self.respond(HTTPStatus.NOT_FOUND, b"Not found.")
        kind = MIME.get(entry.suffix, mimetypes.guess_type(entry.name)[0] or "application/octet-stream")
        return self.respond(HTTPStatus.OK, entry, kind)

    do_HEAD = do_GET

    def do_POST(self):
        if not self.correct_host() or self.headers.get_all("Origin") != [self.server.origin]:
            return self.respond(HTTPStatus.FORBIDDEN, b"Use the Workbench sign-in page at its configured address.")
        return self.post_same_origin()

    def post_same_origin(self):
        path = self.route()
        if path == "/logout":
            with self.server.lock:
                self.server.sessions.pop(self.cookie_token(), None)
            return self.respond(HTTPStatus.SEE_OTHER, Location="/login", Set_Cookie=self.set_cookie("", 0))
        if path != "/login":
            return self.respond(HTTPStatus.METHOD_NOT_ALLOWED, b"Workbench does not accept file uploads.", Allow="GET, HEAD")
        lengths = self.headers.get_all("Content-Length", [])
        if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
                or len(lengths[0]) > 4 or not 0 < int(lengths[0]) <= 1024 or self.headers.get("Transfer-Encoding")):
            return self.respond(HTTPStatus.BAD_REQUEST, b"Invalid sign-in form.")
        try:
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError
            payload = parse_qs(self.rfile.read(int(lengths[0])).decode("utf-8"), max_num_fields=1, strict_parsing=True)
            code = payload["code"][0]
            if not 0 < len(code) <= 256:
                raise ValueError
        except (ValueError, KeyError, UnicodeError, TimeoutError):
            return self.respond(HTTPStatus.BAD_REQUEST, b"Invalid sign-in form.")
        status, token = self.server.sign_in(code)
        if token is None:
            msg = "Too many failed attempts. Try again in a minute." if status == 429 else "That code did not match. Try again."
            return self.respond(status, self.login_page(msg), MIME[".html"])
        return self.respond(status, Location="/", Set_Cookie=self.set_cookie(token, SESSION_SECONDS))


def launch(args, site, code):
    with Server((args.bind, args.port), site, code, args.origin) as server:
        print(f"Cost Analyzer Workbench · {server.origin}", flush=True)
        if not args.origin:
            print(f"Access code: {code}", flush=True)
        print("Press Ctrl+C to stop.", flush=True)
        if not args.no_browser and not args.origin:
            threading.Thread(target=webbrowser.open, args=(server.origin,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def check_bundle():
    if not BUNDLE_FILES:
        sys.exit("Use --check with start.py in the extracted Workbench ZIP.")
    manifest = HERE / "manifest.json"
    try:
        if not manifest.is_file() or manifest.is_symlink():
            raise ValueError("expected a regular file")
        rows = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise ValueError("expected a list")
    except (OSError, ValueError, RecursionError) as error:
        sys.exit(f"Cannot read manifest.json ({error}). Extract a fresh ZIP.")

    errors = []
    expected = {}
    for index, row in enumerate(rows, 1):
        if (not isinstance(row, list) or len(row) != 3 or row[0] not in BUNDLE_FILES
                or row[0] in expected or type(row[1]) is not int or row[1] < 0
                or not isinstance(row[2], str) or len(row[2]) != 64
                or any(c not in "0123456789abcdef" for c in row[2])):
            errors.append(f"manifest.json entry {index} is invalid or duplicated")
            continue
        expected[row[0]] = row[1:]
    for name in BUNDLE_FILES:
        if name not in expected:
            errors.append(f"{name}: missing manifest entry")
            continue
        path = HERE / name
        try:
            if path.resolve() != path or not path.is_file():
                errors.append(f"{name}: missing or not a regular bundle file")
                continue
            size, digest = expected[name]
            if path.stat().st_size != size:
                errors.append(f"{name}: size mismatch")
                continue
            actual = hashlib.sha256()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    actual.update(chunk)
            if actual.hexdigest() != digest:
                errors.append(f"{name}: SHA-256 mismatch")
        except (OSError, RuntimeError) as error:
            errors.append(f"{name}: {error}")
    if errors:
        sys.exit("\n".join(errors + ["Bundle check failed. Extract a fresh ZIP and retry."]))
    print(f"{len(expected)} files match manifest.json by size and SHA-256. Source authenticity is unchecked.")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, help="listener port (default 8765, 0 chooses one)")
    parser.add_argument("--bind", default="127.0.0.1", help="IPv4 listener address, defaults to the local machine")
    parser.add_argument("--origin", help="public https:// hostname when serving behind a trusted reverse proxy")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser on startup")
    parser.add_argument("--check", action="store_true", help="check extracted bundle files offline and exit")
    args = parser.parse_args()
    if args.check:
        return check_bundle()
    try:
        address = ipaddress.IPv4Address(args.bind)
    except ipaddress.AddressValueError:
        parser.error("--bind must be an IPv4 address")
    if not 0 <= args.port <= 65535:
        parser.error("--port must be 0 to 65535")
    if args.origin:
        try:
            url = urlsplit(args.origin)
            valid = (url.scheme == "https" and bool(url.hostname) and not url.username and not url.password
                     and not url.path and not url.query and not url.fragment and args.origin == f"https://{url.netloc}"
                     and url.netloc == url.netloc.lower() and url.port != 443 and url.netloc.isascii()
                     and not any(char.isspace() for char in url.netloc))
        except ValueError:
            valid = False
        if not valid:
            parser.error("--origin must be an HTTPS origin such as https://workbench.company.example, with no trailing slash")
    if address != ipaddress.IPv4Address("127.0.0.1") and not args.origin:
        parser.error("non-local listeners require a configured HTTPS --origin behind a trusted reverse proxy")
    code = os.environ.get("WORKBENCH_ACCESS_CODE") if args.origin else secrets.token_urlsafe(9)
    if args.origin and (not code or not 24 <= len(code) <= 256):
        parser.error("set WORKBENCH_ACCESS_CODE to a unique random access code of 24–256 characters")
    try:
        site = HERE / "site"
        if (site / "index.html").is_file():
            launch(args, site, code)
        else:
            from build import build
            with TemporaryDirectory(prefix="cost-analyzer-") as temporary:
                site = Path(temporary)
                build(site, "local")
                launch(args, site, code)
    except (ValueError, OSError) as error:
        sys.exit(f"Unable to start Workbench: {error}")


if __name__ == "__main__":
    main()
