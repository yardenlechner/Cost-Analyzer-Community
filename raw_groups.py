"""Summarize licensed capacity group observations from historical_caps.build().

Scope is the writer partitions represented in the audit, on one CPC at a time.
An agreed group setting is distinct from eligibility under SCRT's pricing rules.
"""
from collections import defaultdict

from historical_caps import RAW_COVERAGE_ISSUES


# These flags affect evidence of continuous observation or writer identity.
# Processor/DC limit issues belong to the separate individual capacity audit.


def _writer(row):
    issues = set(row["issues"]) & RAW_COVERAGE_ISSUES
    stamps = set()
    memberships = set()
    limits_by_group = defaultdict(set)
    for sample in row["intervals"]:
        stamp = sample.get("group_join_leave_stck")
        if stamp and stamp != "0000000000000000":
            stamps.add(stamp)
        state = sample["capacity_group_state"]
        if state == "none":
            memberships.add(None)
            continue
        if state != "member":
            issues.add("group_membership_unavailable")
            continue
        name = sample["capacity_group_name"]
        if not name:
            issues.add("group_name_unavailable")
            continue
        memberships.add(name)
        limits = limits_by_group[name]
        limit = sample["capacity_group_limit"]
        if limit is None or limit <= 0:
            issues.add("positive_group_limit_unavailable")
        else:
            limits.add(limit)
    if len(stamps) > 1:
        issues.add("group_join_leave_stamp_changed")
    if len(memberships) > 1:
        issues.add("group_membership_changed")
    if any(len(limits) > 1 for limits in limits_by_group.values()):
        issues.add("group_limit_changed")
    if not row["intervals"]:
        issues.add("no_writer_samples")
    group = next(iter(memberships)) if not issues else None
    result = dict(cpc=row["cpc"], hour_utc=row["hour_utc"], lpar=row["lpar"],
                  status="unresolved" if issues else "member" if group else "ungrouped",
                  group=group, limit_msu=next(iter(limits_by_group[group])) if group else None,
                  issues=sorted(issues))
    return result, limits_by_group


def evaluate(caps):
    """Summarize one normalized historical audit. All observations stay CPC/hour local."""
    rows = []
    groups = defaultdict(dict)
    uncertain = defaultdict(list)
    for evidence in caps["rows"]:
        row, observations = _writer(evidence)
        rows.append(row)
        cpc, hour, lpar = row["cpc"], row["hour_utc"], row["lpar"]
        # A gap or unknown name could hide membership of any observed group.
        if set(row["issues"]) & (RAW_COVERAGE_ISSUES | {"group_membership_unavailable", "group_name_unavailable", "group_join_leave_stamp_changed"}):
            uncertain[cpc, hour].append(lpar)
        for name, limits in observations.items():
            groups[cpc, hour, name][lpar] = (limits, row["issues"])

    summaries = []
    for (cpc, hour, group), writers in sorted(groups.items()):
        limits = sorted({value for observed, _ in writers.values() for value in observed})
        issues = {issue for _, reasons in writers.values() for issue in reasons}
        if uncertain[cpc, hour]:
            issues.add("uncertain_writer_membership")
        if len(limits) > 1:
            issues.add("inconsistent_group_limits")
        if not limits:
            issues.add("positive_group_limit_unavailable")
        summaries.append(dict(cpc=cpc, hour_utc=hour, group=group, members=sorted(writers),
                              status="unresolved" if issues else "consistent_observations",
                              limit_msu=None if issues else limits[0], observed_limits=limits,
                              max_observed_limit_msu=max(limits, default=None),
                              uncertain_writers=sorted(uncertain[cpc, hour]), issues=sorted(issues)))
    return dict(rows=rows, groups=summaries, roster_source=caps["roster_source"],
                scope="Writer-reported SMF70PFL/GNM/GMU in the selected CPC/LPAR roster. "
                      "Membership and limit agreement do not establish SCRT eligibility or billed usage.")
