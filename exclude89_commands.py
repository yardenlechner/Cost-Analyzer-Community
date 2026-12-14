"""Import the documented BMC Model Builder EXCLUDE89 text form as model rules."""
from collections import defaultdict
from datetime import datetime
import json
import re

from exclude89 import Rules, _identifier

SERIAL = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")
PARTIAL = re.compile(r"[0-9A-F]{4}")
LPAR = re.compile(r"[A-Z0-9@$#-]+")
PRODUCT = re.compile(r"[0-9]{4}-[A-Z0-9]{3}")
HOUR = re.compile(r"([0-9]{4})/([0-9]{2})/([0-9]{2})/([0-9]{2})")
FIELD_KEY = re.compile(r"([A-Z_]+)\s*=", re.ASCII | re.IGNORECASE)
FIELD = re.compile(r"([A-Z_]+)\s*=\s*([^\s,=]+(?:\s*,\s*[^\s,=]+)*)(?=\s|$)", re.IGNORECASE | re.ASCII)
REQUIRED = {"CPC", "START", "RESUME"}
ALLOWED = REQUIRED | {"IMAGE_ID", "PRODUCT_ID", "ACTIVE"}
SITE_MAP = "exclude89_command_map"


def _table(value, key, *, optional=False, map_key=SITE_MAP):
    table = value.get(key, {}) if optional else value.get(key)
    if not isinstance(table, dict):
        raise ValueError(f"{map_key}.{key}: expected an object")
    return table


def _index(entries, pattern, choices, context):
    index = {}
    for key, value in entries.items():
        token = key.upper()
        if not key.isascii() or pattern.fullmatch(token) is None:
            raise ValueError(f"{context}: invalid identifier {key!r}")
        if token in index:
            raise ValueError(f"{context}: duplicate identifier {key!r}")
        index[token] = _identifier(value, choices, context)
    return index


class SiteMap:
    def __init__(self, model, *, map_key=SITE_MAP, product_pattern=PRODUCT, require_cpcs=True):
        scope = model.get(map_key)
        if not isinstance(scope, dict) or scope.keys() - {"cpcs", "lpars", "products"}:
            raise ValueError(f"{map_key}: expected cpcs, lpars or products mapping objects")
        self.roster = model["cpcs"]
        self.cpcs = _index(_table(scope, "cpcs", optional=not require_cpcs, map_key=map_key), SERIAL, self.roster, map_key + ".cpcs")
        if require_cpcs and not self.cpcs:
            raise ValueError(f"{map_key}.cpcs: map at least one full CPC serial")
        self.suffixes = defaultdict(list)
        for serial in self.cpcs:
            if len(serial.replace("-", "")) <= 4 or PARTIAL.fullmatch(serial[-4:]) is None:
                raise ValueError(f"{map_key}.cpcs: {serial!r} is not a full serial ending in four hex digits")
            self.suffixes[serial[-4:]].append(serial)
        if len(set(self.cpcs.values())) != len(self.cpcs):
            raise ValueError(f"{map_key}.cpcs: multiple serials map to the same model CPC")
        self.product_ids = _index(_table(scope, "products", optional=True, map_key=map_key), product_pattern,
                                  model.get("products", {}), map_key + ".products")
        self.lpars = {}
        for name, entries in _table(scope, "lpars", optional=True, map_key=map_key).items():
            cpc = _identifier(name, self.roster, map_key + ".lpars")
            if cpc in self.lpars or not isinstance(entries, dict):
                raise ValueError(f"{map_key}.lpars: expected one LPAR map for {cpc!r}")
            explicit = _index(entries, LPAR, self.roster[cpc], f"{map_key}.lpars.{cpc}")
            if len(set(explicit.values())) != len(explicit):
                raise ValueError(f"{map_key}.lpars.{cpc}: multiple native names map to the same model LPAR")
            # Exact modeled names remain valid LPAR names. Do not let an alias
            # shadow a different known name on the same CPC.
            for native, alias in explicit.items():
                direct = [lpar for lpar in self.roster[cpc] if lpar.casefold() == native.casefold()]
                if direct and direct != [alias]:
                    raise ValueError(f"{map_key}.lpars.{cpc}: conflicting LPAR name {native!r}")
            self.lpars[cpc] = explicit

    def cpc(self, token):
        if PARTIAL.fullmatch(token):
            candidates = self.suffixes.get(token, ())
            if len(candidates) > 1:
                raise ValueError(f"CPC serial suffix {token!r} is ambiguous")
            if candidates:
                return self.cpcs[candidates[0]]
        elif token in self.cpcs:
            return self.cpcs[token]
        raise ValueError(f"no explicit mapping for CPC serial {token!r}")

    def lpar(self, cpc, token):
        if LPAR.fullmatch(token) is None:
            raise ValueError(f"invalid IMAGE_ID {token!r}")
        aliases = self.lpars.get(cpc, {})
        if token in aliases:
            return aliases[token]
        direct = _identifier(token, self.roster[cpc], "IMAGE_ID")
        if direct in aliases.values():
            raise ValueError(f"IMAGE_ID {token!r} is a model alias, not its mapped native LPAR name")
        return direct

    def unqualified_lpar(self, token):
        if LPAR.fullmatch(token) is None:
            raise ValueError(f"invalid LPAR name {token!r}")
        matches = []
        for cpc, roster in self.roster.items():
            aliases = self.lpars.get(cpc, {})
            if token in aliases:
                matches.append((cpc, aliases[token]))
            else:
                matches.extend((cpc, lpar) for lpar in roster
                               if lpar.casefold() == token.casefold() and lpar not in aliases.values())
        if len(matches) != 1:
            raise ValueError(f"unknown or ambiguous unqualified LPAR name {token!r}; use the LPAR name and qualify duplicates with a CPC serial")
        return matches[0]

    def product(self, token):
        if PRODUCT.fullmatch(token) is None:
            raise ValueError(f"invalid PRODUCT_ID {token!r}, expected NNNN-XXX")
        if token not in self.product_ids:
            raise ValueError(f"no explicit mapping for PRODUCT_ID {token!r}")
        return self.product_ids[token]


def _line_error(line, message):
    return ValueError(f"EXCLUDE89 commands line {line}: {message}")


def _add_fields(remaining, fields, line):
    while remaining:
        match = FIELD.match(remaining)
        if match is None:
            raise _line_error(line, f"expected NAME=value near {remaining.split(maxsplit=1)[0]!r}")
        name, value = match.groups()
        name = name.upper()
        if name not in ALLOWED:
            raise _line_error(line, f"unknown parameter {name}")
        if name in fields:
            raise _line_error(line, f"duplicate parameter {name} (first set on line {fields[name][1]})")
        if not value.isascii():
            raise _line_error(line, f"{name} must be ASCII")
        fields[name] = value.upper(), line
        remaining = remaining[match.end():].lstrip()


def _blocks(text):
    """Collect contiguous physical lines; a blank line or new command ends a block."""
    current = None
    for number, raw in enumerate(text.splitlines(), 1):
        # BMC's web examples use nonbreaking spaces for indentation.
        line = raw.replace("\u00a0", " ").strip()
        if not line:
            if current is not None:
                yield current
                current = None
            continue
        keyword, *tail = line.split(maxsplit=1)
        if keyword.upper() == "EXCLUDE89":
            if current is not None:
                yield current
            current = (number, number, {})
            _add_fields(tail[0] if tail else "", current[2], number)
        elif FIELD_KEY.match(line):
            if current is None:
                raise _line_error(number, "orphan parameter (expected EXCLUDE89 before its fields)")
            current = current[0], number, current[2]
            _add_fields(line, current[2], number)
        else:
            raise _line_error(number, "expected the Model Builder EXCLUDE89 command or a parameter continuation")
    if current is not None:
        yield current


def _selection(text, resolve, field):
    if text == "*ALL":
        return text
    tokens = [part.strip() for part in text.split(",")]
    if "*ALL" in tokens:
        raise ValueError(f"{field}: *ALL cannot be mixed with explicit names")
    if len(set(tokens)) != len(tokens):
        raise ValueError(f"{field}: duplicate identifier")
    # Distinct IBM numbers can map to one modeled product. Preserve a single
    # contribution for that modeled product, even when both IDs are listed.
    return list(dict.fromkeys(resolve(token) for token in tokens))


def _time(value, field):
    date = HOUR.fullmatch(value)
    if date is None:
        raise ValueError(f"{field}: expected yyyy/mm/dd/hh")
    try:
        return datetime(*(int(n) for n in date.groups())).isoformat()
    except ValueError as exc:
        raise ValueError(f"{field}: invalid site-clock hour ({exc})") from exc


def read_site_model(path, context="EXCLUDE89"):
    """Read the command's model without accepting duplicate JSON keys."""
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{context} model: duplicate JSON key {key!r}")
            result[key] = value
        return result
    model = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    if not isinstance(model,dict):
        raise ValueError(f"{context} model: expected an object")
    return model


def import_commands(data, model, *, site=None):
    """Validate the whole UTF-8 input and return an effective model and rule-line audit."""
    if "exclude89" in model and model["exclude89"] != []:
        raise ValueError("EXCLUDE89 command import cannot be combined with modeled exclude89 rules")
    site = site or SiteMap(model)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        prefix = data[:exc.start]
        line = len(prefix.splitlines()) + int(not prefix or prefix.endswith((b"\r", b"\n")))
        raise ValueError(f"EXCLUDE89 commands line {line}: expected UTF-8") from exc
    rules, sources = [], []
    for first, last, fields in _blocks(text):
        missing = REQUIRED - fields.keys()
        if missing:
            raise _line_error(first, "missing required parameter " + ", ".join(sorted(missing)))

        def resolve(field, transform, default=None):
            value, number = fields.get(field, (default, first))
            try:
                return transform(value)
            except ValueError as exc:
                raise _line_error(number, exc) from exc

        cpc = resolve("CPC", site.cpc)
        active, active_line = fields.get("ACTIVE", ("Y", first))
        if active not in ("Y", "N"):
            raise _line_error(active_line, "ACTIVE must be Y or N")
        start = resolve("START", lambda value: _time(value, "START"))
        resume = resolve("RESUME", lambda value: _time(value, "RESUME"))
        if start >= resume:
            raise _line_error(fields["RESUME"][1], "START must precede RESUME")
        if not model.get("products"):
            raise _line_error(first, "configure at least one product")
        lpars = resolve("IMAGE_ID", lambda value: _selection(value, lambda token: site.lpar(cpc, token), "IMAGE_ID"), "*ALL")
        products = resolve("PRODUCT_ID", lambda value: _selection(value, site.product, "PRODUCT_ID"), "*ALL")
        rules.append(dict(cpc=cpc, start=start, resume=resume, active=active == "Y", lpars=lpars, products=products))
        sources.append(dict(rule=len(rules), line=first, end_line=last))
    if not rules:
        raise ValueError("EXCLUDE89 command input has no commands")
    effective = dict(model, exclude89=rules)
    # Use the ordinary JSON rule validator as the final authority.
    Rules(effective)
    return effective, sources
