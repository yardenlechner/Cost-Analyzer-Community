"""Traditional single-CPC group-cap comparison on one aligned hour of evidence."""
import argparse
import json
from collections import defaultdict
from datetime import timezone
from fractions import Fraction
from pathlib import Path
from scenario import amount, format_msu, parse_hour


def named_table(config, key, empty=False):
    table = config.get(key)
    if not isinstance(table, dict) or (not empty and not table):
        raise ValueError(f"expected named entries for {key}")
    if any(not isinstance(name, str) or not name.strip() for name in table):
        raise ValueError(f"empty or non-text name in {key}")
    return table


def truth(value, field):
    if value is not None and type(value) is not bool:
        raise ValueError(f"{field} must be true, false, or null")
    return value


def quantity(value):
    if value is None:
        return None
    if not isinstance(value, (int, str)) or isinstance(value, bool):
        raise ValueError("MSU input must be an integer or decimal string")
    return amount(str(value))


def allocate_group(individual, limit):
    """Apply a traditional group cap to the active members' exact hourly MSUs."""
    subtotal = sum(individual.values(), Fraction(0))
    if subtotal > limit:
        return subtotal, dict.fromkeys(individual, Fraction(0)), limit
    return subtotal, individual, Fraction(0)


def compare(config):
    """Each individual_msu represents a post-individual-limit, validated hourly MSU.

    A null member.group denotes ungrouped work. An absent group field means
    the member's assignment is unknown. Group eligibility requires a positive
    assertion covering stable applicable membership/limits throughout the hour.
    Missing activity and measurements remain unknown. Calculations concern
    only this hour of a traditional single-CPC product, with no price estimate.
    """
    if not isinstance(config,dict) or not isinstance(config.get("hour_utc"),str):
        raise ValueError("an evidence object with an explicit-offset hour_utc string is required")
    cpc = config.get("cpc")
    if not isinstance(cpc, str) or not cpc.strip():
        raise ValueError("a CPC identity is required")
    hour = parse_hour(config["hour_utc"])
    members = named_table(config,"members")
    groups = named_table(config,"groups",empty=True)
    products = named_table(config,"products")
    roster_complete = truth(config.get("roster_complete"),"roster_complete")
    limits = {}
    for name,rule in groups.items():
        if not isinstance(rule, dict):
            raise ValueError("invalid group rule")
        limit = quantity(rule.get("cap_msu"))
        if limit == 0:
            raise ValueError("group caps must be positive; use null for unknown")
        limits[name] = (limit, truth(rule.get("eligible"),"eligible"))
    individual = {}
    for name, row in members.items():
        if not isinstance(row, dict):
            raise ValueError("invalid LPAR row")
        group = row.get("group")
        if group is not None and group not in groups:
            raise ValueError(f"undeclared group for {name}")
        individual[name] = quantity(row.get("individual_msu"))
    results = []
    for product, activity in products.items():
        if not isinstance(activity, dict) or not activity.keys() <= members.keys():
            raise ValueError(f"unknown or malformed activity map for {product}")
        reasons = []
        if not roster_complete:
            reasons.append("incomplete_cpc_roster")
        active_groups = defaultdict(list)
        lpar_contribution = {name:Fraction() for name in members}
        group_contribution = {name:Fraction() for name in groups}
        uncapped = Fraction()
        for name, row in members.items():
            active = truth(activity.get(name),"active")
            if active is None:
                reasons.append(f"unknown_product_activity:{name}")
            if not active:
                continue
            value = individual[name]
            if value is None:
                reasons.append(f"missing_individual_msu:{name}")
                continue
            uncapped += value
            if "group" not in row:
                reasons.append(f"unknown_group_membership:{name}")
            elif row["group"] is None:
                lpar_contribution[name] = value
            else:
                active_groups[row["group"]].append(name)
        detail = []
        for group,names in sorted(active_groups.items()):
            limit,eligible = limits[group]
            if not eligible or limit is None:
                reasons.append(f"unconfirmed_group_limit_or_eligibility:{group}")
                continue
            amounts = {name: individual[name] for name in names}
            subtotal, kept, assigned = allocate_group(amounts, limit)
            capped = assigned > 0
            group_contribution[group] = assigned
            lpar_contribution.update(kept)
            detail.append(dict(group=group,active_members=sorted(names),member_sum_msu=format_msu(subtotal),
                               cap_msu=format_msu(limit),contribution_msu=format_msu(min(subtotal,limit)),capped=capped))
        total = sum(lpar_contribution.values()) + sum(group_contribution.values())
        results.append(dict(product=product,status="unresolved" if reasons else "calculated",reasons=reasons,
                            individual_sum_msu=None if reasons else format_msu(uncapped),
                            adjusted_msu=None if reasons else format_msu(total),groups=detail if not reasons else [],
                            contributors=None if reasons else dict(lpars={k:format_msu(v) for k,v in lpar_contribution.items()},
                                                                  groups={k:format_msu(v) for k,v in group_contribution.items()})))
    return dict(cpc=cpc,hour_utc=hour.astimezone(timezone.utc).isoformat(),results=results,
                scope="Traditional single-CPC, single-hour comparison with externally established individual limits, eligibility and product activity. No invoice or currency calculation.")


def example():
    """IBM SCRT 30.1.0 Table 61 and Figure 277, hour 80; illustrative UTC date."""
    members={"LPAR1":{"individual_msu":25,"group":None},"LPAR2":{"individual_msu":28,"group":"GRPA"},
             "LPAR3":{"individual_msu":44,"group":"GRPA"}}
    active={"z/OS":list(members),"Db2":["LPAR2","LPAR3"],"Domino":["LPAR3"],"File Manager":["LPAR1","LPAR2"]}
    return dict(cpc="IBM-EXAMPLE",hour_utc="2025-01-01T00:00:00Z",roster_complete=True,members=members,
                groups={"GRPA":{"eligible":True,"cap_msu":70}},
                products={p:{l:l in present for l in members} for p,present in active.items()})


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate evidence key: {key}")
        result[key] = value
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input",nargs="?",type=Path,help="hourly evidence JSON; default is the IBM numerical example")
    args=cli.parse_args()
    try:
        print(json.dumps(compare(json.loads(args.input.read_text(),object_pairs_hook=unique_pairs) if args.input else example()),indent=2))
    except (ArithmeticError,OSError,ValueError,KeyError,TypeError) as exc:
        cli.exit(2,f"error: {exc}\n")
