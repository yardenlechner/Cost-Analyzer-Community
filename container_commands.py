"""Resolve BMC CONTAINER declarations without deriving activity, rates or charge."""
from collections import defaultdict
from hashlib import sha256
import json
import re

from exclude89 import _identifier
from exclude89_commands import LPAR
from mvm import csv_line
from scrt_reference import model_digest

SITE_MAP = "container_command_map"
LEGACY_MAPS = {"no89": "no89_command_map", "exclude89": "exclude89_command_map"}
DIRECTIVES = {"container", *LEGACY_MAPS}
CPC = re.compile(r"([0-9]{4})-([A-Z0-9]{5})")
FULL_CPC = re.compile(r"([0-9]{4})-([A-Z0-9]{5,})")
SOLUTION = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
FIELD = re.compile(r"([A-Z_]+)[ \t]*=[ \t]*(\([^()]*\)|[^ \t,()=]+)", re.IGNORECASE | re.ASCII)
FIELDS = {"CPC", "IMAGE_ID", "ID"}
UPDATE = re.compile(r"UPDATE[ \t]+CONTAINER(?=[ \t,]|$)", re.IGNORECASE | re.ASCII)
UPDATE_FIELDS = re.compile(r'\s*,\s*ID\s*=\s*([^\s,=()]+)\s*,\s*SET_NAME\s*=\s*"([^"\t]*)"\s*',
                           re.IGNORECASE | re.ASCII)
BASIS = ("Site-declared whole-LPAR membership for this model build only. Not observed container activity or "
         "tenant report-class attribution. No reductions, eligibility, entitlement or charge inferred.")


def line_error(number, message):
    return ValueError(f"CONTAINER commands line {number}: {message}")


def classified_lines(data):
    """Keep physical line positions while routing task directives to their parsers."""
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        prefix = data[:exc.start]
        number = len(prefix.splitlines()) + int(not prefix or prefix.endswith((b"\r", b"\n")))
        raise line_error(number, "expected UTF-8") from exc
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parts = {key: [""] * len(lines) for key in DIRECTIVES}
    current = None
    used = set()
    for pos, original in enumerate(lines):
        line = original.replace("\u00a0", " ").strip(" \t")
        if not line:
            current = None
            continue
        if not line.isascii() or not all(ch.isprintable() or ch == "\t" for ch in line):
            raise line_error(pos + 1, "only ASCII commands are supported (except NBSP spacing)")
        head = line.split(maxsplit=1)[0].lower()
        if UPDATE.match(line):
            current = "container"
        elif head in DIRECTIVES:
            current = head
            used.add(head)
        elif head == "ignore":
            raise line_error(pos + 1, "IGNORE CONTAINER directives are not supported")
        elif head == "update":
            raise line_error(pos + 1, 'expected UPDATE CONTAINER,ID=<solutionID>,SET_NAME="<solutionName>"')
        elif current not in {"container", "exclude89"}:
            raise line_error(pos + 1, "expected CONTAINER, NO89 or EXCLUDE89")
        if current == "container" and '"' in original:
            if original.count('"') % 2:
                raise line_error(pos + 1, "a quoted CONTAINER value must start and end on the same physical line")
            if any(not name.isascii() for name in original.split('"')[1::2]):
                raise line_error(pos + 1, "quoted CONTAINER values must be ASCII")
        parts[current][pos] = line
    if "container" not in used:
        raise ValueError("CONTAINER input must contain at least one CONTAINER command")
    return {key: "\n".join(parts[key]).encode("ascii") for key in sorted(used)}


def valid_names(names):
    return (all(isinstance(name, str) and name.strip() for name in names)
            and len({name.casefold() for name in names}) == len(names))


class Site:
    """Use explicit typed machine and native-image lookups, not model-name guessing."""

    def __init__(self, model, active_directives=()):
        self.roster = model.get("cpcs")
        if (not isinstance(self.roster, dict) or not self.roster or not valid_names(self.roster)
                or any(not isinstance(lpars, list) or not lpars or not valid_names(lpars)
                       for lpars in self.roster.values())):
            raise ValueError("CONTAINER model must have unambiguous modeled CPCs and LPARs")
        active = [name for key, name in LEGACY_MAPS.items() if key in active_directives]
        if SITE_MAP in model:
            self.maps = [SITE_MAP, *active]
        else:
            self.maps = [name for name in LEGACY_MAPS.values() if name in model]
        if not self.maps:
            raise ValueError(f"CONTAINER requires {SITE_MAP} or an explicit existing command site map")
        self.cpcs = {}
        self.lpars = defaultdict(dict)
        machine_by_model = {}
        native_by_model = defaultdict(dict)
        for name in self.maps:
            scope = model.get(name)
            allowed = {"cpcs", "lpars"} if name == SITE_MAP else {"cpcs", "lpars", "products"}
            if not isinstance(scope, dict) or scope.keys() - allowed:
                raise ValueError(f"{name}: invalid site map")
            cpcs, lpars = scope.get("cpcs", {}), scope.get("lpars", {})
            if not isinstance(cpcs, dict) or not isinstance(lpars, dict):
                raise ValueError(f"{name}: cpcs and lpars must be mapping objects")
            native_machines = set()
            for raw, target in cpcs.items():
                full = raw.upper()
                match = FULL_CPC.fullmatch(full) if raw.isascii() else None
                if match is None:
                    if name == SITE_MAP:
                        raise ValueError(f"{name}.cpcs: expected CPU type and at least five serial characters: {raw!r}")
                    continue  # Untyped legacy identities cannot resolve a typed CONTAINER command.
                if full in native_machines:
                    raise ValueError(f"{name}.cpcs: duplicate native CPC {full!r}")
                native_machines.add(full)
                cpc = _identifier(target, self.roster, name + ".cpcs")
                command = f"{match[1]}-{match[2][-5:]}"
                previous = self.cpcs.get(command)
                if previous is not None:
                    prior_serial, prior_cpc = previous
                    if prior_cpc != cpc or (prior_serial != full and prior_serial != command and full != command):
                        raise ValueError(f"CONTAINER typed CPC {command!r} has ambiguous or conflicting site mappings")
                    # Two explicit bindings for the same modeled CPC can corroborate its
                    # typed short spelling and one longer serial. Preserve the longer one.
                    if prior_serial != command:
                        full = prior_serial
                other = machine_by_model.get(cpc)
                if other is not None and other != command:
                    raise ValueError(f"CONTAINER multiple native CPCs map to modeled CPC {cpc!r}")
                self.cpcs[command] = full, cpc
                machine_by_model[cpc] = command
            seen_cpcs = set()
            for raw_cpc, images in lpars.items():
                cpc = _identifier(raw_cpc, self.roster, name + ".lpars")
                if not isinstance(images, dict) or cpc in seen_cpcs:
                    raise ValueError(f"{name}.lpars: expected exactly one image map for {cpc!r}")
                seen_cpcs.add(cpc)
                seen_names = set()
                for raw_image, target in images.items():
                    image = raw_image.upper()
                    if not raw_image.isascii() or LPAR.fullmatch(image) is None or image in seen_names:
                        raise ValueError(f"{name}.lpars: invalid or duplicate native image {raw_image!r}")
                    seen_names.add(image)
                    lpar = _identifier(target, self.roster[cpc], name + ".lpars")
                    direct = [value for value in self.roster[cpc] if value.casefold() == image.casefold()]
                    if direct and direct != [lpar]:
                        raise ValueError(f"{name}.lpars: native image {image!r} shadows a different model LPAR")
                    prior = self.lpars[cpc].get(image)
                    other = native_by_model[cpc].get(lpar)
                    if (prior is not None and prior != lpar) or (other is not None and other != image):
                        raise ValueError(f"CONTAINER conflicting image mappings on {cpc!r} for {image!r}/{lpar!r}")
                    self.lpars[cpc][image] = lpar
                    native_by_model[cpc][lpar] = image
        if not self.cpcs:
            raise ValueError("CONTAINER site map needs at least one type-qualified CPC serial")

    def resolve(self, native_cpc, image):
        if native_cpc not in self.cpcs:
            raise ValueError(f"no explicit mapping for native CPC {native_cpc!r}")
        full, cpc = self.cpcs[native_cpc]
        lpar = self.lpars[cpc].get(image)
        if lpar is None:
            raise ValueError(f"no explicit native IMAGE_ID mapping for {native_cpc}/{image}")
        return full, cpc, lpar


def blocks(text):
    current = []
    first, last = None, None
    kind = None
    for pos, line in enumerate(text.split("\n"), 1):
        if not line:
            if current:
                yield first, last, kind, " ".join(current)
                current = []
            continue
        head, *body = line.split(maxsplit=1)
        update = UPDATE.match(line)
        if head.upper() == "CONTAINER" or update:
            if current:
                yield first, last, kind, " ".join(current)
            kind = "update" if update else "container"
            content = line[update.end():] if update else body[0] if body else ""
            first, last, current = pos, pos, [content]
        else:
            if not current:
                raise line_error(pos, "orphan CONTAINER parameter")
            current.append(line)
            last = pos
    if current:
        yield first, last, kind, " ".join(current)


def fields(text):
    parsed = {}
    remainder = text.strip(" \t")
    while remainder:
        match = FIELD.match(remainder)
        if match is None:
            raise ValueError("expected comma-separated CPC, IMAGE_ID and ID parameters")
        name, value = match.groups()
        name = name.upper()
        if name not in FIELDS or name in parsed:
            raise ValueError(f"unknown or duplicate parameter {name}")
        parsed[name] = value
        remainder = remainder[match.end():].lstrip(" \t")
        if remainder:
            if not remainder.startswith(",") or not remainder[1:].strip(" \t"):
                raise ValueError("expected comma followed by the next CONTAINER parameter")
            remainder = remainder[1:].lstrip(" \t")
    if parsed.keys() != FIELDS:
        raise ValueError("missing required parameter " + ", ".join(sorted(FIELDS - parsed.keys())))
    return parsed


def command_audit(staged, original, model, active_directives, embedded_directives):
    site = Site(model, active_directives)
    rows, commands = [], []
    owned = {}
    updates = {}
    for first, last, kind, body in blocks(staged.decode("ascii")):
        try:
            if kind == "update":
                match = UPDATE_FIELDS.fullmatch(body)
                if match is None or SOLUTION.fullmatch(match[1]) is None:
                    raise ValueError('expected UPDATE CONTAINER,ID=<solutionID>,SET_NAME="<solutionName>"')
                solution, name = match.groups()
                if not name or name != name.strip():
                    raise ValueError("SET_NAME must be a nonempty name without leading or trailing spaces")
                if solution in updates:
                    raise ValueError(f"duplicate UPDATE CONTAINER for {solution!r} (first declared on line {updates[solution]['line']})")
                updates[solution] = dict(solution_id=solution, solution_name=name, line=first, end_line=last)
                continue
            values = fields(body)
            native_cpc, solution, images = values["CPC"].upper(), values["ID"], values["IMAGE_ID"]
            if CPC.fullmatch(native_cpc) is None:
                raise ValueError("CPC must use CPU type and last five serial characters (tttt-sssss)")
            if SOLUTION.fullmatch(solution) is None:
                raise ValueError("ID must be one opaque solution token with ASCII letters, digits or hyphens")
            names = (images[1:-1] if images.startswith("(") else images).split(",")
            names = [image.strip(" \t").upper() for image in names]
            if any(LPAR.fullmatch(image) is None for image in names):
                raise ValueError("IMAGE_ID requires one or more explicit native image names")
            members = []
            for image in names:
                mapped_serial, cpc, lpar = site.resolve(native_cpc, image)
                member = cpc, lpar
                if member in owned:
                    previous, line = owned[member]
                    label = "duplicate" if previous == solution else "conflicting"
                    raise ValueError(f"{label} CONTAINER declaration for {cpc}/{lpar} (first declared on line {line})")
                owned[member] = solution, first
                rows.append(dict(solution_id=solution, native_cpc=native_cpc, mapped_serial=mapped_serial,
                                 native_image_id=image, cpc=cpc, lpar=lpar, line=first, end_line=last))
                members.append(dict(native_image_id=image, lpar=lpar))
            commands.append(dict(solution_id=solution, native_cpc=native_cpc, mapped_serial=mapped_serial, cpc=cpc,
                                 line=first, end_line=last, members=members))
        except ValueError as exc:
            raise line_error(first, exc) from exc
    if not rows:
        raise ValueError("CONTAINER input has no declarations")
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["solution_id"]].append(dict(cpc=row["cpc"], lpar=row["lpar"]))
    for solution, update in updates.items():
        if solution not in grouped:
            raise line_error(update["line"], f"UPDATE CONTAINER ID {solution!r} has no matching whole-LPAR CONTAINER declaration")
    for row in rows:
        row["solution_name"] = updates.get(row["solution_id"], {}).get("solution_name")
    names = list(updates.values())
    canonical = canonical_commands(commands, names)
    return dict(schema="workbench-container-declarations-v1", declaration_kind="whole_lpar", basis=BASIS, observed_activity=None,
                entitlement=None, calculated_reduction=None, charge=None, source_sha256=sha256(original).hexdigest(),
                canonical_commands_sha256=sha256(canonical).hexdigest(), model_sha256=model_digest(model),
                model_scope=dict(start=model["start"], end_exclusive=model["end"]),
                site_map_sources=site.maps, embedded_directives=sorted(embedded_directives),
                commands=commands, name_updates=names, solutions=dict(grouped), rows=rows)


def canonical_commands(commands, name_updates=()):
    lines = []
    for command in commands:
        images = ",".join(member["native_image_id"] for member in command["members"])
        if len(command["members"]) > 1:
            images = f"({images})"
        lines.append(f'CONTAINER CPC={command["native_cpc"]},IMAGE_ID={images},ID={command["solution_id"]}')
    for update in name_updates:
        lines.append(f'UPDATE CONTAINER,ID={update["solution_id"]},SET_NAME="{update["solution_name"]}"')
    return ("\n".join(lines) + "\n").encode("ascii")


def audit_json(report):
    return (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


COLUMNS = ("solution_id", "native_cpc", "mapped_serial", "native_image_id", "cpc", "lpar", "line", "end_line")


def csv_bytes(report):
    return "".join([csv_line((*COLUMNS, "basis", "solution_name")), *(csv_line([row[key] for key in COLUMNS] + [report["basis"], row["solution_name"]])
                                                     for row in report["rows"])]).encode("utf-8-sig")
