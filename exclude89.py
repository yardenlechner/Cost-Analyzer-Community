"""Explicit, site-local product peak exclusions. Does not alter activity evidence."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal


def _identifier(value, choices, context):
    if isinstance(value, str):
        matches = [name for name in choices if name.casefold() == value.casefold()]
        if len(matches) == 1:
            return matches[0]
    raise ValueError(f"{context}: unknown or ambiguous identifier {value!r}")


def _selection(value, choices, context):
    if value == "*ALL":
        return value
    if not isinstance(value, list) or not value:
        raise ValueError(f"{context}: expected a nonempty list or *ALL")
    names = [_identifier(name, choices, context) for name in value]
    if len(set(names)) != len(names):
        raise ValueError(f"{context}: duplicate identifiers")
    return names


def _site_hour(value, context):
    try:
        time = datetime.fromisoformat(value) if isinstance(value, str) and "T" in value else None
    except ValueError:
        time = None
    if time is None or time.tzinfo is not None or any((time.minute, time.second, time.microsecond)):
        raise ValueError(f"{context}: use a whole site-local ISO hour (e.g. 2025-01-10T10:00:00)")
    return time


class Rules:
    def __init__(self, model):
        entries = model.get("exclude89", [])
        if not isinstance(entries, list):
            raise ValueError("exclude89 must be a list")
        roster, products = model["cpcs"], model.get("products", {})
        self.rules = []
        self._index = defaultdict(list)
        for n, entry in enumerate(entries, 1):
            tag = f"exclude89 rule {n}"
            if (not isinstance(entry, dict) or not {"cpc", "start", "resume"} <= entry.keys()
                    or entry.keys() - {"cpc", "lpars", "products", "start", "resume", "active"}):
                raise ValueError(f"{tag}: expected cpc, start, resume and optional lpars, products, active")
            if not products:
                raise ValueError(f"{tag}: configure at least one product")
            cpc = _identifier(entry["cpc"], roster, tag + " cpc")
            lpars = _selection(entry.get("lpars", "*ALL"), roster[cpc], tag + " lpars")
            selection = _selection(entry.get("products", "*ALL"), products, tag + " products")
            start, resume = (_site_hour(entry[k], f"{tag} {k}") for k in ("start", "resume"))
            enabled = entry.get("active", True)
            if type(enabled) is not bool or start >= resume:
                raise ValueError(f"{tag}: active must be boolean and start must precede resume")
            self.rules.append(dict(rule=n, cpc=cpc, lpars=lpars, products=selection,
                                   start=start.isoformat(), resume=resume.isoformat(), active=enabled))
            if enabled:
                for product in products if selection == "*ALL" else selection:
                    self._index[cpc, product].append((n, start, resume, roster[cpc] if lpars == "*ALL" else lpars))

    def matches(self, cpc, product, hour):
        return {n: sorted(lpars) for n, start, resume, lpars in self._index.get((cpc, product), ())
                if start <= hour < resume}


def endpoint_scope(matches, roster, members):
    """Scope a candidate whose product membership and measurement are known."""
    selected = set().union(*matches.values())
    active = sorted(lpar for lpar in members if lpar in selected)
    eligible = sorted(lpar for lpar in members if lpar not in selected)
    if not eligible and (active or selected == set(roster)):
        status = "excluded"
    elif active:
        status = "partial"
    else:
        status = "no_active_match"
    return status, active, eligible


def decision(matches, roster, members, means, activity_known):
    """Explain matching rules, product evidence and the resulting candidate scope."""
    known = len(activity_known) == len(roster)
    complete = len(means) == len(roster)
    raw = sum((means[lpar] for lpar in members), Decimal(0)) if known and complete else None
    if not complete or not known:
        status = "missing_capacity" if not complete else "unknown_activity"
        active, eligible = [], None
    else:
        status, active, eligible = endpoint_scope(matches, roster, members)
    return dict(status=status, matches=matches, withheld_active_lpars=active,
                eligible_lpars=eligible, raw_product_msu=raw,
                unknown_activity_lpars=sorted(set(roster) - activity_known),
                missing_capacity_lpars=sorted(set(roster) - means.keys()))


def for_product(hour, product):
    return hour.get("product_exclusions", {}).get(product)


def eligible_members(hour, product):
    rule_decision = for_product(hour, product)
    if rule_decision:
        return rule_decision["eligible_lpars"]
    return hour.get("active_product_lpars", {}).get(product)
