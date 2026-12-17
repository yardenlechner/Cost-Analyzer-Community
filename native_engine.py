"""Native Studio operations over server-staged files in a private run directory."""

from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from zipfile import ZipFile

import cost_analyzer
import framing
import smf70
import smf_encoding
import smf_intake
from native_history import _recover
import validate_site


# Only server-created paths can become file arguments to the analyzer.
FILE_KEYS = frozenset("""
    model mapping activity profiles contract_config budget cap credits
    exclude89_commands monthly_reference historical_peak_reference native_scrt_p5
    native_scrt_p5_scope no89_commands workload_job_map job_group_plan lpar_migration
    cost_coefficient_adjustment contract_product_costs cpc_peak_projections lpar_clone
    reduction_scaling_plan svc_terms svc_edit container_commands contract_period_comparison
    contract_comparison_budget monthly_wlm_contributors lpar_removal contract_product_history
    container_activity_r4ha wlm_workload_removal native_scrt_n5 native_scrt_n5_scope
    monthly_job_peak_comparison native_scrt_n7 native_scrt_n7_scope native_scrt_e5
    native_scrt_e5_scope job_stc_suites native_scrt_coverage native_scrt_coverage_scope
    recheck_scrt_evidence
""".split())
FLAGS = frozenset("""
    derive_profiles show_prices historical job_windows all_job_hours workload_rollup
    monthly_usage_efficiency tenant_report_classes contract_cpc_summary monthly_container_peaks
    contract_product_shares monthly_evidence_readiness merge_overlapping_inputs
""".split())
SWITCHES = {"proposal", "direct", "bindTrace", "validate", "full", "hash"}


def _parse(req, paths):
    if (not isinstance(req, dict) or req.keys() - SWITCHES -
            {"files", "intake", "formats", "label", "trace", "options"} or
            any(type(req[key]) is not bool for key in SWITCHES & req.keys()) or
            not isinstance(req.get("label", ""), str)):
        raise ValueError("Invalid run metadata.")
    files = req.get("files")
    if not isinstance(files, list) or len(files) != len(paths):
        raise ValueError("Invalid file list.")
    inputs, controls = [], {}
    for item, path in zip(files, paths):
        if not isinstance(item, dict) or item.keys() - {"key", "size", "name"}:
            raise ValueError("Invalid file metadata.")
        key = item.get("key")
        if key == "smf":
            inputs.append(path)
        elif isinstance(key, str) and key in FILE_KEYS and key not in controls:
            controls[key] = path
        else:
            raise ValueError("Unknown or duplicate parameter file.")
    if not inputs:
        raise ValueError("Choose at least one capture.")
    options = req.get("options", {})
    if not isinstance(options, dict):
        raise ValueError("Invalid report options.")
    for key, value in options.items():
        if key == "job_hours":
            if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
                raise ValueError("Expected a list of job hours.")
        elif key == "additional_job_shifts":
            if (not isinstance(value, list) or not 1 <= len(value) <= 23
                    or any(type(hour) is not int or hour == 0 for hour in value)
                    or len(set(value)) != len(value)):
                raise ValueError("Expected 1 to 23 distinct nonzero whole-hour shifts.")
        elif key not in FLAGS or type(value) is not bool:
            raise ValueError("Unknown or invalid report option.")
    return inputs, controls, options


def _hash(path):
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _trace(inputs, mapping, query):
    """Mirror the browser trace, verifying all ordered RDWs before releasing rows."""
    required = {"hour", "cpc", "lpar", "logical_rdw_sha256"}
    if (not isinstance(query, dict) or query.keys() - required - {"step", "mean", "map_sha256"}
            or not all(isinstance(query.get(k), str) for k in required)
            or type(query.get("mean")) not in (str, float, int)
            or type(query.get("step")) is not int or not 1 <= query["step"] <= 60
            or 60 % query["step"]):
        raise ValueError("Invalid trace query.")
    identity = None
    if mapping or query.get("map_sha256"):
        data = mapping.read_bytes() if mapping else None
        if data is None or sha256(data).hexdigest() != query.get("map_sha256"):
            raise ValueError("The SID map no longer matches this report.")
        identity = smf70.read_mapping_bytes(data)
    start = datetime.fromisoformat(query["hour"])
    if start.tzinfo or start.minute or start.second or start.microsecond:
        raise ValueError("Expected a site-local hour.")
    stop = start + timedelta(hours=1)
    step = query["step"]
    digest = sha256()
    rows, slots = [], {}
    for i, path in enumerate(inputs):
        offset = 0
        with smf70.open_capture(path) as stream:
            for record in smf70.iter_records(stream):
                digest.update(record)
                pos = offset
                offset += len(record)
                if record[5] != 70:
                    continue
                s = smf70.parse_record(record, identity)
                if (not s or (s.cpc.strip(), s.lpar.strip()) != (query["cpc"], query["lpar"])
                        or not start <= s.start < stop):
                    continue
                if len(rows) >= 4096:
                    raise ValueError("More than 4,096 source records for this hour. No partial result shown.")
                duration = s.duration.total_seconds()
                if s.start.minute % step or s.start.second or not smf70.matches_nominal_seconds(duration, step * 60):
                    raise ValueError("Measurement outside the report grid.")
                duplicate = s.start in slots
                value = (s.r4ha, duration)
                if duplicate and slots[s.start] != value:
                    raise ValueError("Conflicting records for the same start.")
                slots[s.start] = value
                rows.append([i, pos, s.sid, s.start.isoformat(), duration, s.r4ha, duplicate])
    if digest.hexdigest() != query["logical_rdw_sha256"]:
        raise ValueError("Source records no longer match this report.")
    if len(slots) != 60 // step:
        raise ValueError("Missing measurements for this hour.")
    mean = Decimal(sum(value for value, _ in slots.values())) / len(slots)
    if mean != Decimal(str(query["mean"])):
        raise ValueError("Mean does not match this report.")
    return dict(rows=rows, starts=len(slots), mean=str(mean))


def run(metadata, paths, workdir):
    """Return JSON fields and an optional archive path owned by the caller."""
    inputs, controls, options = _parse(metadata, paths)
    intake = metadata.get("intake", {})
    if not isinstance(intake, dict) or intake.keys() - {"framing", "encoding"}:
        raise ValueError("Invalid intake settings.")
    with smf_encoding.use(intake.get("encoding")):
        return _run(metadata, paths, workdir, inputs, controls, options, intake)


def character_table():
    """Share this context's single-byte decoder with browser workers."""
    chars = []
    for byte in range(256):
        try:
            chars.append(smf_encoding.decode(bytes([byte])))
        except UnicodeDecodeError:
            chars.append(None)
    return chars


def _normalize(metadata, paths, workdir, inputs, intake):
    """Apply the History reader before handing any records to a consumer."""
    verified = _recover(metadata, paths, inputs, intake, workdir)
    original = not verified
    expanded = total = 0
    proposal = metadata.get("proposal")
    targets = []
    for index, path in enumerate(inputs):
        dest = workdir / f"capture-{0 if proposal else index}.rdw"
        stats = {}
        with dest.open("ab" if proposal else "xb") as stream:
            for record in smf_intake.stream(path, framing=intake["framing"], stats=stats,
                                            expanded_before=expanded):
                total += len(record)
                if proposal and total > 128 * 1024**2:
                    raise ValueError("Model proposals require at most 128 MiB of normalized records. "
                                     "Use History or provide a site model.")
                stream.write(record)
        original &= stats["compression"] == "none" and stats["format"] == "RDW"
        expanded += stats["expanded"]
        targets.append(dest)
    return targets, original


def _run(metadata, paths, workdir, inputs, controls, options, intake):
    modes = [metadata.get("proposal"), metadata.get("hash"), metadata.get("validate"), "trace" in metadata]
    if sum(map(bool, modes)) > 1 or (any(modes) and options):
        raise ValueError("Conflicting operations.")
    if metadata.get("hash"):
        if controls:
            raise ValueError("Expected only files to hash.")
        return {"digests": [_hash(p) for p in inputs]}, None
    if metadata.get("proposal") and ("framing" not in intake or controls):
        raise ValueError("Invalid proposal request.")
    if "framing" in intake:
        inputs, original = _normalize(metadata, paths, workdir, inputs, intake)
        if metadata.get("proposal"):
            # Send the exact Python translation table to the isolated proposal worker.
            return {"characters": character_table()}, inputs[0]
        metadata = dict(metadata, formats=["rdw"] * len(inputs), direct=False,
                        bindTrace=original and metadata.get("bindTrace"))
    if metadata.get("validate"):
        if controls.keys() - {"model", "mapping", "activity", "monthly_reference"}:
            raise ValueError("Invalid validation parameters.")
        report = validate_site.validate(inputs, full=metadata.get("full", True), **controls)
        return dict(report=report, sanitized=validate_site.sanitized(report)), None

    formats = metadata.get("formats")
    if (not isinstance(formats, list) or len(formats) != len(inputs)
            or any(fmt not in ("rdw", "bdw", "sdw") for fmt in formats)):
        raise ValueError("Expected one framing per capture.")
    if "trace" in metadata:
        if controls.keys() - {"mapping"} or set(formats) != {"rdw"}:
            raise ValueError("Trace requires the original RDW inputs.")
        return _trace(inputs, controls.get("mapping"), metadata["trace"]), None

    model = controls.pop("model", None)
    if model is None:
        raise ValueError("Choose a JSON site model.")
    kwargs = {**controls, **options}
    if metadata.get("direct"):
        if len(set(formats)) != 1:
            raise ValueError("Direct reading requires one explicit framing.")
        kwargs["input_format"] = formats[0]
    else:
        for i, fmt in enumerate(formats):
            if fmt != "rdw":
                dest = workdir / f"normalized-{i}.rdw"
                framing.normalize(inputs[i], dest, blocked=(fmt == "bdw"))
                inputs[i] = dest
    archive = workdir / "report.zip"
    counts = cost_analyzer.build(inputs, archive, model, label=metadata.get("label"), **kwargs)
    with ZipFile(archive) as z:
        pages = {name: z.read(name).decode("utf-8") for name in z.namelist() if name.endswith(".html")}
        result = dict(counts=dict(counts), pages=pages)
        if metadata.get("bindTrace"):
            digests = json.loads(z.read("input-digests.json"))
            result["trace"] = dict(step=json.loads(model.read_bytes())["interval_minutes"],
                                   logical_rdw_sha256=digests["logical_rdw_sha256"],
                                   map_sha256=digests.get("map_sha256"))
    if "scrt_evidence_recheck" in counts:
        scope = json.loads(controls["recheck_scrt_evidence"].read_bytes())["scope"]
        result.update(modeledHours=scope["modeled_hours"], missingCpcHours=scope["h6_missing_cpc_hours"])
    return result, archive
