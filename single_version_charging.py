"""Read and edit site-declared SVC relationships, without applying contract prices."""
from collections import defaultdict
from hashlib import sha256
import json

from mvm import Scope, csv_line
from scrt_reference import model_digest
from usage_period import HOUR, Policy, adjacent, site_hour

TERMS_SCHEMA = "workbench-svc-terms-v1"
EDIT_SCHEMA = "workbench-svc-edit-v1"
BASIS = ("Site-declared newer-to-older relationship only. Product equivalence, IBM contract eligibility, "
         "waiver and charge are not established. Modeled MVM grouping is not vendor evidence. "
         "Ordinary scenario prices are not SVC-adjusted.")
TERM_KEYS = ("newer_product", "older_product", "start_usage_month", "end_usage_month_exclusive")


def json_bytes(data):
    return (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def read(data):
    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate JSON key in SVC input")
        return result
    return json.loads(data, object_pairs_hook=unique)


def term_payload(term):
    return dict(zip(TERM_KEYS, term))


def pack(policy, terms):
    return dict(schema=TERMS_SCHEMA, usage_period=policy.mode, terms=[term_payload(term) for term in sorted(terms)])


def parse_term(item, model, policy, family_by_version):
    if not isinstance(item, dict) or item.keys() != set(TERM_KEYS):
        raise ValueError("SVC term requires newer_product, older_product and half-open usage-month bounds")
    newer, older, start, end = (item[key] for key in TERM_KEYS)
    products = model.get("products", {})
    for product in (newer, older):
        if not isinstance(product, str) or not product or product not in products:
            raise ValueError("SVC requires exact configured product IDs for newer and older versions")
    if newer == older:
        raise ValueError("SVC requires distinct newer and older products")
    if (newer in family_by_version and older in family_by_version
            and family_by_version[newer] != family_by_version[older]):
        raise ValueError("SVC products belong to different declared MVM families")
    policy.window(start)
    policy.window(end)
    if start >= end:
        raise ValueError("SVC term requires increasing usage-month bounds")
    return newer, older, start, end


def validate(terms):
    if len(set(terms)) != len(terms):
        raise ValueError("duplicate SVC term")
    endpoints = defaultdict(list)
    for newer, older, start, end in terms:
        endpoints[newer].append((start, end))
        endpoints[older].append((start, end))
    for product, spans in endpoints.items():
        ordered = sorted(spans)
        if any(following[0] < previous[1] for previous, following in zip(ordered, ordered[1:])):
            raise ValueError(f"conflicting overlapping SVC terms for product {product!r}")


def checked_month(policy, usage, direction):
    base = policy.window(usage).start
    try:
        return adjacent(base, direction, policy.day).isoformat()[:7]
    except ValueError:
        return None


def modeled_months(model, policy):
    start, end = (site_hour(model[key]) for key in ("start", "end"))
    if start >= end:
        raise ValueError("SVC audit requires increasing model hours")
    current, final = policy.key(start.isoformat()), policy.key((end-HOUR).isoformat())
    months = []
    while current <= final:
        months.append(current)
        if current == final:
            break
        current = checked_month(policy, current, 1)
    return months


def effective(terms, month):
    return next((bound for bound in terms if bound[2] <= month < bound[3]), None)


def audit_months(model, policy, before, after, mvm_scope, family_by_version, edited_term):
    old_pairs, new_pairs = defaultdict(list), defaultdict(list)
    for source, target in ((before, old_pairs), (after, new_pairs)):
        for term in source:
            target[term[:2]].append(term)
    modeled = set(modeled_months(model, policy))
    rows = []
    for pair in sorted(old_pairs.keys() | new_pairs.keys()):
        old, new = old_pairs[pair], new_pairs[pair]
        reference_terms = {*old, *new}
        first = min(term[2] for term in reference_terms)
        last = max(term[3] for term in reference_terms)
        labels = modeled.copy()
        for _, _, start, end in reference_terms:
            labels.update({checked_month(policy, start, -1), start, checked_month(policy, end, -1), end} - {None})
        newer, older = pair
        family = family_by_version.get(newer)
        for usage in sorted(labels):
            same_family = family is not None and all(p in mvm_scope.roster(family, usage) for p in pair)
            previous, current = effective(old, usage), effective(new, usage)
            transition = "linked" if current and not previous else "cleared" if previous and not current else "unchanged"
            phase = ("during" if previous or current else "before" if usage < first else
                     "after" if usage >= last else "between")
            overlap = (sorted(cpc for cpc in mvm_scope.cpc_months
                              if any(mvm_scope.includes(cpc, usage, p) for p in pair))
                       if previous or current else [])
            edit_phase = None
            if edited_term is not None and edited_term[:2] == pair:
                edit_phase = "before" if usage < edited_term[2] else "during" if usage < edited_term[3] else "after"
            rows.append(dict(usage_month=usage, **policy.window(usage).metadata(), in_model=usage in modeled,
                             newer_product=newer, older_product=older, phase=phase, edit_phase=edit_phase,
                             state_before="linked" if previous else "not_linked",
                             state_after="linked" if current else "not_linked", transition=transition,
                             term_before=term_payload(previous) if previous else None,
                             term_after=term_payload(current) if current else None,
                             modeled_family=family if same_family else None,
                             modeled_family_evidence="same_declared_mvm_family" if same_family else "not_corroborated",
                             concurrent_modeled_mvm_cpcs=overlap, product_equivalence="not_verified", svc_eligibility="not_verified",
                             older_version_waiver=None))
    return sorted(rows, key=lambda item: (item["usage_month"], item["newer_product"], item["older_product"]))


def evaluate(model, terms_data=None, edit_data=None):
    policy = Policy(model)
    mvm_scope = Scope(model)
    family_by_version = mvm_scope.family_by_version
    before = []
    if terms_data is not None:
        source = read(terms_data)
        if (not isinstance(source, dict) or source.keys() != {"schema", "usage_period", "terms"}
                or source["schema"] != TERMS_SCHEMA or source["usage_period"] != policy.mode
                or not isinstance(source["terms"], list)):
            raise ValueError(f"SVC state requires {TERMS_SCHEMA}, the model usage_period, and a terms list")
        before = [parse_term(item, model, policy, family_by_version) for item in source["terms"]]
        validate(before)
    original = pack(policy, before)
    after = before.copy()
    replay = target = None
    model_sha = model_digest(model)
    if edit_data is not None:
        edit = read(edit_data)
        required = {"schema", "usage_period", "action", "term"}
        if (not isinstance(edit, dict) or edit.keys() not in (required, required | {"binding"})
                or edit["schema"] != EDIT_SCHEMA or edit["usage_period"] != policy.mode
                or edit["action"] not in ("link", "clear")):
            raise ValueError(f"SVC edit requires {EDIT_SCHEMA}, the model usage_period, a link or clear action, and one term")
        target = parse_term(edit["term"], model, policy, family_by_version)
        request = dict(schema=EDIT_SCHEMA, usage_period=policy.mode, action=edit["action"], term=term_payload(target))
        binding = dict(model_sha256=model_sha, prior_terms_sha256=digest(original), edit_sha256=digest(request))
        if "binding" in edit and edit["binding"] != binding:
            raise ValueError("bound SVC edit does not match the model, prior terms, or operation")
        if edit["action"] == "link":
            after.append(target)
            validate(after)
        else:
            if target not in after:
                raise ValueError("SVC clear must match one existing term exactly, including both usage-month bounds")
            after.remove(target)
        replay = dict(request, binding=binding)
    saved = pack(policy, after)
    rows = audit_months(model, policy, before, after, mvm_scope, family_by_version, target)
    report = dict(usage_period=policy.mode, clock_basis=policy.clock_basis, scope="site_declaration",
                  basis=BASIS, model_sha256=model_sha, prior_terms_sha256=digest(original),
                  saved_terms_sha256=digest(saved), terms_before=original["terms"], terms_after=saved["terms"],
                  operation=replay, rows=rows, charge=None)
    return saved, replay, report


def csv_bytes(report):
    columns = ("usage_month", "usage_period", "period_start", "period_end_exclusive", "in_model",
               "newer_product", "older_product", "phase", "edit_phase", "state_before", "state_after", "transition",
               "term_before", "term_after",
               "modeled_family", "modeled_family_evidence", "concurrent_modeled_mvm_cpcs", "product_equivalence", "svc_eligibility",
               "older_version_waiver")
    lines = [csv_line(columns)]
    for row in report["rows"]:
        cells = dict(row, concurrent_modeled_mvm_cpcs=json.dumps(row["concurrent_modeled_mvm_cpcs"], ensure_ascii=False))
        for key in ("term_before", "term_after"):
            cells[key] = json.dumps(row[key], ensure_ascii=False) if row[key] is not None else None
        lines.append(csv_line([cells[key] for key in columns]))
    return "".join(lines).encode("utf-8-sig")
