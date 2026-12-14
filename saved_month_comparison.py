"""Read verified catalog reports and project their saved monthly capacity evidence."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from cost_tables import check_month
from exclude89 import eligible_members, for_product
from hourly_msu import scope_native_conflict
from monthly import ranked
from usage_period import HOUR, Policy, site_hour

SUMMARY = re.compile(r'<script id="report" type="application/json">(.*?)</script>', re.DOTALL)
ATTACHMENTS = {"catalog_reduction_input": "catalog-reduction-input.json", "catalog_late_input": "catalog-late-input.json"}
COVERAGE = ("expected", "observed", "missing_capacity", "unknown_activity", "outside_model", "excluded")


def fingerprint(data):
    return sha256(json.dumps(data, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def exact_text(value):
    number = Decimal(str(value))
    if not number.is_finite() or number < 0 or abs(number.adjusted()) > 100:
        raise ValueError("invalid saved monthly MSU value")
    return format(number, "f")


def summary_payload(archive):
    raw = archive.read("summary.html").decode("utf-8")
    candidates = SUMMARY.findall(raw)
    if len(candidates) != 1:
        raise ValueError("saved archive lacks a unique monthly summary payload; rebuild it from source")
    return json.loads(candidates[0])


def verify_digests(archive, saved):
    archived = json.loads(archive.read("input-digests.json"))
    if not isinstance(archived, dict) or not isinstance(saved, dict):
        raise ValueError("invalid saved input digest metadata")
    for key, file in ATTACHMENTS.items():
        present = file in archive.namelist()
        if present != (key in saved) or (present and saved[key] != json.loads(archive.read(file))):
            raise ValueError("saved catalog attachment metadata differs from the archive")
    if archived != {key: value for key, value in saved.items() if key not in ATTACHMENTS}:
        raise ValueError("saved input digests differ from the archive")


def get_month(items, label, key):
    matches = [item for item in items if item[key] == label]
    if len(matches) > 1:
        raise ValueError("duplicate saved monthly evidence")
    return matches[0] if matches else None


def local_rosters(payload, capacity, hourly):
    from_hourly = defaultdict(set)
    for series in hourly.get("series", ()):
        if series["lpar"] in from_hourly[series["cpc"]]:
            raise ValueError("duplicate CPC/LPAR in saved hourly evidence")
        from_hourly[series["cpc"]].add(series["lpar"])
    modeled = payload.get("contributor_roster", {})
    if modeled and from_hourly and {cpc: set(members) for cpc, members in modeled.items()} != from_hourly:
        raise ValueError("saved monthly and hourly CPC/LPAR rosters differ")
    if modeled or from_hourly:
        return {cpc: sorted(lpars) for cpc, lpars in (modeled or from_hourly).items()}
    observed = defaultdict(set)
    for point in capacity["hours"]:
        observed[point["cpc"]].update(point["lpar_means"])
    for missing in capacity["missing"]:
        observed[missing["cpc"]].add(missing["lpar"])
    return {key: sorted(values) for key, values in observed.items()}


def identity(cpc, roster, month, contributors, readiness):
    source = {lpar: (machines, partitions, unnamed) for usage, alias, lpar, machines, partitions, unnamed
              in contributors.get("identities", ()) if usage == month and alias == cpc}
    if scope_native_conflict(contributors, cpc, roster, {month}) or readiness.get("identity_conflict"):
        return {"status": "conflict"}
    bindings, slots = [], []
    if source:
        for lpar in roster:
            machines, partitions, unnamed = source.get(lpar, ([], [], 1))
            if len(machines) != 1 or len(partitions) != 1 or unnamed:
                return {"status": "unverified"}
            native_machine, number, native_name = partitions[0]
            if not native_machine or native_machine != machines[0] or not native_name or type(number) is not int:
                return {"status": "unverified"}
            bindings.append((lpar, native_machine, native_name))
            slots.append((lpar, number))
    else:
        entries = {entry["lpar"]: entry for entry in readiness.get("lpars", ())}
        for lpar in roster:
            item = entries.get(lpar, {})
            writers = {(writer["machine"], writer["lpar"]) for writer in item.get("physical_writers", ())}
            if len(writers) != 1 or item.get("unverified_native_records") != 0:
                return {"status": "unverified"}
            machine, name = next(iter(writers))
            if not machine or not name:
                return {"status": "unverified"}
            partitions = {(entry["machine"], entry["lpar"], entry["number"])
                          for entry in item.get("physical_partitions", ())}
            if not partitions:
                return {"status": "slot_unverified"}
            if len(partitions) != 1:
                return {"status": "conflict"}
            partition_machine, partition_name, number = next(iter(partitions))
            if (partition_machine, partition_name) != (machine, name) or type(number) is not int:
                return {"status": "conflict"}
            bindings.append((lpar, machine, name))
            slots.append((lpar, number))
    if not bindings:
        return {"status": "unverified"}
    if (len({row[1] for row in bindings}) != 1 or len({row[2] for row in bindings}) != len(roster)
            or len({number for _, number in slots}) != len(roster)):
        return {"status": "conflict"}
    return {"status": "corroborated", "binding": fingerprint(bindings), "slots": fingerprint(slots)}


def utc_offset_label(offset):
    # Format using the standard library's offset seconds and optional fractional part.
    return "UTC" + datetime(2000, 1, 1, tzinfo=timezone(offset)).isoformat()[19:]


def clock(cpc, roster, window, hourly, contributors, readiness):
    if readiness.get("clock_status") == "conflict" or any(
        usage == window.usage and alias == cpc and times for usage, alias, times in contributors.get("clock_conflicts", ())
    ):
        return {"status": "conflict"}
    counts = defaultdict(int)
    offsets = set()
    for series in hourly.get("series", ()):
        if series["cpc"] != cpc or series["lpar"] not in roster:
            continue
        labels = set()
        for point in series["hours"]:
            local = site_hour(point["hour_local"])
            if not window.start <= local < window.end:
                continue
            if local in labels:
                raise ValueError("duplicate saved site-local writer hour")
            labels.add(local)
            stamp = point.get("hour_utc")
            if stamp:
                value = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if value.tzinfo is None:
                    raise ValueError("saved UTC observation lacks an offset")
                offset = local - value.astimezone(timezone.utc).replace(tzinfo=None)
                if abs(offset) >= timedelta(days=1):
                    return {"status": "conflict"}
                offsets.add(offset)
                counts[series["lpar"]] += 1
    if len(offsets) > 1:
        return {"status": "conflict"}
    if not offsets or any(counts[lpar] != window.expected for lpar in roster):
        return {"status": "unverified"}
    offset = next(iter(offsets))
    return {"status": "corroborated", "offset": utc_offset_label(offset)}


def peak_contributors(point, product, members, total):
    """Project only eligible measurements for one saved first-peak occurrence."""
    if members is None:
        return None
    decision = for_product(point, product) if product is not None else None
    withheld = sorted(decision["withheld_active_lpars"]) if decision else []
    if decision:
        active = point.get("active_product_lpars", {}).get(product)
        if (set(withheld) & set(members) or not set(withheld) <= point["lpar_means"].keys()
                or active is None or sorted(active) != sorted([*members, *withheld])):
            raise ValueError("saved peak EXCLUDE89 evidence disagrees with product activity")
    values = {name: exact_text(point["lpar_means"][name]) for name in members}
    # Recurring interval means can be rounded in the archive. Never attribute a residual.
    reconciled = sum(map(Fraction, values.values())) == Fraction(total)
    return dict(values=values, withheld=withheld, reconciled=reconciled)


def summarize(row, source, roster, window, *, excluded_basis=False):
    product = row["product"]
    values, membership, excluded, missing = [], {}, 0, 0
    exclusions = []
    for point in source:
        if set(point["lpar_means"]) - set(roster) or (point["complete"] and set(point["lpar_means"]) != set(roster)):
            raise ValueError("saved capacity and CPC/LPAR roster differ")
        if not point["complete"]:
            missing += 1
        decision = for_product(point, product) if product is not None else None
        excluded += int(bool(decision and decision["status"] == "excluded"))
        if decision and decision["status"] in ("excluded", "partial"):
            exclusions.append((decision["status"], tuple(sorted(decision["withheld_active_lpars"]))))
        if not point["complete"]:
            continue
        if product is None:
            value = sum(Decimal(str(number)) for number in point["lpar_means"].values())
        else:
            value = point["product_means"].get(product)
        if value is not None:
            values.append((point["hour"], value))
            members = roster if product is None else eligible_members(point, product)
            if members is not None:
                if not set(members) <= set(roster) or len(set(members)) != len(members):
                    raise ValueError("saved product eligibility has an invalid LPAR roster")
                membership[point["hour"]] = tuple(sorted(members))
    calculated = dict(expected=window.expected, observed=len(values), missing_capacity=missing,
                      unknown_activity=(len(source) - missing - excluded - len(values) if product is not None else 0),
                      outside_model=window.expected-len(source), excluded=excluded)
    if any(v < 0 or row.get(k, 0) != v for k, v in calculated.items()):
        raise ValueError("saved monthly summary coverage differs from the capacity grid")
    expected_levels = [[exact_text(amount), hours] for amount, hours in ranked(values)]
    levels = [[exact_text(level[0]), level[1]] for level in row["levels"]]
    if expected_levels != levels:
        raise ValueError("saved monthly summary peaks differ from the capacity grid")
    first_hours = set(levels[0][1]) if levels else set()
    contributors = {point["hour"]: peak_contributors(point, product, membership.get(point["hour"]), levels[0][0])
                    for point in source if point["hour"] in first_hours}
    shapes = sorted(set(membership.values()))
    return dict(cpc=row["cpc"], product=product, coverage=calculated, levels=levels,
                contributors=contributors, partial_exclusions=len(exclusions)-excluded,
                exclusion_scope=fingerprint(sorted(set(exclusions))),
                membership_complete=len(membership) == len(values),
                roster=sorted(set().union(*map(set, shapes))) if shapes else [], cohort=fingerprint(shapes),
                peak_scopes=[fingerprint(sorted({membership[hour] for hour in times if hour in membership})) for _, times in levels],
                basis="modeled EXCLUDE89" if product is not None and excluded_basis else "ordinary raw LAC",
                version=bool(row.get("mvm_version")))


def verify_peak_writers(entries, hourly):
    """Reject contradictions between the archived capacity and hourly writer views."""
    peaks = defaultdict(list)
    for row in entries:
        for hour, endpoint in row["contributors"].items():
            if endpoint is not None:
                peaks[row["cpc"], site_hour(hour)].append((row["product"], endpoint))
    for series in hourly.get("series", ()):
        name = series["lpar"]
        for point in series["hours"]:
            for product, endpoint in peaks.get((series["cpc"], site_hour(point["hour_local"])), ()):
                value = endpoint["values"].get(name)
                raw = point.get("raw_mean_lac_msu_per_hour")
                if value is not None and raw is not None and Decimal(value) != Decimal(exact_text(raw)):
                    raise ValueError("saved peak measurement differs from hourly writer evidence")
                if product is not None and "active_products" in point and product not in point.get("unknown_products", ()):
                    active = value is not None or name in endpoint["withheld"]
                    if active != (product in point["active_products"]):
                        raise ValueError("saved peak activity differs from hourly writer evidence")


def project(archive, month, digest):
    capacity = json.loads(archive.read("capacity.json"), parse_float=Decimal)
    policy = Policy(capacity)
    window = policy.window(month)
    payload = summary_payload(archive)
    monthly = get_month(payload["monthly"], month, "usage")
    if monthly is None:
        raise ValueError("catalog usage key is absent from the saved monthly summary")
    if any(monthly[field] != value for field, value in window.metadata().items()):
        raise ValueError("catalog usage key disagrees with the saved usage policy or bounds")
    hourly = (json.loads(archive.read("hourly-msu.json")) if "hourly-msu.json" in archive.namelist() else {})
    readiness = (json.loads(archive.read("monthly-evidence-readiness.json"))
                 if "monthly-evidence-readiness.json" in archive.namelist() else {})
    if readiness and readiness.get("usage_basis") != window.basis:
        raise ValueError("saved readiness policy disagrees with the saved capacity policy")
    corroborated = get_month(readiness.get("months", ()), month, "usage_month") or {}
    readiness_cpcs = {entry["cpc"]: entry for entry in corroborated.get("cpcs", ())}
    contributors = payload.get("contributor_evidence", {})
    aliases = local_rosters(payload, capacity, hourly)
    groups = defaultdict(list)
    seen = set()
    for point in capacity["hours"]:
        if policy.key(point["hour"]) == month:
            key = point["cpc"], site_hour(point["hour"])
            if key in seen:
                raise ValueError("duplicate saved capacity hour")
            seen.add(key)
            groups[point["cpc"]].append(point)
    if not groups or set(groups) != set(aliases):
        raise ValueError("saved monthly capacity or CPC roster is absent")
    entries, scopes = [], set()
    for row in monthly["rows"]:
        cpc, product = row["cpc"], row["product"]
        if (cpc, product) in scopes or cpc not in groups:
            raise ValueError("duplicate or unknown saved monthly CPC/product scope")
        scopes.add((cpc, product))
        entries.append(summarize(row, groups[cpc], aliases[cpc], window, excluded_basis=bool(capacity.get("exclude89"))))
    if not all((cpc, None) in scopes for cpc in groups):
        raise ValueError("one or more saved CPC summary rows are absent")
    verify_peak_writers(entries, hourly)
    cpcs = {cpc: dict(roster=roster, identity=identity(cpc, roster, month, contributors, readiness_cpcs.get(cpc, {})),
                      clock=clock(cpc, roster, window, hourly, contributors, readiness_cpcs.get(cpc, {})))
            for cpc, roster in aliases.items()}
    return dict(usage=month, billing=monthly.get("billing"), digest=digest, policy=window.basis,
                period_start=window.start.isoformat(), period_end_exclusive=window.end.isoformat(),
                rows=entries, cpcs=cpcs)


def heads(db, model, requested):
    found = dict(db.execute("SELECT month,digest FROM reports WHERE model=? ORDER BY month", (model,)))
    if requested:
        if set(requested) - found.keys():
            raise ValueError("one or more requested usage months have no published catalog report")
        return {month: found[month] for month in sorted(requested)}
    return found


def read_snapshot(db, model, month, digest):
    found = db.execute("SELECT reports.digest,archives.payload,archives.inputs FROM reports LEFT JOIN archives USING(digest) "
                       "WHERE model=? AND month=?", (model, month)).fetchone()
    if not found or found[0] != digest:
        raise ValueError(f"{month}: catalog publication changed while collecting the comparison")
    _, data, inputs = found
    if not isinstance(data, bytes) or sha256(data).hexdigest() != digest:
        raise ValueError(f"{month}: archive fingerprint mismatch")
    try:
        with ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError("archive has duplicate member names")
            verify_digests(archive, json.loads(inputs))
            return project(archive, month, digest)
    except (ArithmeticError, BadZipFile, KeyError, TypeError, UnicodeError, ValueError) as exc:
        raise ValueError(f"{month}: invalid saved archive: {exc}") from exc


def write_comparison(db, model, requested, destination):
    for month in requested:
        check_month(month)
    if len(set(requested)) != len(requested):
        raise ValueError("usage months must be distinct")
    initial = heads(db, model, requested)
    if len(initial) < 2:
        raise ValueError("save at least two months under that catalog model")
    snapshots = [read_snapshot(db, model, month, digest) for month, digest in initial.items()]
    from saved_month_comparison_view import render
    with TemporaryDirectory(dir=destination.parent) as directory:
        staged = Path(directory) / "comparison.html"
        staged.write_text(render(model, snapshots), encoding="utf-8")
        staged.chmod(0o600)
        if heads(db, model, requested) != initial:
            raise ValueError("catalog publication changed while preparing the comparison; rerun it")
        os.replace(staged, destination)
    return len(snapshots)
