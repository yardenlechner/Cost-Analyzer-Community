"""Load a site's model and stage independent Model Builder command imports."""
import json
from collections import defaultdict

from exclude89_commands import SiteMap, import_commands as import_exclude89, read_site_model
from no89_commands import import_commands as import_no89, make_site as no89_site


def merge(left, right, context):
    combined = dict(left)
    for key, value in right.items():
        if key in combined and combined[key] != value:
            raise ValueError(f"NO89/EXCLUDE89 site maps disagree on {context} identity {key!r}")
        combined[key] = value
    return combined


def share_identity(no89, exclude89):
    cpcs = merge(no89.cpcs,exclude89.cpcs,"CPC")
    if len(set(cpcs.values())) != len(cpcs):
        raise ValueError("NO89/EXCLUDE89 site maps assign multiple full serials to the same model CPC")
    lpars = {}
    for cpc in no89.lpars.keys() | exclude89.lpars.keys():
        members = merge(no89.lpars.get(cpc,{}),exclude89.lpars.get(cpc,{}),f"{cpc} LPAR")
        if len(set(members.values())) != len(members):
            raise ValueError(f"NO89/EXCLUDE89 site maps assign multiple native names to a model LPAR on {cpc}")
        lpars[cpc] = members
    merge(no89.product_ids,exclude89.product_ids,"IBM product")
    suffixes = defaultdict(list)
    for serial in cpcs:
        suffixes[serial[-4:]].append(serial)
    for site in (no89,exclude89):
        site.cpcs, site.suffixes, site.lpars = cpcs, suffixes, lpars


def load(path, *, exclude89=None, no89=None, container=None, prepare=None, strict_context=None):
    """Return prepared source model, effective model and per-command original bytes and audit."""
    if exclude89 is None and no89 is None and container is None and prepare is None:
        if strict_context is not None:
            model = read_site_model(path, strict_context)
            return model, model, {}
        # Keep the ordinary legacy parser's last-key behavior unless the model supplies
        # fixed-cost terms, MVM history or reduction evidence, where duplicate keys can silently change scope.
        duplicates = []
        fixed_cost = dated_mvm = reduction_evidence = False

        def collect(pairs):
            nonlocal fixed_cost, dated_mvm, reduction_evidence
            item = {}
            for key, value in pairs:
                if key in item and not duplicates:
                    duplicates.append(key)
                fixed_cost = fixed_cost or key == "fixed_cost"
                if key == "mvm" and isinstance(value, dict) and "version_months" in value:
                    dated_mvm = True
                if key == "reduction_policy" and isinstance(value, dict) and "evidence" in value:
                    reduction_evidence = True
                item[key] = value
            return item

        model = json.loads(path.read_text(), object_pairs_hook=collect)
        if reduction_evidence and duplicates:
            raise ValueError(f"Reduction evidence model has a duplicate JSON key: {duplicates[0]!r}")
        if fixed_cost and duplicates:
            raise ValueError(f"TFP fixed-cost model has a duplicate JSON key: {duplicates[0]!r}")
        if dated_mvm and duplicates:
            raise ValueError(f"MVM version_months model has a duplicate JSON key: {duplicates[0]!r}")
        return model, model, {}
    context = ("CONTAINER" if container is not None else "EXCLUDE89/NO89" if exclude89 and no89 else
               "NO89" if no89 else "EXCLUDE89" if exclude89 else "Cost coefficient adjustment")
    source = read_site_model(path, context)
    if prepare is not None:
        source = prepare(source)
    model = source
    imports = {}
    if container is not None:
        from container_commands import classified_lines, command_audit
        raw_container = container.read_bytes()
        embedded = classified_lines(raw_container)
    else:
        embedded = {}
    for name, separate in (("no89", no89), ("exclude89", exclude89)):
        if name in embedded and separate is not None:
            raise ValueError(f"{name.upper()} is present in both the CONTAINER task text and a separate input")
    has_no89 = no89 is not None or "no89" in embedded
    has_exclude89 = exclude89 is not None or "exclude89" in embedded
    no_site = ex_site = None
    if has_no89 and has_exclude89:
        no_site, ex_site = no89_site(source), SiteMap(source)
        share_identity(no_site,ex_site)
    if has_no89:
        data = no89.read_bytes() if no89 is not None else embedded["no89"]
        model, lines = import_no89(data,model,site=no_site)
        imports["no89"] = (data, dict(source_lines=lines))
    if has_exclude89:
        data = exclude89.read_bytes() if exclude89 is not None else embedded["exclude89"]
        model, lines = import_exclude89(data,model,site=ex_site)
        imports["exclude89"] = (data, dict(exclude89=model["exclude89"], source_lines=lines))
    if container is not None:
        imports["container"] = (raw_container, command_audit(embedded["container"], raw_container, model,
                                                              set(imports), set(embedded) - {"container"}))
    return source, model, imports
