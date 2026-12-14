"""Report TFP solution usage evidence and separately declared DevTest fixed cost."""
from collections import defaultdict
import csv
from datetime import datetime, timedelta
from fractions import Fraction
from io import StringIO
import re

from analyze import amount
from gp_control import _display
from usage_period import HOUR, Policy, site_hour

DISPATCH = "Estimated GP consumption"
ROLLING = "Observed raw R4HA peak"
QUANTITY_UNIT = "MSU"
RATE_UNIT = "MSU/h"
DISPATCH_SOURCE = ("Sum of measured interval effective shared-GP dispatch seconds (RMF 70-1 SMF70EDT) "
                   "times the writer's contemporaneous physical service rate. No hourly-rate or R4HA substitution.")
ROLLING_SOURCE = ("Maximum simultaneous sum of writer hourly mean SMF70LAC. Already rolling, "
                  "unadjusted, and never summed across time as consumed MSU.")
CLOCK_ISSUE = "Observed writers do not share one fixed site-local to UTC offset."
FIXED_COST_SOURCE = ("Monthly fixed fee supplied by the site for the declared DevTest solution and usage term. "
                     "Not calculated from usage, prorated, converted, or verified against an invoice.")
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")
CURRENCY = re.compile(r"[A-Z]{3}")


def fields(item, required, optional=()):
    return isinstance(item, dict) and set(required) <= item.keys() <= set(required) | set(optional)


def label(value, name):
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"TFP {name} requires a nonempty string")
    return value


class FixedCost:
    def __init__(self, item, policy):
        if not fields(item, ("usage_period", "periods")) or item["usage_period"] != policy.mode:
            raise ValueError("TFP DevTest fixed_cost requires the model's usage_period and periods")
        if not isinstance(item["periods"], list) or not item["periods"]:
            raise ValueError("TFP DevTest fixed_cost requires at least one effective period")
        periods = []
        for term in item["periods"]:
            if not fields(term, ("start_usage_month", "end_usage_month_exclusive", "currency", "amount")):
                raise ValueError("TFP DevTest fixed cost period requires usage-month bounds, currency and amount")
            start, end = (policy.window(term[key]).usage for key in
                          ("start_usage_month", "end_usage_month_exclusive"))
            if start >= end:
                raise ValueError("TFP DevTest fixed cost requires increasing usage-month bounds")
            currency, value = term["currency"], term["amount"]
            if not isinstance(currency, str) or not CURRENCY.fullmatch(currency):
                raise ValueError("TFP DevTest fixed cost requires an uppercase three-letter currency")
            if not isinstance(value, str) or len(value) > 128 or not DECIMAL.fullmatch(value):
                raise ValueError("TFP DevTest fixed cost amount requires a nonnegative decimal string (up to 128 characters)")
            periods.append((start, end, currency, value))
        self.periods = sorted(periods)
        for prior, following in zip(self.periods, self.periods[1:]):
            if following[0] < prior[1]:
                raise ValueError("TFP DevTest fixed cost periods overlap")

    def for_month(self, usage):
        for start, end, currency, value in self.periods:
            if start <= usage < end:
                return dict(status="applied", currency=currency, amount=value,
                            start_usage_month=start, end_usage_month_exclusive=end)
        return dict(status="not supplied", currency=None, amount=None,
                    start_usage_month=None, end_usage_month_exclusive=None)


class Configuration:
    def __init__(self, model):
        self.policy = Policy(model)
        self.solutions = {}
        self.devtest_fixed_cost = None
        self.assignments = defaultdict(list)
        self.roster = sorted((cpc,lpar) for cpc, lpars in model["cpcs"].items() for lpar in lpars)
        self.start, self.end = (site_hour(model[key]) for key in ("start", "end"))
        spec = model["tfp_usage"]
        if not fields(spec, ("solutions","assignments")):
            raise ValueError("tfp_usage requires solutions and assignments")
        solutions, assignments = spec["solutions"], spec["assignments"]
        if not isinstance(solutions, list) or not solutions or not isinstance(assignments, list):
            raise ValueError("TFP requires a nonempty list of solutions and a list of assignments")
        for item in solutions:
            if not fields(item, ("id","name","kind"), ("entitlement","fixed_cost")):
                raise ValueError("TFP solution requires id, name and kind, with optional entitlement and DevTest fixed_cost")
            identifier = label(item["id"], "solution ID")
            name = label(item["name"], "solution name")
            kind = item["kind"]
            if identifier in self.solutions or kind not in ("Production", "DevTest"):
                raise ValueError("TFP requires unique solution IDs and a kind of Production or DevTest")
            if kind == "DevTest" and any(s["kind"] == kind for s in self.solutions.values()):
                raise ValueError("TFP permits one DevTest solution in a configuration")
            if "fixed_cost" in item:
                if kind != "DevTest":
                    raise ValueError("TFP fixed_cost is only allowed for DevTest")
                self.devtest_fixed_cost = FixedCost(item["fixed_cost"], self.policy)
            measure = ROLLING if kind == "DevTest" else DISPATCH
            unit = RATE_UNIT if kind == "DevTest" else QUANTITY_UNIT
            monthly = {}
            if "entitlement" in item:
                entitlement = item["entitlement"]
                if (not fields(entitlement, ("unit","monthly")) or entitlement["unit"] != unit
                        or not isinstance(entitlement["monthly"], dict)):
                    raise ValueError(f"TFP {identifier} entitlement requires monthly values in {unit}")
                for usage, value in entitlement["monthly"].items():
                    self.policy.window(usage)
                    monthly[usage] = str(amount(value))
            self.solutions[identifier] = dict(solution_id=identifier, name=name, kind=kind,
                                              metric=measure, unit=unit, monthly=monthly)
        for item in assignments:
            if not fields(item, ("cpc","lpar","solution","start_usage_month","end_usage_month_exclusive")):
                raise ValueError("TFP assignment requires CPC, LPAR, solution and half-open usage-month bounds")
            member = label(item["cpc"], "CPC"), label(item["lpar"], "LPAR")
            solution = label(item["solution"], "assigned solution")
            if member not in self.roster or solution not in self.solutions:
                raise ValueError("TFP assignment names an unknown modeled CPC/LPAR or solution")
            start, end = (self.policy.window(item[k]).usage for k in
                          ("start_usage_month", "end_usage_month_exclusive"))
            if start >= end:
                raise ValueError("TFP assignment requires increasing usage-month bounds")
            self.assignments[member].append((start,end,solution))
        for member, entries in self.assignments.items():
            entries.sort()
            for previous, following in zip(entries, entries[1:]):
                if following[0] < previous[1]:
                    raise ValueError(f"TFP assignment overlap for {member[0]}/{member[1]}")

    def allocated(self, usage):
        return {member: next((identifier for start,end,identifier in self.assignments.get(member, ())
                              if start <= usage < end), None) for member in self.roster}


def evidence(captured):
    indexed = defaultdict(dict)
    offsets = set()
    for series in captured["series"]:
        member = series["cpc"],series["lpar"]
        for row in series["hours"]:
            local = site_hour(row["hour_local"])
            if row["hour_utc"] is not None:
                offsets.add(local - datetime.fromisoformat(row["hour_utc"]).replace(tzinfo=None))
            indexed[local][member] = row
    return indexed, len(offsets) > 1


def metrics(row, clock_conflict):
    if row is None:
        return None,None,["No writer observation"]
    issues = list(row["issues"])
    quantity = peak = None
    if clock_conflict:
        issues.append(CLOCK_ISSUE)
    elif row["hour_utc"] is not None:
        if row["dispatch_consumed_msu_fraction"] is not None:
            quantity = Fraction(*row["dispatch_consumed_msu_fraction"])
        if row["raw_lac_fraction"] is not None:
            peak = Fraction(*row["raw_lac_fraction"])
    return quantity,peak,issues


def build(config, captured, *, include_exact=False, show_prices=False):
    indexed, clock_conflict = evidence(captured)
    fixed_cost = config.devtest_fixed_cost if show_prices else None
    local = config.start
    windows = defaultdict(list)
    while local < config.end:
        windows[config.policy.key(local.isoformat())].append(local)
        local += HOUR
    months = []
    unassigned = dict(solution_id=None, name="Unassigned",kind="Unassigned",metric=DISPATCH,unit=QUANTITY_UNIT,monthly={})
    for usage, times in windows.items():
        window = config.policy.window(usage)
        allocated = config.allocated(usage)
        members = defaultdict(list)
        known_by_lpar = defaultdict(int)
        for member, identifier in allocated.items():
            members[identifier].append(member)
        hourly = []
        amounts = defaultdict(lambda: defaultdict(list))
        for local in times:
            for cpc, lpar in config.roster:
                member = cpc,lpar
                identifier = allocated[member]
                solution = config.solutions.get(identifier,unassigned)
                observation = indexed[local].get(member)
                quantity, rate, issues = metrics(observation,clock_conflict)
                value = rate if solution["kind"] == "DevTest" else quantity
                if value is not None:
                    known_by_lpar[member] += 1
                    amounts[identifier][local].append(value)
                hourly.append(dict(hour_local=local.isoformat(), hour_utc=observation["hour_utc"] if observation else None,
                                   cpc=cpc,lpar=lpar,solution_id=identifier,kind=solution["kind"],
                                   consumed_msu_estimate=_display(quantity),raw_r4ha_msu_per_hour=_display(rate),
                                   issues=issues))
        rows = []
        lpars = []
        for solution in [*config.solutions.values(),unassigned]:
            identifier = solution["solution_id"]
            roster = members[identifier]
            n = len(roster)
            expected = n * window.expected
            known = sum(known_by_lpar[member] for member in roster)
            outside = n * (window.expected - len(times))
            unresolved = n * len(times) - known
            coherent = {t: sum(v, Fraction()) for t,v in amounts[identifier].items() if len(v) == n}
            complete = n > 0 and known == expected
            peak_hours = []
            if solution["kind"] == "DevTest":
                value = max(coherent.values(), default=None)
                if value is not None:
                    peak_hours = [t.isoformat() for t,v in coherent.items() if v == value]
            else:
                value = sum((x for components in amounts[identifier].values() for x in components),Fraction()) if known else None
            entitlement = solution["monthly"].get(usage)
            variance = value - Fraction(entitlement) if complete and entitlement is not None else None
            rows.append(dict(**{key: val for key,val in solution.items() if key != "monthly"}, member_count=n,
                             known_value=_display(value), complete_value=_display(value) if complete else None,
                             peak_hours=peak_hours, comparable_hours=len(coherent), expected_lpar_hours=expected,
                             known_lpar_hours=known, unresolved_lpar_hours=unresolved, outside_model_lpar_hours=outside,
                             complete=complete, supplied_monthly_entitlement=entitlement,
                             usage_minus_entitlement=_display(variance)))
            if fixed_cost is not None and solution["kind"] == "DevTest":
                rows[-1]["fixed_cost"] = fixed_cost.for_month(usage)
            if include_exact:
                rows[-1]["complete_value_fraction"] = [value.numerator, value.denominator] if complete else None
            for cpc,lpar in roster:
                captured = known_by_lpar[cpc,lpar]
                lpars.append(dict(cpc=cpc,lpar=lpar,solution_id=identifier,name=solution["name"],metric=solution["metric"],
                                 known_hours=captured, unresolved_hours=len(times)-captured,outside_model_hours=window.expected-len(times)))
        months.append(dict(usage=usage,**window.metadata(),rows=rows,lpars=lpars,hours=hourly))
    report = dict(dispatch_source=DISPATCH_SOURCE, rolling_source=ROLLING_SOURCE, mixed_writer_clocks=clock_conflict,months=months)
    if fixed_cost is not None:
        report["devtest_fixed_cost_source"] = FIXED_COST_SOURCE
    return report


SUMMARY_CSV = ("usage_month","usage_period","period_start","period_end_exclusive","solution_id","name","kind",
               "metric","unit","member_count","known_value","complete_value","peak_hours","comparable_hours",
               "expected_lpar_hours","known_lpar_hours","unresolved_lpar_hours","outside_model_lpar_hours",
               "supplied_monthly_entitlement","usage_minus_entitlement")
HOURLY_CSV = ("usage_month","usage_period","hour_local","hour_utc","cpc","lpar","solution_id","kind",
              "consumed_msu_estimate","raw_r4ha_msu_per_hour","issues")
FIXED_COST_FIELDS = ("status","currency","amount","start_usage_month","end_usage_month_exclusive")
FIXED_COST_CSV = tuple("devtest_fixed_cost_" + key for key in FIXED_COST_FIELDS)


def csv_bytes(report, *, hourly=False):
    fields = HOURLY_CSV if hourly else SUMMARY_CSV
    show_fixed_cost = not hourly and "devtest_fixed_cost_source" in report
    if show_fixed_cost:
        fields += FIXED_COST_CSV
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(fields)
    for month in report["months"]:
        for row in month["hours" if hourly else "rows"]:
            item = {**month,**row,"usage_month":month["usage"]}
            if show_fixed_cost:
                item.update({column: row.get("fixed_cost", {}).get(key)
                             for column, key in zip(FIXED_COST_CSV, FIXED_COST_FIELDS)})
            cells = []
            for key in fields:
                value = item[key]
                if isinstance(value, list):
                    value = " · ".join(value)
                if (key in {"name","solution_id","cpc","lpar"} and isinstance(value,str)
                        and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")))):
                    value = "'" + value
                cells.append(value)
            writer.writerow(cells)
    return stream.getvalue().encode("utf-8-sig")
