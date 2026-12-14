"""Effective-dated modeled PricingPlex utilization, not native CMP/Sysplex pricing."""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from analyze import amount
from exclude89 import for_product
from monthly import ranked
import mvm
from usage_period import HOUR, Policy, site_hour

BASIS = ("Modeled same-hour product R4HA using operator-declared CPC membership and the ordinary "
         "raw hourly mean LAC product series after any modeled EXCLUDE89 (scoped gross). No imported reductions "
         "or MVM family values are applied. Contradictory writer clocks withhold a candidate. Where writer clock evidence is incomplete, values rely on the declared common site-local clock.")
NATIVE_PRICING = "Unavailable: no native Sysplex or CMP pricing, product-family roll-up, base factors or base fees."
FAMILY_BASIS = ("Modeled same-hour MVM family R4HA. Take the per-CPC union of eligible LPARs after each version's "
                "modeled EXCLUDE89, then sum those family quantities across the effective PricingPlex members. "
                "No imported reductions. Conflicting writer clocks withhold a candidate. Where writer clock "
                "evidence is incomplete, values rely on the declared common site-local clock.")
FAMILY_NATIVE_PRICING = ("Unavailable: family utilization is not native CMP or Sysplex pricing, MVM or SVC "
                         "entitlement, or a license charge.")
UNRESOLVED = {"missing_capacity", "unknown_activity", "not_applicable"}
PEAK_INDICATOR_BASIS = (
    "CPC peaks rank each individual CPC only for its effective membership hours in this plex and usage month. "
    "Multiplex peaks are the maximum same-hour aggregate, never the sum of the CPC peaks. "
    "Both means that the CPC and Multiplex peak occurred at the same hour. All ties are displayed. "
    "Declared-clock candidates and incomplete coverage are reported separately from verified evidence."
)



@dataclass(frozen=True)
class Membership:
    start: datetime
    end: datetime | None
    cpcs: tuple

    def overlaps(self, after, before):
        return self.start < before and (self.end is None or self.end > after)


@dataclass(frozen=True)
class Plex:
    name: str
    label: str
    membership: tuple
    kind: str = "product"

    def reference(self):
        return {"name": self.name, self.kind: self.label}

    def window(self, start, end):
        return [(max(start, entry.start), min(end, entry.end) if entry.end is not None else end, entry.cpcs)
                for entry in self.membership if entry.overlaps(start, end)]


def configured(model):
    specifications = model.get("pricing_plexes", [])
    if not isinstance(specifications, list):
        raise ValueError("pricing_plexes must be a list")
    roster = model.get("cpcs", {})
    products = model.get("products", {})
    used = set()
    ownership = defaultdict(list)
    plexes = []
    family_scope = None
    for spec in specifications:
        if not isinstance(spec, dict) or spec.keys() not in ({"name","product","membership"}, {"name","family","membership"}):
            raise ValueError("pricing_plexes requires a name, one of product or family, and a membership list for each scope")
        kind = "family" if "family" in spec else "product"
        name, label, entries = (spec[k] for k in ("name",kind,"membership"))
        if not isinstance(name,str) or not name.strip() or name.strip() != name:
            raise ValueError("PricingPlex name must be nonblank and trimmed")
        if kind == "family" and family_scope is None:
            family_scope = mvm.Scope(model)
        available = products if kind == "product" else family_scope.families
        if not isinstance(label,str) or label not in available:
            raise ValueError(f"PricingPlex {name}: unknown configured {kind}")
        key = (name.casefold(), kind, label)
        if key in used:
            raise ValueError(f"PricingPlex {name}: duplicate name and {kind}")
        used.add(key)
        if not isinstance(entries,list) or not entries:
            raise ValueError(f"PricingPlex {name}/{label}: provide at least one membership interval")
        timeline = []
        for entry in entries:
            if (not isinstance(entry,dict) or not {"start","cpcs"} <= entry.keys()
                    or entry.keys() - {"start","end","cpcs"}):
                raise ValueError(f"PricingPlex {name}: membership requires start, cpcs and optional end")
            try:
                start = site_hour(entry["start"])
                end = site_hour(entry["end"]) if "end" in entry else None
            except ValueError as exc:
                raise ValueError(f"PricingPlex {name}: {exc}") from exc
            if end is not None and end <= start:
                raise ValueError(f"PricingPlex {name}: membership end must follow start")
            cpcs = entry["cpcs"]
            if (not isinstance(cpcs,list) or not cpcs or
                    any(not isinstance(cpc,str) or cpc not in roster for cpc in cpcs)
                    or len(set(cpcs)) != len(cpcs)):
                raise ValueError(f"PricingPlex {name}: provide distinct configured CPC(s)")
            timeline.append(Membership(start,end,tuple(cpcs)))
        timeline.sort(key=lambda item: item.start)
        for left,right in zip(timeline,timeline[1:]):
            if left.end is None or left.end > right.start:
                raise ValueError(f"PricingPlex {name}/{label}: overlapping membership intervals")
        for entry in timeline:
            for cpc in entry.cpcs:
                ownership[kind,label,cpc].append((entry,name))
        plexes.append(Plex(name,label,tuple(timeline),kind))
    for (kind,label,cpc), history in ownership.items():
        history.sort(key=lambda item: item[0].start)
        for (left,a),(right,b) in zip(history,history[1:]):
            if left.end is None or left.end > right.start:
                raise ValueError(f"PricingPlex {kind} {label}/{cpc}: competing membership in {a!r} and {b!r}")
    return plexes


def contribution(row, product):
    if not row or not row["complete"]:
        return {"status":"missing_capacity", "msu":None}
    if (for_product(row, product) or {}).get("status") == "excluded":
        return {"status":"excluded", "msu":None}
    value = row.get("product_means", {}).get(product)
    if value is None:
        return {"status":"unknown_activity", "msu":None}
    return {"status":"rankable", "msu":amount(value)}


def family_contribution(indexed, family_scope, family, cpc, period, hour):
    if not family_scope.applies(cpc, period.usage):
        return {"status": "not_applicable", "msu": None, "lpars": None}
    row = indexed.get((family,cpc,hour))
    if row is None:
        return {"status": "missing_capacity", "msu": None, "lpars": None}
    return {"status": row["status"], "msu": amount(row["msu"]) if row["msu"] is not None else None,
            "lpars": row["lpars"]}


def coincidence_clock(cpcs, hour, roster, evidence):
    """A candidate cannot represent two different recorded UTC starts."""
    if not cpcs:
        return {"status": "not_evaluated", "hour_utc": None, "writer_utc_candidates": {}}
    candidates = {}
    starts = set()
    complete = True
    ambiguous = False
    for cpc in cpcs:
        candidates[cpc] = {}
        for lpar in roster[cpc]:
            possible, verified, conflict = evidence.get((cpc,lpar,hour), ((),False,False))
            candidates[cpc][lpar] = [stamp.isoformat() for stamp in possible]
            starts.update(possible)
            complete &= verified
            ambiguous |= conflict
    if ambiguous or len(starts) > 1:
        status, utc = "conflicting_writer_clock", None
    elif complete and len(starts) == 1:
        status, utc = "verified_utc", next(iter(starts)).isoformat()
    else:
        status, utc = "site_clock_assumption", None
    return {"status": status, "hour_utc": utc, "writer_utc_candidates": candidates}


def peak_coverage(rankable, scheduled):
    if not rankable:
        return "no_rankable_observations"
    return "full" if rankable == scheduled else "partial"


def peak_indicators(observations, slices, levels):
    """Rank each CPC on its own effective observations, not the sum's eligibility."""
    scheduled = Counter()
    for start, end, members in slices:
        for cpc in members:
            scheduled[cpc] += (end-start)//HOUR
    cpcs = {}
    multiplex_hours = set(levels[0][1]) if levels else set()
    by_member = defaultdict(list)
    by_hour = {row["hour"]:row for row in observations}
    for row in observations:
        for cpc in row["members"]:
            by_member[cpc].append(row)
        row["peak_indicator"] = "multiplex_peak" if row["hour"] in multiplex_hours else None
        row["cpc_peak_indicators"] = {}
    for cpc in sorted(scheduled):
        local_rows = by_member[cpc]
        usable = []
        counts = Counter()
        for row in local_rows:
            contribution = row["contributors"][cpc]
            clock = row["cpc_clocks"][cpc]
            if contribution["msu"] is not None and clock["status"] != "conflicting_writer_clock":
                usable.append((row["hour"],contribution["msu"]))
                counts[clock["status"]] += 1
            elif contribution["status"] == "excluded":
                counts["excluded"] += 1
            else:
                counts["unresolved"] += 1
                if clock["status"] == "conflicting_writer_clock":
                    counts["conflict"] += 1
        cpc_levels = ranked(usable)
        high, tied = cpc_levels[0] if cpc_levels else (None,[])
        cpc_hours = set(tied)
        for hour, _ in usable:
            if hour not in cpc_hours and hour not in multiplex_hours:
                continue
            indicator = ("both" if hour in cpc_hours and hour in multiplex_hours
                         else "cpc_peak" if hour in cpc_hours else "multiplex_peak")
            # Local observations have the same identity as the shared hourly rows.
            # Assign via the timestamp index below, not by CPC-side arithmetic.
            observed = by_hour[hour]
            observed["cpc_peak_indicators"][cpc] = indicator
        cpcs[cpc] = dict(peak_msu=high,first_peak_hour=tied[0] if tied else None,peak_hours=tied,
                         coverage=peak_coverage(len(usable),scheduled[cpc]),
                         scheduled_hours=scheduled[cpc],rankable_hours=len(usable),unresolved_hours=counts["unresolved"],
                         excluded_hours=counts["excluded"],outside_model_hours=scheduled[cpc]-len(local_rows),
                         writer_clock_conflict_hours=counts["conflict"],
                         rankable_on_declared_clock_hours=counts["site_clock_assumption"])
    return cpcs


def summarize(plex, period, start, end, observe, *, clock):
    slices = plex.window(period.start, period.end)
    if not slices:
        return None
    all_cpcs = sorted({cpc for entry in plex.membership for cpc in entry.cpcs})
    month_members = sorted({cpc for _,_,members in slices for cpc in members})
    boundaries = [begin for begin,_,_ in slices]
    scheduled = sum((finish-begin)//HOUR for begin,finish,_ in slices)
    counts = Counter()
    observations = []
    hour = max(start, period.start)
    while hour < min(end, period.end):
        index = bisect_right(boundaries,hour)-1
        members = slices[index][2] if index >= 0 and hour < slices[index][1] else ()
        sources = {cpc:observe(cpc,hour) if cpc in members
                   else {"status":"nonmember","msu":None} for cpc in all_cpcs}
        expected = [sources[cpc] for cpc in members]
        total = None
        if not expected:
            status = "no_membership"
        elif any(row["status"] in UNRESOLVED for row in expected):
            status = "unresolved"
        elif all(row["status"] == "excluded" for row in expected):
            status = "excluded"
        else:
            status = "rankable"
            total = sum((row["msu"] for row in expected if row["msu"] is not None), Decimal(0))
        audit = clock(members,hour)
        individual = {cpc: ({field:audit[field] for field in ("status","hour_utc")} if len(members)==1 else
                            {field:value for field,value in clock((cpc,),hour).items() if field in ("status","hour_utc")})
                      for cpc in members}
        if status == "rankable" and audit["status"] == "conflicting_writer_clock":
            status, total = "unresolved", None
        observations.append(dict(hour=hour.isoformat(), status=status, msu=total, members=list(members),
                                 contributors=sources,clock=audit,cpc_clocks=individual))
        counts[status] += 1
        hour += HOUR
    membership_hours = len(observations)-counts["no_membership"]
    levels = ranked((row["hour"],row["msu"]) for row in observations)
    cpc_peaks = peak_indicators(observations,slices,levels)
    return dict(**plex.reference(), cpcs=all_cpcs, month_members=month_members,
                membership=[dict(start=begin.isoformat(), end=finish.isoformat(), cpcs=list(members))
                            for begin,finish,members in slices],
                levels=levels, cpc_peaks=cpc_peaks,
                peak_coverage=peak_coverage(counts["rankable"],scheduled),
                writer_clock_conflict_hours=sum(row["clock"]["status"] == "conflicting_writer_clock" for row in observations),
                rankable_on_declared_clock_hours=sum(row["status"] == "rankable" and
                                                    row["clock"]["status"] == "site_clock_assumption" for row in observations),
                scheduled_hours=scheduled, rankable_hours=counts["rankable"], unresolved_hours=counts["unresolved"],
                excluded_hours=counts["excluded"], outside_model_hours=scheduled-membership_hours,
                no_membership_hours=period.expected-scheduled, hours=observations)


def build(result, model, plexes=None, *, mvm_report=None, clock_evidence=None):
    plexes = configured(model) if plexes is None else plexes
    if not plexes:
        return None
    policy = Policy(model)
    start,end = (site_hour(model[key]) for key in ("start","end"))
    if start >= end:
        raise ValueError("PricingPlex requires an increasing whole-hour model period")
    indexed = {}
    for row in result["hours"]:
        key = row["cpc"], site_hour(row["hour"])
        if key in indexed:
            raise ValueError(f"duplicate capacity hour for {key}")
        indexed[key] = row
    family_names = {plex.label for plex in plexes if plex.kind == "family"}
    family_scope = mvm.Scope(model) if family_names else None
    clock_evidence = clock_evidence or {}
    roster = model["cpcs"]
    family_index = {}
    if family_scope is not None:
        mvm_report = mvm.build(result, model) if mvm_report is None else mvm_report
        for month in mvm_report["months"]:
            for row in month["rows"]:
                if row["version"] is None and row["family"] in family_names:
                    for hour in row["hours"]:
                        family_index[row["family"],row["cpc"],site_hour(hour["hour"])] = hour
    months = []
    cursor = start
    while cursor < end:
        period = policy.window(policy.key(cursor.isoformat()))
        rows = []
        for plex in plexes:
            if plex.kind == "product":
                def observe(cpc, hour):
                    return contribution(indexed.get((cpc,hour)),plex.label)
            else:
                def observe(cpc, hour):
                    return family_contribution(family_index,family_scope,plex.label,cpc,period,hour)
            def clock(cpcs, hour):
                return coincidence_clock(cpcs,hour,roster,clock_evidence)
            summary = summarize(plex,period,start,end,observe,clock=clock)
            if summary is not None:
                if plex.kind == "family":
                    summary["versions"] = list(family_scope.roster(plex.label, period.usage))
                rows.append(summary)
        months.append(dict(usage=period.usage, rows=rows, **period.metadata()))
        cursor = period.end
    schedules = [dict(**plex.reference(), membership=[
        dict(start=entry.start.isoformat(), end=entry.end.isoformat() if entry.end is not None else None,
             cpcs=list(entry.cpcs)) for entry in plex.membership]) for plex in plexes]
    family_metadata = dict(family_basis=FAMILY_BASIS,family_native_pricing=FAMILY_NATIVE_PRICING) if family_scope else {}
    return dict(basis=BASIS,native_pricing=NATIVE_PRICING,clock_basis=policy.clock_basis,
                declared_schedules=schedules,peak_indicator_basis=PEAK_INDICATOR_BASIS,months=months,**family_metadata)
