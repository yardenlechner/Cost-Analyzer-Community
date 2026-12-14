"""Opt-in MLC monthly family/version MSU evidence. Never determines charges."""
from collections import defaultdict
import csv
from decimal import Decimal
from itertools import groupby
from io import StringIO
import json
import re

import exclude89
from licensing import rules_for
from usage_period import BMC, CALENDAR, CLOCK_BASES, Policy


class Scope:
    def __init__(self, model):
        self.families = {}
        self.cpc_months = {}
        self.family_by_version = {}
        self.versions = self.family_by_version.keys()
        self.version_months = {}
        if "mvm" not in model:
            return
        self.policy = Policy(model)
        spec = model["mvm"]
        if not isinstance(spec, dict) or spec.keys() - {"version_months"} != {"families", "cpc_months"}:
            raise ValueError("mvm requires families and cpc_months")
        families, cpc_months = spec["families"], spec["cpc_months"]
        if not isinstance(families, dict) or not families or not isinstance(cpc_months, dict) or not cpc_months:
            raise ValueError("mvm families and cpc_months must be nonempty objects")
        products = model.get("products", {})
        seen = set()
        for family, versions in families.items():
            if not isinstance(family, str) or not family.strip() or family != family.strip() or family.casefold() in seen:
                raise ValueError("mvm family names must be nonempty and unique")
            seen.add(family.casefold())
            if (not isinstance(versions, list) or len(versions) < 2
                    or any(not isinstance(version, str) or version not in products for version in versions)):
                raise ValueError(f"mvm {family}: name at least two configured version products")
            if len(set(versions)) != len(versions) or self.versions & set(versions):
                raise ValueError(f"mvm {family}: a version product must occur once across all families")
            self.family_by_version.update(dict.fromkeys(versions, family))
            self.families[family] = tuple(versions)
            direct = {version: products[version] for version in versions if "activity" in products[version]}
            roster = {(c, l) for c, lpars in model.get("cpcs", {}).items() for l in lpars}
            registrations, _ = rules_for({"products": direct}, roster)
            for (owner, pid), matches in registrations.items():
                chosen = {}
                for version, flags in matches:
                    if any(other != version and flags & accepted for other, accepted in chosen.items()):
                        raise ValueError(f"mvm {family}: one registration ({owner}/{pid}) must not activate two versions")
                    chosen[version] = flags
        for cpc, months in cpc_months.items():
            if cpc not in model.get("cpcs", {}) or not isinstance(months, list) or not months:
                raise ValueError(f"mvm {cpc}: select a configured CPC and at least one usage month")
            for month in months:
                try:
                    self.policy.window(month)
                except ValueError as exc:
                    raise ValueError(f"mvm {cpc}: expected YYYY-MM usage months") from exc
            if len(set(months)) != len(months):
                raise ValueError(f"mvm {cpc}: duplicate usage months")
            self.cpc_months[cpc] = set(months)

        if "version_months" in spec:
            histories = spec["version_months"]
            if not isinstance(histories, dict) or not histories or histories.keys() - self.families.keys():
                raise ValueError("mvm version_months requires a nonempty object keyed by declared family")
            required = set().union(*self.cpc_months.values())
            for family, history in histories.items():
                if not isinstance(history, dict) or history.keys() != required:
                    raise ValueError(f"mvm version_months {family}: supply exactly the opted-in usage months {sorted(required)}")
                for month, versions in history.items():
                    if (not isinstance(versions, list) or not versions
                            or any(version not in self.families[family] for version in versions)
                            or len(set(versions)) != len(versions)):
                        raise ValueError(f"mvm version_months {family} {month}: select distinct declared versions")
                self.version_months[family] = history

    def roster(self, family, month):
        if family in self.version_months:
            return self.version_months[family].get(month, ())
        return self.families[family]

    def includes(self, cpc, month, product):
        family = self.family_by_version.get(product)
        return family is not None and self.applies(cpc, month) and product in self.roster(family, month)

    def applies(self, cpc, month):
        return month in self.cpc_months.get(cpc, ())

    def configuration(self):
        """Describe declarations independently of which periods have capture."""
        return dict(usage_period=self.policy.mode,
                    **({"version_months": self.version_months} if self.version_months else {}),
                    families={name: list(products) for name, products in self.families.items()},
                    cpc_months={cpc: sorted(months) for cpc, months in self.cpc_months.items()})


CLOCK_BASIS = CLOCK_BASES[CALENDAR]


BASIS = ("Modeled MVM, MSU only. Each version uses its eligible LPARs and the hourly family "
         "uses their simultaneous union. Family and version rows overlap and are not additive. "
         "No MVM charges, entitlement or contract validation.")


def version_evidence(hour, product):
    """Use the same activity/EXCLUDE89 scope as the ordinary product candidates."""
    if not hour["complete"]:
        return "missing_capacity", None
    decision = exclude89.for_product(hour, product) or {}
    if decision.get("status") == "excluded":
        return "excluded", ()
    members = exclude89.eligible_members(hour, product)
    if (members is None or product not in hour["product_means"]
            or any(lpar not in hour["lpar_means"] for lpar in members)):
        return "unknown_activity", None
    return ("active" if members else "inactive"), members


def observation(hour, status, members):
    observed = status in {"active", "inactive"}
    contributors = {lpar: str(hour["lpar_means"][lpar]) for lpar in members} if observed else None
    value = sum((Decimal(msu) for msu in contributors.values()), Decimal(0)) if observed else None
    return dict(hour=hour["hour"], status=status, msu=str(value) if observed else None, lpars=contributors)


def family_hour(hour, statuses):
    eligible = sorted({lpar for status, members in statuses if status == "active" for lpar in members})
    if any(status == "missing_capacity" for status, _ in statuses):
        return observation(hour, "missing_capacity", None)
    if any(status == "unknown_activity" for status, _ in statuses):
        return observation(hour, "unknown_activity", None)
    if eligible:
        return observation(hour, "active", eligible)
    if any(status == "excluded" for status, _ in statuses):
        return observation(hour, "excluded", ())
    return observation(hour, "inactive", ())


def summarize(series, expected, **scope):
    levels = defaultdict(list)
    counts = dict.fromkeys(("active", "inactive", "excluded", "unknown_activity", "missing_capacity"), 0)
    for hour in series:
        counts[hour["status"]] += 1
        if hour["msu"] is not None:
            levels[Decimal(hour["msu"])].append(hour["hour"])
    ranked = [[str(n), levels[n]] for n in sorted(levels, reverse=True)[:2]]
    return dict(**scope, levels=ranked, expected=expected, rankable=counts["active"] + counts["inactive"],
                outside_model=expected-len(series), counts=counts, hours=series)


def build(result, model):
    scope = Scope(model)
    if not scope.families:
        return None
    policy = scope.policy
    billing = model.get("billing_months", {})
    if not isinstance(billing, dict):
        raise ValueError("billing_months must map usage months to billing months")
    months = []
    for window, period in policy.grouped(result["hours"]):
        usage, expected = window.usage, window.expected
        rows = []
        for cpc, by_cpc in groupby(period, key=lambda h: h["cpc"]):
            if not scope.applies(cpc, usage):
                continue
            hours = list(by_cpc)
            for family in scope.families:
                products = scope.roster(family, usage)
                family_series = []
                version_series = {product: [] for product in products}
                for hour in hours:
                    versions = [version_evidence(hour, product) for product in products]
                    family_series.append(family_hour(hour, versions))
                    for product, (status, members) in zip(products, versions):
                        version_series[product].append(observation(hour, status, members))
                rows.append(summarize(family_series, expected, cpc=cpc, family=family, version=None))
                for product, series in version_series.items():
                    rows.append(summarize(series, expected, cpc=cpc, family=family, version=product))
        if rows:
            entry = dict(usage=usage, billing=billing.get(usage), rows=rows, **window.metadata())
            if scope.version_months:
                entry["families"] = {family: list(scope.roster(family, usage)) for family in scope.families}
            months.append(entry)
    return dict(basis=BASIS, clock_basis=policy.clock_basis, configuration=scope.configuration(), months=months)


def table_headers(mode):
    return ["CPC", "Family", "Row scope", "Version product", "First peak MSU [hours]", "First peak hour(s)",
            "Second distinct MSU [hours]", "Second peak hour(s)", "Rankable hours",
            "Expected period hours" if mode == BMC else "Expected month hours", "Inactive hours",
            "Excluded hours", "Unknown activity hours", "Missing capacity hours", "Outside model hours"]


def fields(row):
    def peak(i):
        if len(row["levels"]) <= i:
            return [None, None]
        value, hours = row["levels"][i]
        return [f"{value} [{len(hours)}]", ", ".join(hour.replace("T", " ", 1) for hour in hours)]

    counts = row["counts"]
    return [row["cpc"], row["family"], "Family total" if row["version"] is None else "Version", row["version"],
            *peak(0), *peak(1), row["rankable"], row["expected"], counts["inactive"], counts["excluded"],
            counts["unknown_activity"], counts["missing_capacity"], row["outside_model"]]


def csv_line(values):
    stream = StringIO(newline="")
    # Do not let an operator-supplied CPC, version or family label become a formula.
    safe = ["'" + value if isinstance(value, str) and
            re.match(r"^[\s\ufeff]*[=+@-]|^[\t\r\n]", value)
            else value for value in values]
    csv.writer(stream, quoting=csv.QUOTE_ALL).writerow(safe)
    return stream.getvalue()


def csv_header(mode):
    key = "Usage month" if mode == BMC else "Site-local calendar usage month"
    return csv_line([key, "Clock basis", "Basis", *table_headers(mode), "Usage period basis",
                     "Period start (inclusive)", "Period end (exclusive)", "Billing month", "Configured family versions (JSON)"])


def csv_row(report, month, row, cells, *, gross_before_reductions):
    period = "BMC/SCRT usage period (site local)" if month["usage_period"] == BMC else "Calendar month (site local)"
    basis = "Modeled MVM; MSU only; family and versions are not additive"
    if gross_before_reductions:
        basis += "; gross before imported reductions"
    products = month.get("families", report["configuration"]["families"])[row["family"]]
    return csv_line([month["usage"], report["clock_basis"], basis, *cells,
                     period, month["period_start"], month["period_end_exclusive"], month["billing"],
                     json.dumps(products, ensure_ascii=False, separators=(",", ":"))])


def csv_bytes(report, *, gross_before_reductions=False):
    """All effective modeled rows. The dashboard filters these exact records."""
    config = report["configuration"]
    lines = [csv_header(config["usage_period"])]
    for month in report["months"]:
        for row in month["rows"]:
            lines.append(csv_row(report, month, row, fields(row), gross_before_reductions=gross_before_reductions))
    return "".join(lines).encode("utf-8-sig")


def preview(report, *, gross_before_reductions=False):
    """Use the archive's row projection in the summary, without copying hour evidence."""
    config = report["configuration"]
    mode = config["usage_period"]
    months = []
    for month in report["months"]:
        rows = []
        for row in month["rows"]:
            cells = fields(row)
            rows.append(dict(**{key: value for key, value in row.items() if key != "hours"},
                             cells=cells, csv=csv_row(report, month, row, cells,
                                                      gross_before_reductions=gross_before_reductions)))
        months.append(dict(month, rows=rows))
    return dict(report, months=months, table_headers=table_headers(mode), csv_header=csv_header(mode),
                gross_before_reductions=gross_before_reductions)


def withhold_period_prices(result, model):
    """A standalone tariff is not a valid price for a report period with modeled MVM."""
    scope = Scope(model)
    if not scope.versions:
        return
    policy = scope.policy
    observed = defaultdict(set)
    for hour in result["hours"]:
        observed[hour["cpc"]].add(policy.key(hour["hour"]))
    for row in [*result["peaks"], *result.get("group_peaks", ())]:
        cpcs = row["cpcs"] if "cpcs" in row else [row["cpc"]]
        if not any(scope.includes(cpc, month, row["product"]) for cpc in cpcs for month in observed[cpc]):
            continue
        if "estimated_period_peak_charge" in row:
            row["mvm_price_withheld"] = True
            for key in ("estimated_period_peak_charge", "cost_delta_if_peak_increases_one_msu",
                        "savings_if_peak_decreases_one_msu"):
                if key in row:
                    row[key] = None
