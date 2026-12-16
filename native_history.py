"""Authenticated Studio history. Only the explicit import endpoint appends site data."""
from datetime import datetime, timezone
from hashlib import sha256
from heapq import nsmallest
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import threading
from time import monotonic, sleep
from uuid import uuid4

import history_activity
import site_store
from smf_intake import IntakeError, restore


JOB_ID = r"[0-9a-f]{32}"
JSON = "application/json"
MAX_INVENTORY_TYPES = 512
# Windows readers can block replacement until the last open handle closes.
# Share this across History instances. Never hold it during fsync or backoff.
_metadata_lock = threading.Lock()


def _save(path, obj):
    # The store has a single writer. Readers always see the previous or next version.
    temp = path.with_suffix(".tmp")
    try:
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(obj, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        retries = 7
        for attempt in range(retries + 1):
            try:
                with _metadata_lock:
                    temp.replace(path)
                return
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == retries:
                    raise
                sleep(.01 * 2**attempt)
    finally:
        temp.unlink(missing_ok=True)


def _digest(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            digest.update(block)
    return digest.hexdigest()


def _bounded_types(rows):
    if len(rows) <= MAX_INVENTORY_TYPES:
        return rows
    return nsmallest(MAX_INVENTORY_TYPES, rows, key=lambda row: (
        row["type"] not in (30, 70, 72, 89), row["subtype"] not in (1, 2, 3, 4, 5)))


def _activity_payload(report):
    if "historyActivity" not in report:
        return {}
    # Inventory covers the whole snapshot, including records without decoded
    # activity. Keep common SMF families visible when there are many subtypes.
    inventory = report["provenance"]["unique_by_type"]
    truncated = len(inventory) > MAX_INVENTORY_TYPES
    activity = dict(report["historyActivity"], inventory=_bounded_types(inventory),
                    inventoryTruncated=truncated)
    if "stages" in activity:
        activity["stages"] = _bounded_types(activity["stages"])
        activity["stagesTruncated"] = truncated
    return dict(historyActivity=activity)


def _controls(metadata, paths, query, inspect=False):
    if metadata.keys() - {"files", "intake", "autoAnalyze"} or (query and "intake" in metadata):
        raise ValueError
    options = metadata.get("intake", {})
    if not isinstance(options, dict) or options.keys() - {"framing", "encoding"}:
        raise ValueError
    inputs, controls = [], {}
    for item, path in zip(metadata["files"], paths):
        key = item.get("key")
        if item.keys() - {"key", "size", "name"}:
            raise ValueError
        if key == "smf" and not query:
            inputs.append(path)
        elif (key in ("model", "activity", "mapping") and key not in controls
              and not (query and key == "mapping") and item["size"] <= 16 * 1024**2):
            controls[key] = path
        else:
            raise ValueError
    if inspect and controls:
        raise ValueError
    if "autoAnalyze" in metadata and (inspect or type(metadata["autoAnalyze"]) is not bool
                                      or (metadata["autoAnalyze"] and "model" in controls)):
        raise ValueError
    if query and "autoAnalyze" in metadata:
        if not metadata["autoAnalyze"] or controls:
            raise ValueError
        return inputs, controls, options
    if inspect or "intake" in metadata:
        options = {"framing": "auto", "encoding": "auto"} | options
        site_store.intake_options(**options)
    if not (inputs or query) or ("model" not in controls and (not options or "activity" in controls)):
        raise ValueError
    return inputs, controls, options


_RECOVERY_NAME = re.compile(r"([^/\\\x00]*)\.(raw|lengths|normalized\.sha256)", re.I)
_RECOVERY_HINT = ("Select exactly one matching .raw, .lengths and .normalized.sha256 "
                  "per recovery set. Use Auto framing.")


def _recover(metadata, paths, inputs, options, directory):
    """Use descriptor names only for grouping. Never open a client-supplied path."""
    groups = {}
    sidecars = set()
    for item, path in zip(metadata["files"], paths):
        if item["key"] != "smf":
            continue
        name = item.get("name", "")
        if not isinstance(name, str):
            raise ValueError
        if name.lower().endswith((".lengths", ".normalized.sha256")):
            sidecars.add(path)
        match = _RECOVERY_NAME.fullmatch(name)
        if match:
            groups.setdefault(match[1], {}).setdefault(match[2].lower(), []).append(path)
        elif path in sidecars:
            raise IntakeError(_RECOVERY_HINT)
    if not sidecars:
        return []
    if options.get("framing") != "auto":
        raise IntakeError(_RECOVERY_HINT)
    inputs[:] = [path for path in inputs if path not in sidecars]
    pairs = {}
    for stem, group in groups.items():
        if group.keys() == {"raw"}:
            continue
        if not stem or len(group) != 3 or any(len(parts) != 1 for parts in group.values()):
            raise IntakeError(_RECOVERY_HINT)
        lengths, digest = group["lengths"][0], group["normalized.sha256"][0]
        if lengths.stat().st_size > 16 * 1024**2 or digest.stat().st_size > 66:
            raise IntakeError("Recovery limits are 16 MiB for lengths and 64 hex digits for SHA-256.")
        pairs[group["raw"][0]] = lengths, digest
    # Use the same ownership markers as import scratch for interrupted uploads.
    token = uuid4().hex
    (directory / (".owner-" + token)).touch(exist_ok=False)
    scratch = directory / (".scratch-" + token)
    scratch.mkdir(mode=0o700)
    verified = []
    for index, path in enumerate(inputs):
        if path in pairs:
            lengths, digest = pairs[path]
            output = scratch / f"{index}.rdw"
            expected = digest.read_bytes().decode("ascii").removesuffix("\n").removesuffix("\r")
            restore(path, output, expected, lengths)
            inputs[index] = output
            verified.append(index)
    return verified


ENGINE_UNAVAILABLE = (
    "DuckDB is unavailable in the Python environment running Studio. "
    "Activate the project environment, run python -m pip install -r requirements.txt "
    "and python start.py --check-site, then restart Studio from that environment. "
    "Inspect files remains available.")


class History:
    def __init__(self, store=None):
        self.root = Path(store).expanduser() if store else Path.home() / ".cost-analyzer"
        self.jobs = self.root / "studio-history"
        self.busy = threading.Lock()
        self.upload = self.jobs / ".upload"

    def _cleanup(self):
        # Only remove scratch paired with a Studio ownership marker. Never scan
        # the store root for temporary directories belonging to other tools.
        if self.upload.is_symlink():
            raise OSError
        if self.upload.exists():
            for part in self.upload.iterdir():
                if re.fullmatch(r"upload-[0-9]+\.bin", part.name):
                    part.unlink()
            for marker in self.upload.glob(".owner-*"):
                token = marker.name.removeprefix(".owner-")
                if (not re.fullmatch(JOB_ID, token) or marker.is_symlink()
                        or not marker.is_file() or marker.stat().st_size):
                    continue
                scratch = self.upload / (".scratch-" + token)
                if scratch.is_symlink() or scratch.resolve() != self.upload.resolve() / scratch.name:
                    raise OSError
                if scratch.exists():
                    shutil.rmtree(scratch)
                marker.unlink()
            self.upload.rmdir()

    def _claim(self):
        """Hold the file open through staging, import, query and cleanup, even across tabs."""
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.jobs.mkdir(mode=0o700, exist_ok=True)
        if self.jobs.is_symlink():
            raise OSError
        lock = (self.jobs / ".lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            return None
        try:
            # A running entry with no lock owner can only be from a stopped process.
            self._cleanup()
            for job in self._list():
                if job["status"] == "running":
                    job.update(status="failed", phase="Interrupted",
                               error="Studio stopped. Query saved data or retry the same inputs.")
                    _save(self.jobs / (job["id"] + ".json"), job)
        except Exception:
            lock.close()
            raise
        return lock

    def _read(self, identifier):
        path = self.jobs / (identifier + ".json")
        if not path.is_file() or path.is_symlink():
            return None
        try:
            with _metadata_lock:
                data = path.read_text(encoding="utf-8")
            job = json.loads(data)
            if (isinstance(job, dict) and job.get("id") == identifier
                    and isinstance(job.get("created"), str)
                    and job.get("status") in ("running", "complete", "failed")):
                return job
        except (ValueError, RecursionError):
            pass
        return dict(id=identifier, created="", status="failed", phase="Unavailable",
                    error="Unreadable history entry.", imported=False,
                    files=0, bytes=0, totalBytes=0, records=0, duplicates=0)

    def _list(self):
        jobs = (self._read(p.stem) for p in self.jobs.glob("*.json")
                if re.fullmatch(JOB_ID, p.stem))
        return sorted(filter(None, jobs), key=lambda job: job["created"], reverse=True)

    def get(self, handler):
        route = handler.route()
        match = re.fullmatch(r"/api/history/(" + JOB_ID + r")(/capacity)?", route)
        try:
            if route == "/api/history/preflight":
                try:
                    site_store.check_history_engine()
                except (ValueError, ImportError, OSError):
                    return handler.respond(200, json.dumps(
                        dict(ready=False, error=ENGINE_UNAVAILABLE)).encode(), JSON)
                return handler.respond(200, b'{"ready":true}', JSON)
            if self.jobs.is_symlink():
                raise OSError
            if route == "/api/history":
                jobs = self._list()
                if self.upload.exists() or any(job["status"] == "running" for job in jobs):
                    lock = self._claim()
                    if lock:
                        lock.close()
                        jobs = self._list()
                return handler.respond(200, json.dumps(dict(jobs=jobs)).encode(), JSON)
            if match:
                job = self._read(match[1])
                if job and job["status"] == "running":
                    lock = self._claim()
                    if lock:
                        lock.close()
                        job = self._read(match[1])
                if job and not match[2]:
                    return handler.respond(200, json.dumps(job).encode(), JSON)
                if job and job["status"] == "complete":
                    activity_only = job.get("activityOnly")
                    digest = job.get("activitySha256" if activity_only else "sha256")
                    if not digest:
                        return handler.respond(404, b"History entry has no report.")
                    path = self.jobs / (match[1] + (".activity.json" if activity_only else ".capacity.json"))
                    if path.is_symlink() or not path.is_file() or _digest(path) != digest:
                        return handler.respond(409, b"Saved report is missing or damaged. Query again.")
                    return handler.respond(200, path, JSON)
            return handler.respond(404, b"History entry not found.")
        except OSError:
            return handler.respond(500, b"Cannot read Studio history. Check store permissions.")

    def post(self, handler, length, stage):
        if not self.busy.acquire(blocking=False):
            return handler.respond(409, b"Another history operation is running. Try again shortly.")
        lock = None
        handed_off = False
        try:
            if handler.route() == "/api/history/inspect":
                # Preview needs neither a writable store nor a history entry.
                with TemporaryDirectory(prefix="studio-inspect-") as directory:
                    metadata, paths = stage(handler.rfile, length, Path(directory))
                    inputs, _, options = _controls(metadata, paths, False, inspect=True)
                    verified = _recover(metadata, paths, inputs, options, Path(directory))
                    preview = site_store.inspect_inputs(inputs, **options)
                    for index in verified:
                        preview["files"][index]["restored"] = True
                return handler.respond(200, json.dumps(preview).encode(), JSON)
            # Direct clients can skip GET preflight. Refuse before staging any bytes.
            try:
                site_store.check_history_engine()
            except (ValueError, ImportError, OSError):
                return handler.respond(503, ENGINE_UNAVAILABLE.encode())
            lock = self._claim()
            if lock is None:
                return handler.respond(409, b"Another history operation is running. Try again shortly.")
            self.upload.mkdir(mode=0o700)
            metadata, paths = stage(handler.rfile, length, self.upload)
            inputs, controls, options = _controls(metadata, paths, handler.route().endswith("/query"))
            verified = _recover(metadata, paths, inputs, options, self.upload)
            job = dict(id=uuid4().hex, created=datetime.now(timezone.utc).isoformat(),
                       status="running", phase="Importing" if inputs else "Querying",
                       files=len(inputs), bytes=0, totalBytes=sum(p.stat().st_size for p in inputs),
                       records=0, duplicates=0, error="", imported=False)
            if verified:
                job["restored"] = len(verified)
            if options:
                job["intake"] = site_store.intake_options(**options)
            if metadata.get("autoAnalyze"):
                job["autoAnalyze"] = True
            _save(self.jobs / (job["id"] + ".json"), job)
            worker = threading.Thread(target=self._run, args=(job.copy(), inputs, controls, options, lock),
                                      daemon=False)
            worker.start()
            handed_off = True  # Worker now owns both locks and staged files.
            return handler.respond(202, json.dumps(job).encode(), JSON)
        except IntakeError as exc:
            error = 422, str(exc).encode("utf-8", "replace")
        except (ValueError, RecursionError):
            error = 400, b"Invalid history request. Check upload, model and control files."
        except OSError:
            error = 500, b"Check the history directory and available storage."
        finally:
            if not handed_off:
                try:
                    if lock:
                        with lock:
                            self._cleanup()
                finally:
                    self.busy.release()
        return handler.respond(*error)

    def _run(self, job, inputs, controls, options, lock):
        try:
            self._process(job, inputs, controls, options, lock)
        finally:
            self.busy.release()

    def _process(self, job, inputs, controls, options, lock):
        path = self.jobs / (job["id"] + ".json")
        offset = records = last = 0

        # Keep per-upload evidence even on a replay, whose original source
        # metadata may describe a different transport. Publish only on commit.
        inspected = []
        budget = 1024

        def on_input(stats):
            nonlocal budget
            budget -= sum(len(member["types"]) for member in stats["members"])
            if budget >= 0:
                inspected.append(stats)

        def progress(event):
            nonlocal offset, records, last
            job.update(bytes=offset + event["bytes"], records=records + event["records"])
            if event["stage"] in ("duplicate", "staged"):
                offset, records = job["bytes"], job["records"]
                job["duplicates"] += int(event["stage"] == "duplicate")
            if monotonic() - last >= 0.25:
                _save(path, job)
                last = monotonic()

        with lock:
            try:
                # Register before creation so recovery can also finish a partial cleanup.
                scratch = self.upload / (".scratch-" + job["id"])
                (self.upload / (".owner-" + job["id"])).touch(exist_ok=False)
                scratch.mkdir(mode=0o700)
                if inputs:
                    inventory = site_store.ingest(self.root, inputs, mapping=controls.pop("mapping", None),
                                                  progress=progress, scratch=scratch, on_input=on_input, **options)
                    if options:
                        job.update(inputs=inspected, inputsTruncated=budget < 0)
                    stages = inventory.get("stages", [])
                    job.update(stages=_bounded_types(stages), stagesTruncated=len(stages) > MAX_INVENTORY_TYPES)
                    job["imported"] = True
                    job["excludedSplits"] = inventory["counts"].get("incomplete_split_records", 0)
                    if "model" not in controls and not job.get("autoAnalyze"):
                        job.update(status="complete", phase="Imported")
                        return
                    job.update(phase="Querying")
                    _save(path, job)
                if job.get("autoAnalyze"):
                    report = site_store.query_auto(self.root, scratch=scratch, summarize=history_activity.build)
                    if report is None:
                        job.update(status="complete", phase="Imported")
                        return
                else:
                    report = site_store.query(self.root, scratch=scratch, summarize=history_activity.build,
                                              **controls)
                job["excludedSplits"] = report["provenance"]["counts"].get("incomplete_split_records", 0)
                payload = _activity_payload(report)
                if payload:
                    job["activityCounts"] = payload["historyActivity"]["counts"]
                if "capacity" not in report:
                    activity = self.jobs / (job["id"] + ".activity.json")
                    _save(activity, payload)
                    job.update(status="complete", phase="Imported" if inputs else "Complete",
                               activityOnly=True, activitySha256=_digest(activity))
                    return
                job["basis"] = report["capacity"].get("basis", "")
                job["partialCoverage"] = any(
                    row["observed"] < row["expected"] for month in report["monthly"]
                    for row in month["rows"] if row["product"] is None)
                job.update(phase="Saving")
                _save(path, job)
                capacity = self.jobs / (job["id"] + ".capacity.json")
                _save(capacity, dict(report["capacity"], monthly=report["monthly"], **payload))
                job.update(status="complete", phase="Complete", sha256=_digest(capacity))
            except Exception as exc:
                if job["imported"] and job.get("autoAnalyze"):
                    message = "Records saved. Automatic analysis failed. Check coverage and try a site model."
                elif job["imported"]:
                    message = "Import committed. Check model and activity, then query saved data again."
                elif isinstance(exc, IntakeError):
                    message = str(exc)
                elif options:
                    message = "Import failed. Check supported records, encoding, SID map, DuckDB and store space."
                elif inputs:
                    message = "Import failed. Check unblocked RDWs, SID map, DuckDB and store space."
                else:
                    message = "Query failed. Check saved data, model, activity and DuckDB."
                if isinstance(exc, ValueError) and str(exc).startswith("store mapping or decoder changed"):
                    message = "Use the original SID map, encoding and decoder version or choose a separate store."
                elif isinstance(exc, ValueError) and str(exc).startswith("install duckdb"):
                    message = "Install DuckDB to use Studio history."
                job.update(status="failed", phase="Failed", error=message)
            finally:
                try:
                    self._cleanup()
                except OSError:
                    job.update(status="failed", phase="Failed", error="Could not remove temporary uploads.")
                _save(path, job)
