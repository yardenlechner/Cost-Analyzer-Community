"""Rank historical hourly product candidates using the validated local activity matrix."""
from collections import defaultdict
from datetime import datetime, timedelta
from fractions import Fraction

from group_history import allocate_group
from historical_cap_hours import reduction_counts
from historical_caps import fraction_parts, peak_summary, string_amount


def product_hour(utc, local, members, writers, issues):
    contributions = []
    raw_total = candidate_total = None
    if members is not None:
        raw_total = candidate_total = Fraction(0)
        for lpar in members:
            row = writers[lpar]
            raw = (Fraction(row["raw_lac_sum"], row["observed_count"])
                   if row["raw_coverage_complete"] else None)
            parts = row["individual_candidate_fraction"]
            candidate = Fraction(*parts) if parts is not None else None
            if raw is None:
                issues.append(f"{lpar}: incomplete raw measurements")
            if candidate is None:
                issues.append(f"{lpar}: unresolved individual capacity")
            raw_total = raw_total + raw if raw_total is not None and raw is not None else None
            candidate_total = candidate_total + candidate if candidate_total is not None and candidate is not None else None
            contributions.append(dict(lpar=lpar, raw_msu=string_amount(raw), raw_fraction=fraction_parts(raw),
                                      individual_comparison_basis=row["comparison_basis"],
                                      individual_candidate_msu=string_amount(candidate),
                                      individual_candidate_fraction=fraction_parts(candidate)))
    return dict(hour_utc=utc, hour_local=local, active_lpars=members, issues=issues,
                raw_msu=string_amount(raw_total), raw_fraction=fraction_parts(raw_total),
                individual_candidate_msu=string_amount(candidate_total),
                individual_candidate_fraction=fraction_parts(candidate_total),
                contributors=contributions if members is not None else None)


def group_hour(hour, writers, groups):
    """Use only this product's active members and the reconciled settings of their groups."""
    issues = []
    reduced = {}
    detail = dict(group_candidate_msu=None, group_candidate_fraction=None, group_contributors=None,
                  group_details=[], group_issues=issues, group_reductions=reduced, group_reduction_bounds={},
                  active_group_membership_known=True)
    if hour["individual_candidate_fraction"] is None:
        issues.extend(hour["issues"])
    if hour["contributors"] is None:
        detail["active_group_membership_known"] = False
        return detail

    lpar_amounts = dict.fromkeys(writers, Fraction(0))
    group_amounts = dict.fromkeys(groups, Fraction(0))
    active = defaultdict(dict)
    for part in hour["contributors"]:
        lpar = part["lpar"]
        writer = writers[lpar]
        parts = part["individual_candidate_fraction"]
        value = Fraction(*parts) if parts is not None else None
        if writer["status"] == "ungrouped":
            if value is not None:
                lpar_amounts[lpar] = value
        elif writer["status"] == "member":
            active[writer["group"]][lpar] = value
        else:
            issues.extend(f"{lpar}: {issue}" for issue in writer["issues"])
            # A bad limit can leave the writer's group name certain. Keep
            # unrelated confirmed memberships usable for their hour counts.
            named = [name for name, group in groups.items() if lpar in group["members"]]
            if len(named) == 1 and set(writer["issues"]) <= {"group_limit_changed", "positive_group_limit_unavailable"}:
                active[named[0]][lpar] = value
            else:
                detail["active_group_membership_known"] = False

    for name, amounts in sorted(active.items()):
        group = groups[name]
        if group["status"] != "consistent_observations":
            reduced[name] = None
            issues.extend(f"{name}: {issue}" for issue in group["issues"])
            continue
        limit = group["limit_msu"]
        if None in amounts.values() or not detail["active_group_membership_known"]:
            # Candidate MSUs are nonnegative. A known subtotal above the agreed
            # limit already proves a reduction even if more MSUs could be added.
            known_subtotal = sum(v for v in amounts.values() if v is not None)
            detail["group_reduction_bounds"][name] = dict(
                known_member_sum_fraction=fraction_parts(known_subtotal), limit_msu=limit,
                known_members=sorted(lpar for lpar, amount in amounts.items() if amount is not None),
                unresolved_members=sorted(lpar for lpar, amount in amounts.items() if amount is None))
            reduced[name] = True if known_subtotal > limit else None
            continue
        subtotal, kept, assigned = allocate_group(amounts, limit)
        lpar_amounts.update(kept)
        group_amounts[name] = assigned
        reduced[name] = assigned > 0
        detail["group_details"].append(dict(group=name, active_lpars=sorted(amounts), limit_msu=limit,
                                            member_sum_msu=string_amount(subtotal), binding=reduced[name]))
    if not issues and hour["individual_candidate_fraction"] is not None:
        total = sum(lpar_amounts.values()) + sum(group_amounts.values())
        detail.update(group_candidate_msu=string_amount(total), group_candidate_fraction=fraction_parts(total),
                      group_contributors=dict(lpars={k: string_amount(v) for k,v in lpar_amounts.items()},
                                              groups={k: string_amount(v) for k,v in group_amounts.items()}),
                      group_contributor_fractions=dict(lpars={k: fraction_parts(v) for k,v in lpar_amounts.items()},
                                                       groups={k: fraction_parts(v) for k,v in group_amounts.items()}))
    return detail


def product_period_peaks(caps, capacity, model, local_bounds, group_evidence=None):
    start, end = (datetime.fromisoformat(caps[key]).replace(tzinfo=None)
                  for key in ("start_utc", "end_utc_exclusive"))
    offset = local_bounds[0] - start
    local_activity = {(r["cpc"], r["hour"]): r["active_product_lpars"] for r in capacity["hours"]}
    writers = defaultdict(lambda: defaultdict(dict))
    for row in caps["rows"]:
        writers[row["cpc"]][row["hour_utc"]][row["lpar"]] = row

    if group_evidence is None:
        from raw_groups import evaluate
        group_evidence = evaluate(caps)
    memberships = defaultdict(dict)
    group_limits = defaultdict(dict)
    for r in group_evidence["rows"]:
        memberships[r["cpc"], r["hour_utc"]][r["lpar"]] = r
    for g in group_evidence["groups"]:
        group_limits[g["cpc"], g["hour_utc"]][g["group"]] = g
    results = []
    observed_groups = defaultdict(set)
    for group in group_evidence["groups"]:
        observed_groups[group["cpc"]].add(group["group"])
    for cpc in model["cpcs"]:
        clock_ok = (local_bounds[1] - end == offset and offset % timedelta(hours=1) == timedelta(0)
                    and caps["activity_clock_offsets_us"].get(cpc) == [offset // timedelta(microseconds=1)])
        for product in model["products"]:
            hours = []
            for utc, measurements in sorted(writers[cpc].items()):
                local = None
                members = None
                issues = []
                if clock_ok:
                    local = (datetime.fromisoformat(utc).replace(tzinfo=None) + offset).isoformat()
                    members = local_activity.get((cpc, local), {}).get(product)
                    if members is None:
                        issues.append("product activity or local capacity coverage unavailable")
                else:
                    issues.append("ambiguous or unsupported local/UTC alignment")
                observation = product_hour(utc, local, members, measurements, issues)
                observation.update(group_hour(observation, memberships[cpc, utc], group_limits[cpc, utc]))
                hours.append(observation)
            report = dict(cpc=cpc, product=product, expected_hours=len(hours), hours=hours,
                          cap_reduction_hours=reduction_counts(hours, model["cpcs"][cpc], observed_groups[cpc]))
            for key, field in (("raw", "raw_fraction"), ("individual_candidate", "individual_candidate_fraction"),
                               ("group_candidate", "group_candidate_fraction")):
                series = [(r["hour_utc"], Fraction(*r[field])) for r in hours if r[field] is not None]
                report[key] = peak_summary(series, len(hours))[0]
            first = report["individual_candidate"]["first_peak_hour_utc"]
            report["first_peak_contributors"] = next((r["contributors"] for r in hours if r["hour_utc"] == first), None)
            group_first = report["group_candidate"]["first_peak_hour_utc"]
            report["first_group_peak_contributors"] = next(
                (r["group_contributors"] for r in hours if r["hour_utc"] == group_first), None)
            results.append(report)
    return results
