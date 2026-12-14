"""Generate and measure a synthetic SMF month through the normal local Workbench CLI."""
import argparse
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
from stat import S_ISREG
import struct
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT))

import make_demo as rmf
from examples.make_evidence import record as registration

START = datetime(2025, 1, 1)
CPC, PRODUCT = "BENCH", "BENCH REGISTERED"


def expected(condition, description):
    if not condition:
        raise ValueError(f"synthetic oracle mismatch: {description}")


def make_inputs(directory, hours, writer_count, step, include_89):
    systems = [(CPC, 1, f"X{i:03d}", f"LP{i:02d}", i, ()) for i in range(1, writer_count + 1)]
    duration = timedelta(minutes=step)
    original_systems, original_duration = rmf.SYSTEMS, rmf.QUARTER_HOUR
    try:
        rmf.SYSTEMS, rmf.QUARTER_HOUR = systems, duration
        templates = [bytearray(rmf.rdw_record(system, START, 0)) for system in systems]
    finally:
        rmf.SYSTEMS, rmf.QUARTER_HOUR = original_systems, original_duration
    product = rmf.HEADER_LENGTH
    for template, (_, _, sid, _, _, _) in zip(templates, systems):
        template[product+18:product+22] = rmf.packed(f"{step:02d}00000")
        struct.pack_into(">I", template, product+24, step * 60)
        struct.pack_into(">q", template, product+60, 2 * 3600 * 1_000_000 * 4096)
        template[product+88:product+96] = rmf.ebcdic("PLEX", 8)
        template[product+96:product+104] = rmf.ebcdic(sid + "SYS", 8)
    slots_per_hour = 60 // step
    registration_size = hours * writer_count * 264 if include_89 else 0
    raw_size = hours * slots_per_hour * sum(map(len, templates)) + registration_size
    # Leave space for the normal CLI's decoded CSVs and its output archive.
    estimated_required = raw_size + hours * writer_count * (slots_per_hour * 80 + 600) + (32 << 20)
    free = shutil.disk_usage(directory).free
    if estimated_required > free:
        raise ValueError(f"scratch has {free:,} bytes free. This run may need {estimated_required:,} bytes")
    model = directory / "model.json"
    settings = dict(start=START.isoformat(), end=(START + timedelta(hours=hours)).isoformat(),
                    interval_minutes=step, cpcs={CPC: [system[3] for system in systems]})
    if include_89:
        settings.update(registration_extract_complete=True,
                        registration_systems=[dict(cpc=CPC, lpar=system[3], sid=system[2], system=system[2]+"SYS")
                                              for system in systems],
                        products={PRODUCT: {"activity":{"type":"registration89", "owner":"DEMO",
                                                          "product_ids":["DM000001"]}}})
    model.write_text(json.dumps(settings), encoding="utf-8")
    mapping = directory / "sid.csv"
    mapping.write_text("sid,cpc,lpar\n" + "".join(f"{sid},{CPC},{lpar}\n" for _, _, sid, lpar, _, _ in systems), encoding="utf-8")
    capture = directory / "capture.rdw"
    with capture.open("wb") as stream:
        for h in range(hours):
            hour = START + timedelta(hours=h)
            for slot in range(slots_per_hour):
                instant = hour + duration * slot
                end = instant + duration
                end_stamp = struct.pack(">I", (3600 * end.hour + 60 * end.minute) * 100) + rmf.smf_date(end)
                begin_stamp = rmf.packed("0" + instant.strftime("%H%M%S")) + rmf.smf_date(instant)
                for i, data in enumerate(templates, 1):
                    data[6:14] = end_stamp
                    data[product+10:product+18] = begin_stamp
                    struct.pack_into(">I", data, product+rmf.PRODUCT_LENGTH+36, h+i)
                    stream.write(data)
            if include_89:
                for i, system in enumerate(systems, 1):
                    stream.write(registration(system[2], hour, int(i % 2 == h % 2)))
    return capture, model, mapping, settings["cpcs"][CPC]


def disk_bytes(directory):
    """Allocated file blocks, including currently open Workbench scratch files."""
    result = 0
    for path in directory.rglob("*"):
        try:
            status = path.stat()
        except FileNotFoundError:
            continue  # The child can remove intermediate files while we sample.
        if S_ISREG(status.st_mode):
            result += status.st_blocks * 512
    return result


def run_cli(engine, directory, inputs, *, input_format="rdw"):
    directory.mkdir()
    scratch = directory / "tmp"
    scratch.mkdir()
    output = directory / "report.zip"
    capture, model, mapping = inputs
    command = [sys.executable, "-B", str(engine / "cost_analyzer.py"), str(capture), "--model", str(model),
               "--map", str(mapping), "--out", str(output)]
    command.extend(["--input-format", input_format])
    peak = 0
    started = time.monotonic()
    log_path = directory / "cli.log"
    with log_path.open("wb") as log, subprocess.Popen(command, cwd=engine, stdout=log, stderr=subprocess.STDOUT,
                                                      env={**os.environ, "TMPDIR": str(scratch)}) as child:
        try:
            while True:
                peak = max(peak, disk_bytes(directory))
                done, status, usage = os.wait4(child.pid, os.WNOHANG)
                if done:
                    break
                time.sleep(0.05)
        except BaseException:
            child.terminate()
            raise
        child.returncode = os.waitstatus_to_exitcode(status)
        if child.returncode:
            raise ValueError(f"{engine} failed: {log_path.read_text(encoding='utf-8', errors='replace').strip()}")
    peak = max(peak, disk_bytes(directory))
    scale = 1 if sys.platform == "darwin" else 1024
    return output, dict(engine=str(engine), seconds=round(time.monotonic()-started, 3),
                        peak_rss_bytes=usage.ru_maxrss * scale,
                        sampled_cli_scratch_peak_bytes=peak,
                        archive_bytes=output.stat().st_size)


def archive_digests(archive):
    members = {}
    for name in sorted(archive.namelist()):
        digest = hashlib.sha256()
        with archive.open(name) as member:
            for chunk in iter(lambda: member.read(1 << 20), b""):
                digest.update(chunk)
        members[name] = digest.hexdigest()
    return members


def verify(output, lpars, hours, step, include_89):
    with ZipFile(output) as report:
        capacity = json.loads(report.read("capacity.json"))
        counts = json.loads(report.read("counts.json"))
        hourly = json.loads(report.read("hourly-msu.json"))
        expected(len(capacity["hours"]) == hours and not capacity["missing"] and not capacity["duplicates"],
                 "complete chronological capacity")
        expected(counts["intervals"] == hours * (60 // step) * len(lpars), "70-1 count")
        if include_89:
            expected(counts["registrations"] == hours * len(lpars), "89-1 count")
        product = []
        for h, row in enumerate(capacity["hours"]):
            hour = (START + timedelta(hours=h)).isoformat()
            expected(row["hour"] == hour and row["complete"], f"capacity hour {hour}")
            for i, lpar in enumerate(lpars, 1):
                expected(Decimal(row["lpar_means"][lpar]) == h+i, f"{lpar} raw LAC at {hour}")
            if include_89:
                active = sorted(lpar for i, lpar in enumerate(lpars, 1) if i % 2 == h % 2)
                value = sum(h+i for i in range(1, len(lpars)+1) if i % 2 == h % 2)
                expected(row["active_product_lpars"][PRODUCT] == active and Decimal(row["product_means"][PRODUCT]) == value,
                         f"89-1 product membership and value at {hour}")
                product.append(value)
        expected([series["lpar"] for series in hourly["series"]] == lpars, "hourly RMF roster")
        for i, series in enumerate(hourly["series"], 1):
            expected(len(series["hours"]) == hours, f"hourly RMF count for {series['lpar']}")
            for h, row in enumerate(series["hours"]):
                utc = (START + timedelta(hours=h-2)).isoformat() + "+00:00"
                expected(row["hour_utc"] == utc and Decimal(row["raw_mean_lac_msu_per_hour"]) == h+i,
                         f"RMF writer clock and LAC for {series['lpar']} at {utc}")
        candidates = {None: [len(lpars)*h + sum(range(1,len(lpars)+1)) for h in range(hours)]}
        if include_89:
            candidates[PRODUCT] = product
        peaks = {}
        for row in capacity["peaks"]:
            label = row["product"]
            values = candidates[label]
            levels = sorted(set(values), reverse=True)
            expected(row["coverage_complete"], f"complete selected candidates for {label or CPC}")
            for level, measure, times in ((0,"peak_msu","hours"),(1,"second_distinct_peak_msu","second_distinct_hours")):
                value = levels[level] if level < len(levels) else None
                keys = [(START+timedelta(hours=h)).isoformat() for h, msu in enumerate(values) if msu == value]
                amount = row[measure]
                expected((Decimal(amount) if amount is not None else None) == value and row[times] == keys,
                         f"{label or CPC} {measure} and full tie set")
            peaks[label or CPC] = {"msu": row["peak_msu"], "hours": row["hours"]}
        expected(len(peaks) == len(candidates), "product/CPC result roster")
        members = archive_digests(report)
    return peaks, members


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, help="directory for temporary capture and reports")
    parser.add_argument("--save-report", type=Path, help="save the verified candidate ZIP to a new file")
    parser.add_argument("--baseline", type=Path, help="existing checkout to compare with identical inputs")
    parser.add_argument("--writers", type=int, default=34)
    parser.add_argument("--hours", type=int, default=744)
    parser.add_argument("--interval-minutes", type=int, default=5)
    parser.add_argument("--no-registrations", action="store_true", help="run only the SMF 70-1 path")
    args = parser.parse_args()
    if (not 1 <= args.hours <= 744 or not 1 <= args.writers <= 255 or args.interval_minutes < 1
            or 60 % args.interval_minutes):
        parser.error("choose 1–744 hours, 1–255 writers and an interval that divides 60")
    if not hasattr(os, "wait4"):
        parser.error("this benchmark requires Unix wait4 to measure individual CLI subprocesses")
    engines = [("candidate", PROJECT)]
    if args.baseline:
        baseline = args.baseline.resolve()
        if not (baseline/"cost_analyzer.py").is_file():
            parser.error("--baseline needs an existing Workbench checkout")
        engines.insert(0, ("baseline", baseline))
    use_89 = not args.no_registrations
    with tempfile.TemporaryDirectory(prefix="workbench-month-", dir=args.scratch) as temporary:
        directory = Path(temporary).resolve()
        capture, model, mapping, lpars = make_inputs(directory, args.hours, args.writers, args.interval_minutes, use_89)
        allocated_input_bytes = disk_bytes(directory)
        info = dict(python=platform.python_version(), platform=platform.platform(),
                    source_bytes=capture.stat().st_size, writers=args.writers, hours=args.hours,
                    type_70_records=args.hours * (60 // args.interval_minutes) * args.writers,
                    type_89_records=args.hours * args.writers if use_89 else 0)
        print(json.dumps(info, ensure_ascii=True), flush=True)
        original = None
        for role, engine in engines:
            output, metrics = run_cli(engine, directory / role, (capture, model, mapping))
            peaks, members = verify(output, lpars, args.hours, args.interval_minutes, use_89)
            if original is not None:
                expected(members == original, "all archive member contents equal to baseline")
            if role == "candidate" and args.save_report:
                with output.open("rb") as source, args.save_report.open("xb") as target:
                    shutil.copyfileobj(source, target)
            original = members
            metrics.update(role=role, peaks=peaks, archive_members=len(members),
                           sampled_input_plus_cli_bytes=allocated_input_bytes + metrics["sampled_cli_scratch_peak_bytes"])
            print(json.dumps(metrics, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"error: {exc}")
