"""Start Cost Analyzer Studio from source with a local CPython engine."""
import argparse
import platform
import secrets
import sys
import threading
import webbrowser
from pathlib import Path
from tempfile import TemporaryDirectory


def check_duckdb(root, required=None):
    try:
        import duckdb
    except ImportError:
        if required:
            sys.exit(f"Site check requires DuckDB {required}. Install requirements.txt.")
        print("DuckDB unavailable (optional). Parquet smoke test skipped.")
        return
    if required and duckdb.__version__ != required:
        sys.exit(f"Site check requires DuckDB {required}, found {duckdb.__version__}.")
    try:
        path = str(root / "check.parquet")
        with duckdb.connect(":memory:") as connection:
            connection.sql("SELECT 42 AS sample").write_parquet(path)
            if connection.read_parquet(path).fetchall() != [(42,)]:
                raise ValueError("Unexpected Parquet contents.")
        print(f"DuckDB {duckdb.__version__} · Parquet write/read OK")
    except Exception as error:
        sys.exit(f"DuckDB Parquet smoke test failed: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--check-site", action="store_true", help="verify site dependencies and synthetic Store and Studio reports")
    checks.add_argument("--check", action="store_true", help="check dependencies without opening a listener")
    parser.add_argument("--port", type=int, default=8765, help="loopback port (0 chooses one)")
    parser.add_argument("--no-browser", action="store_true", help="print the URL without opening a browser")
    parser.add_argument("--store", type=Path, help="local Studio history directory (default ~/.cost-analyzer)")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be 0 to 65535")
    if args.check_site and (sys.version_info < (3, 11) or sys.implementation.name != "cpython"):
        sys.exit("Site check requires CPython 3.11 or later.")
    if sys.version_info < (3, 10) or sys.implementation.name != "cpython":
        sys.exit("Use CPython 3.10 or later.")
    try:
        from native_engine import run
        from native_server import NativeServer
        from webapp.build import build

        with TemporaryDirectory(prefix="studio-site-") as temp:
            root = Path(temp)
            site = root / "site"
            if args.check_site:
                import native_setup
                check_duckdb(root, native_setup.DUCKDB)
                native_setup.verify(native_setup.PROJECT)
            build(site, "native")
            print(f"CPython {platform.python_version()} · native engine and Studio assets ready")
            if args.check_site:
                native_setup.smoke_test(site, root)
                return
            if args.check:
                check_duckdb(root)
                return
            code = secrets.token_urlsafe(9)
            with NativeServer(args.port, site, code, run, args.store) as server:
                print(f"Cost Analyzer Workbench · {server.origin}")
                print(f"Access code: {code}")
                print("Press Ctrl+C to stop.", flush=True)
                if not args.no_browser:
                    threading.Thread(target=webbrowser.open, args=(server.origin,), daemon=True).start()
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
    except (OSError, ImportError, ValueError) as error:
        sys.exit(f"Could not start Studio: {error}")


if __name__ == "__main__":
    main()
