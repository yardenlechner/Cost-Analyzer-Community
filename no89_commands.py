"""Translate the BMC Model Builder NO89 command into ordinary model activity."""
import re

from exclude89_commands import PRODUCT, SiteMap

SITE_MAP = "no89_command_map"
FEATURE_KEY = re.compile(r"[0-9]{4}-[A-Z0-9]{3}(?::[A-Z0-9]+)?")
COMMAND = re.compile(r"NO89[ \t]+([^\s=:]+)(?:[ \t]*:[ \t]*([^\s=:]+))?[ \t]*=[ \t]*(.+)", re.IGNORECASE | re.ASCII)


def selection(site, raw):
    selectors = [entry.strip(" \t") for entry in raw.split(",")]
    pairs = set()
    for entry in selectors:
        parts = [part.strip(" \t") for part in entry.split(":")]
        if len(parts) not in (1, 2) or not all(parts):
            raise ValueError("expected a comma-separated list of LPAR or CPC:LPAR selectors")
        token = parts[-1]
        if token == "*ALL":
            if len(selectors) != 1:
                raise ValueError("*ALL cannot be combined with other selectors")
            if len(parts) == 1:
                return "ALL"
            cpc = site.cpc(parts[0])
            if not site.roster[cpc]:
                raise ValueError("selected CPC has no modeled LPARs")
            return [dict(cpc=cpc, lpar=lpar) for lpar in sorted(site.roster[cpc])]
        if len(parts) == 2:
            cpc = site.cpc(parts[0])
            pair = cpc, site.lpar(cpc, token)
        else:
            pair = site.unqualified_lpar(token)
        if pair in pairs:
            raise ValueError(f"duplicate resolved LPAR selector {entry!r}")
        pairs.add(pair)
    return [dict(cpc=cpc, lpar=lpar) for cpc,lpar in sorted(pairs)]


def make_site(model):
    if not isinstance(model,dict) or not isinstance(model.get("cpcs"),dict) or not isinstance(model.get("products"),dict):
        raise ValueError("NO89 model: expected model, cpcs and products objects")
    if any(not isinstance(lpars,list) for lpars in model["cpcs"].values()):
        raise ValueError("NO89 model: each CPC must have a list of LPAR names")
    for context, names in [("CPCs",model["cpcs"]), ("products",model["products"]),
                           *model["cpcs"].items()]:
        if (not isinstance(names,(dict,list)) or not names or not all(isinstance(name,str) and name for name in names)
                or len({name.casefold() for name in names}) != len(names)):
            raise ValueError(f"NO89 model: expected nonempty, unambiguous names for {context}")
    if any(not isinstance(report,dict) for report in model["products"].values()):
        raise ValueError("NO89 model: expected a modeled product object")
    return SiteMap(model, map_key=SITE_MAP, product_pattern=FEATURE_KEY, require_cpcs=False)


def import_commands(data, model, *, site=None):
    """Return effective model and physical-line audit without mutating the supplied model."""
    site = site or make_site(model)
    if not site.product_ids:
        raise ValueError(f"{SITE_MAP}.products: map at least one product or priced feature")
    if len(set(site.product_ids.values())) != len(site.product_ids):
        raise ValueError(f"{SITE_MAP}.products: each native product or priced feature needs a distinct modeled product")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        prefix = data[:exc.start]
        line = len(prefix.splitlines()) + int(not prefix or prefix.endswith((b"\r", b"\n")))
        raise ValueError(f"NO89 commands line {line}: expected UTF-8") from exc
    products = dict(model.get("products", {}))
    seen = {}
    sources = []
    for number, original in enumerate(content.replace("\r\n","\n").replace("\r","\n").split("\n"), 1):
        line = original.replace("\u00a0"," ").strip(" \t")
        if not line:
            continue
        try:
            match = COMMAND.fullmatch(line) if line.isascii() and all(ch == "\t" or ch.isprintable() for ch in line) else None
            if match is None:
                raise ValueError("expected one Model Builder NO89 product[:feature]=selectors command per line")
            native_product, native_feature, selectors = match.groups()
            pid = native_product.upper()
            if PRODUCT.fullmatch(pid) is None:
                raise ValueError("invalid IBM product number, expected NNNN-XXX")
            feature = native_feature.upper() if native_feature else None
            key = f"{pid}:{feature}" if feature else pid
            if FEATURE_KEY.fullmatch(key) is None:
                raise ValueError("invalid priced feature number, expected ASCII letters or digits")
            if key not in site.product_ids:
                raise ValueError(f"no explicit mapping for NO89 product or priced feature {key!r}")
            product = site.product_ids[key]
            if product in seen:
                raise ValueError(f"duplicate NO89 declaration for {key} (first set on line {seen[product]})")
            if "activity" in products[product]:
                raise ValueError(f"{product!r} already has modeled activity; remove it to import NO89")
            members = selection(site, selectors.upper())
            activity = dict(type="no89", members=members)
        except ValueError as exc:
            raise ValueError(f"NO89 commands line {number}: {exc}") from exc
        seen[product] = number
        products[product] = dict(products[product], activity=activity)
        sources.append(dict(line=number, product_id=pid, feature_code=feature, product=product, activity=activity))
    if not sources:
        raise ValueError("NO89 command input has no commands")
    return dict(model, products=products), sources
