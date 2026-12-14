"""Produce a local billing-month budget report and an illustrative annual consumption projection."""
import argparse
import csv
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from io import StringIO
from pathlib import Path

from analyze import amount


def month_key(value):
    d = date.fromisoformat(value+"-01")
    return d.year*12+d.month-1


def budget_events(config, first):
    """Return normalized monthly replacements indexed by contractual billing month."""
    raw = config.get("budget_change_events", [])
    if not isinstance(raw, list):
        raise ValueError("budget_change_events must be a list")
    by_month = {}
    required = {"effective_billing_month", "monthly_budget"}
    for event in raw:
        if not isinstance(event, dict) or event.keys() not in (required, required | {"label"}):
            raise ValueError("each budget change event requires effective_billing_month and monthly_budget, with optional label")
        month = event["effective_billing_month"]
        try:
            if not isinstance(month, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
                raise ValueError
            key = month_key(month)
        except ValueError as exc:
            raise ValueError("budget event effective_billing_month must be a valid YYYY-MM billing month") from exc
        if not first <= key < first+12:
            raise ValueError(f"budget event {month} is outside the contract billing term")
        if key in by_month:
            raise ValueError(f"duplicate budget event for billing month {month}")
        value = event["monthly_budget"]
        try:
            if type(value) not in (int, str) or (isinstance(value, str) and not value.strip()):
                raise ValueError
            value = amount(value)
        except (ValueError, InvalidOperation) as exc:
            raise ValueError(f"budget event {month}: monthly_budget must be a nonnegative decimal string or integer") from exc
        normalized = dict(effective_billing_month=month, monthly_budget=value)
        if "label" in event:
            label = event["label"]
            if not isinstance(label, str) or not label or label != label.strip():
                raise ValueError(f"budget event {month}: label must be nonempty and trimmed")
            normalized["label"] = label
        by_month[key] = normalized
    return dict(sorted(by_month.items()))


def signed_charge(value):
    charge = Decimal(value)
    if not charge.is_finite():
        raise ValueError("contract charges must be finite decimals")
    return charge if charge else charge.copy_abs()


def billing_inputs(months, first, *, period_comparison=False):
    if len(months)!=12:
        raise ValueError("supply 12 consecutive billing-month rows")
    rows, observations = [], []
    parse_charge = signed_charge if period_comparison else amount
    for i,row in enumerate(months):
        if month_key(row["billing_month"])!=first+i:
            raise ValueError("month gaps, duplicates or unexpected order")
        budget = amount(row["budget"])
        used=row.get("consumed_msu", "").strip()
        if used:
            if len(observations)!=i:
                raise ValueError("actual consumption must be a consecutive prefix")
            observations.append(amount(used))
        actual=row.get("actual_charge", "").strip()
        projected=row.get("projected_charge", "").strip()
        if actual and projected:
            raise ValueError("supply either actual or projected charge for a month")
        rows.append((row["billing_month"], budget, parse_charge(actual) if actual else None,
                     parse_charge(projected) if projected else None))
    return rows, observations


def billing_ledger(rows, first, events):
    baseline_total = budget_total = spent_total = Decimal(0)
    active = None
    table = []
    projected_to_date = False
    missing_months = []
    for index, (month, original_budget, actual_charge, projected_charge) in enumerate(rows):
        active = events.get(first+index, active)
        budget = original_budget if active is None else active["monthly_budget"]
        budget_total += budget
        cost = actual_charge if actual_charge is not None else projected_charge
        if cost is None:
            missing_months.append(month)
        else:
            spent_total += cost
        projected_to_date |= projected_charge is not None
        cumulative_charge = None if missing_months else spent_total
        row = dict(month=month,budget=budget,charge=cost,
                   status="actual" if actual_charge is not None else "projected" if projected_charge is not None else "unknown",
                   variance=None if cost is None else cost-budget,
                   actual_charge=actual_charge, projected_charge=projected_charge,
                   cumulative_budget=budget_total, cumulative_charge=cumulative_charge,
                   cumulative_variance=None if cumulative_charge is None else cumulative_charge-budget_total,
                   cumulative_charge_status="unknown" if missing_months else "projected" if projected_to_date else "actual",
                   cumulative_missing_billing_months=list(missing_months))
        if events:
            baseline_total += original_budget
            row.update(baseline_budget=original_budget, budget_change=budget-original_budget,
                       cumulative_baseline_budget=baseline_total,
                       baseline_variance=None if cost is None else cost-original_budget,
                       cumulative_baseline_variance=None if cumulative_charge is None else cumulative_charge-baseline_total,
                       budget_event_effective_billing_month=None if active is None else active["effective_billing_month"],
                       budget_event_label=None if active is None else active.get("label"))
        table.append(row)
    return table, baseline_total, budget_total, spent_total, None if missing_months else spent_total-budget_total


def exact_ledger_precision(rows, events):
    # Preserve minor units in ledger arithmetic even alongside a large replacement.
    values = [value for row in rows for value in row[1:] if value is not None]
    values.extend(event["monthly_budget"] for event in events.values())
    first = min(value.as_tuple().exponent for value in values)
    last = max((value.adjusted() for value in values if value), default=0)
    precision = last - min(0, first) + 3  # Include carry over 12 billing months.
    if precision > 1000 or any(abs(value.as_tuple().exponent) > 1000 for value in values):
        raise ValueError("billing amounts exceed the supported exact budget variance range")
    return precision


def forecast_reduction(table, budget):
    """Keep every actual fixed and test the aggregate of supplied projections."""
    missing = table[-1]["cumulative_missing_billing_months"]
    if missing:
        return dict(status="incomplete", missing_months=missing)
    projected = [row for row in table if row["status"] == "projected"]
    if any(row["charge"] < 0 for row in projected):
        return dict(status="projected_credit")
    actual = sum((row["charge"] for row in table if row["status"] == "actual"), Decimal(0))
    remaining = budget - actual
    total = sum((row["charge"] for row in projected), Decimal(0))
    result = dict(actual_total=actual, remaining_budget=remaining, forecast_total=total,
                  forecast_months=[row["month"] for row in projected])
    if remaining < 0:
        return dict(result, status="actuals_over_budget")
    reduction = max(Decimal(0), total - remaining)
    percent = None
    if total:
        # Round upward once to a hundredth of a percent, even just above a step.
        steps, remainder = divmod(reduction * 10000, total)
        percent = (steps + bool(remainder)) / 100
    return dict(result, status="reduction_required" if reduction else "within_budget",
                required_reduction=reduction, reduction_percent_rounded_up=percent)


def forecast(config, months, *, allow_cost_forecast=False, period_comparison=False):
    if not isinstance(config, dict) or not config.get("currency") or config.get("solution") not in ("Production","DevTest"):
        raise ValueError("currency and Production/DevTest solution are required")
    if "cost_table_forecast" in config and not allow_cost_forecast:
        raise ValueError("cost_table_forecast requires captured usage evidence from the full Workbench analysis")
    if "budget_input_sha256" in config:
        raise ValueError("a bound contract replay configuration must be evaluated with its original billing CSV")
    first = month_key(config["first_billing_month"])
    if ("entitlement" in config)!=("overage_rate" in config):
        raise ValueError("provide entitlement and overage_rate together")
    events = budget_events(config, first)
    rows, observations = billing_inputs(months, first, period_comparison=period_comparison)
    with localcontext() as context:
        context.prec = max(context.prec, exact_ledger_precision(rows, events) + 4)
        table, baseline_total, budget_total, spent_total, variance = billing_ledger(rows,first,events)
        budget_change = budget_total-baseline_total if events else None
        reduction = forecast_reduction(table, budget_total)
    result=dict(currency=config["currency"],solution=config["solution"],months=table,
                budget=budget_total,known_charge_total=spent_total,
                contract_variance=variance, forecast_reduction=reduction,
                observed_consumption_months=len(observations),estimated_annual_consumption=None,
                projected_overage_charge=None)
    if events:
        result.update(budget_change_events=list(events.values()), baseline_budget=baseline_total, budget_change=budget_change)

    if len(observations)>=3:
        avg=sum(observations)/len(observations)
        scale=amount(config.get("future_consumption_percent",100))/100
        base=sum(observations)+avg*(12-len(observations))
        after=sum(observations)+avg*(12-len(observations))*scale
        result.update(baseline_annual_consumption=base,estimated_annual_consumption=after)
        if config["solution"]=="Production" and "entitlement" in config and "overage_rate" in config:
            limit=amount(config["entitlement"])
            rate=amount(config["overage_rate"])
            cost=max(Decimal(0),after-limit)*rate
            result.update(estimated_excess_consumption=max(Decimal(0),after-limit),
                          projected_overage_charge=cost,change_in_overage_charge=cost-max(Decimal(0),base-limit)*rate)
    return result


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key in contract budget configuration")
    return result


def load_configuration(source, *, strict_product_changes=False, strict_product_shares=False):
    config = json.loads(source)
    if not isinstance(config, dict):
        raise ValueError("contract configuration must be a JSON object")
    if "cost_table_forecast" in config:
        def strict_keys(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                raise ValueError("duplicate JSON key in contract cost-table forecast configuration")
            return result
        config = json.loads(source, object_pairs_hook=strict_keys)
    elif strict_product_changes or strict_product_shares:
        def strict_keys(pairs):
            result = dict(pairs)
            if len(result) != len(pairs):
                purpose = "shares" if strict_product_shares else "changes"
                raise ValueError(f"duplicate JSON key in contract product cost {purpose} configuration")
            return result
        config = json.loads(source, object_pairs_hook=strict_keys)
    elif {"budget_change_events", "budget_input_sha256"}.intersection(config):
        config = json.loads(source, object_pairs_hook=unique_keys)
    return config


def evaluate(config_path, csv_path, *, source_digests=None, verify_sources=False, allow_cost_forecast=False, period_comparison=False):
    """Evaluate the priced contract and optionally return a replayable configuration."""
    return evaluate_bytes(Path(config_path).read_bytes(), Path(csv_path).read_bytes(), source_digests=source_digests,
                          verify_sources=verify_sources, allow_cost_forecast=allow_cost_forecast,
                          period_comparison=period_comparison)


def evaluate_bytes(source, raw, *, source_digests=None, verify_sources=False, allow_cost_forecast=False, period_comparison=False):
    if verify_sources and (source_digests["budget_sha256"] != sha256(raw).hexdigest()
                           or source_digests["contract_sha256"] != sha256(source).hexdigest()):
        raise ValueError("contract configuration or billing CSV changed while building the report")
    config = load_configuration(source)
    bound = "budget_input_sha256" in config
    digest = sha256(raw).hexdigest() if bound or "budget_change_events" in config else None
    if bound and config.pop("budget_input_sha256") != digest:
        raise ValueError("contract replay requires the original billing CSV (SHA-256 mismatch)")
    with StringIO(raw.decode("utf-8-sig"),newline="") as stream:
        reader=csv.DictReader(stream)
        required = {"billing_month","budget","actual_charge","projected_charge","consumed_msu"}
        headers = reader.fieldnames or []
        if not required.issubset(headers) or len(set(headers)) != len(headers):
            raise ValueError("invalid billing-month schema")
        months = []
        for row in reader:
            if None in row or any(row[key] is None for key in required):
                raise ValueError(f"billing-month CSV line {reader.line_num}: incomplete or ambiguous row")
            months.append(row)
    result = forecast(config,months,allow_cost_forecast=allow_cost_forecast, period_comparison=period_comparison)
    replay = None
    if "budget_change_events" in result:
        if source_digests is not None and (source_digests["budget_sha256"] != digest
                or source_digests["contract_sha256"] != sha256(source).hexdigest()):
            raise ValueError("contract configuration or billing CSV changed while building the report")
        fields = ("currency", "solution", "first_billing_month", "entitlement", "overage_rate", "future_consumption_percent")
        recipe = {key: config[key] for key in fields if key in config}
        recipe.update(budget_change_events=result["budget_change_events"],budget_input_sha256=digest)
        result["budget_input_sha256"] = digest
        replay = (json.dumps(recipe, default=str, allow_nan=False, indent=2) + "\n").encode("utf-8")
    elif bound:
        raise ValueError("a bound contract replay configuration requires at least one budget change event")
    return result, replay


def report(config_path,csv_path):
    return evaluate(config_path,csv_path)[0]


VARIANCE_FIELDS = (
    "billing_month", "currency", "budget", "actual_charge", "projected_charge", "charge", "charge_status",
    "variance_to_budget", "cumulative_budget", "cumulative_charge", "cumulative_variance",
    "cumulative_charge_status", "cumulative_missing_billing_months",
)


EVENT_FIELDS = ("baseline_budget", "budget_change", "cumulative_baseline_budget",
                "baseline_variance", "cumulative_baseline_variance",
                "budget_event_effective_billing_month", "budget_event_label")


def literal_cell(value):
    if value is None:
        return None
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value  # Operator-supplied text is not a spreadsheet expression.
    return value


def variance_csv(report):
    """Exact billing-month values. Unknown amounts are empty, never synthetic zeros."""
    output = StringIO(newline="")
    writer = csv.writer(output)
    currency = literal_cell(report["currency"])
    events = EVENT_FIELDS if report.get("budget_change_events") else ()
    writer.writerow((*VARIANCE_FIELDS, *events))
    for row in report["months"]:
        before = (*[row[key] for key in events[:-1]], literal_cell(row[events[-1]])) if events else ()
        writer.writerow((row["month"], currency, row["budget"], row["actual_charge"], row["projected_charge"],
                         row["charge"], row["status"], row["variance"], row["cumulative_budget"], row["cumulative_charge"],
                         row["cumulative_variance"], row["cumulative_charge_status"],
                         " ".join(row["cumulative_missing_billing_months"]), *before))
    return output.getvalue().encode("utf-8-sig")


def html(report, *, back=False, replay=None, product_costs=None, cpc_summary_link=False, product_costs_to_date=None,
         period_comparison_link=False, cost_forecast_panel="", product_changes=None, product_shares=None):
    from contract_view import render
    product_panel = ""
    if product_costs is not None:
        from contract_products import cost_to_date, cost_to_date_csv, csv_bytes
        from contract_products_view import render as render_products, render_to_date
        if product_costs_to_date is None:
            product_costs_to_date = cost_to_date(product_costs)
        product_panel = (render_products(product_costs, csv_bytes(product_costs))
                         + render_to_date(product_costs_to_date, cost_to_date_csv(product_costs_to_date)))
    product_changes_panel = ""
    if product_changes is not None:
        from contract_product_changes_view import render as render_changes
        product_changes_panel = render_changes(product_changes)
    product_shares_panel = ""
    if product_shares is not None:
        from contract_product_shares_view import render as render_shares
        product_shares_panel = render_shares(product_shares)
    return render(report, variance_csv(report), back=back, replay=replay, product_panel=product_panel, cpc_summary_link=cpc_summary_link,
                  period_comparison_link=period_comparison_link, cost_forecast_panel=cost_forecast_panel,
                  product_changes_panel=product_changes_panel, product_shares_panel=product_shares_panel)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("config",type=Path)
    cli.add_argument("months",type=Path)
    cli.add_argument("--html",type=Path)
    cli.add_argument("--csv",type=Path,help="write the exact monthly and cumulative variance CSV")
    cli.add_argument("--replay-out",type=Path,help="save the contract change configuration bound to this billing CSV")
    cli.add_argument("--product-costs",type=Path,help="explicit product charge detail by contract billing month")
    cli.add_argument("--product-csv",type=Path,help="write reconciled product rows and billing-month controls")
    cli.add_argument("--product-to-date-csv",type=Path,help="write scoped cumulative product and control rows")
    cli.add_argument("--contract-product-history",type=Path,help="explicit comparable actual and projected product history CSV")
    cli.add_argument("--product-changes-csv",type=Path,help="write exact 1/3/12 billing-month product changes")
    cli.add_argument("--contract-product-shares",action="store_true",help="show actual and full-term product shares of the supplied contract controls")
    cli.add_argument("--product-shares-csv",type=Path,help="write the full Product Summary cost-share CSV")
    args=cli.parse_args()
    try:
        targets = [path.resolve() for path in (args.html,args.csv,args.replay_out,args.product_csv,args.product_to_date_csv,args.product_changes_csv,args.product_shares_csv) if path is not None]
        inputs = {path.resolve() for path in (args.config,args.months,args.product_costs,args.contract_product_history) if path is not None}
        if set(targets) & inputs or len(set(targets)) != len(targets):
            raise ValueError("output collides with input or another output")
        if args.product_csv is not None and args.product_costs is None:
            raise ValueError("--product-csv requires --product-costs")
        if args.product_to_date_csv is not None and args.product_costs is None:
            raise ValueError("--product-to-date-csv requires --product-costs")
        if args.product_shares_csv is not None and not args.contract_product_shares:
            raise ValueError("--product-shares-csv requires --contract-product-shares")
        if args.contract_product_shares and args.product_costs is None:
            raise ValueError("--contract-product-shares requires --product-costs")
        if args.product_changes_csv is not None and args.contract_product_history is None:
            raise ValueError("--product-changes-csv requires --contract-product-history")
        history_config = None
        if args.contract_product_history is not None or args.contract_product_shares:
            contract_config_bytes = args.config.read_bytes()
            parsed = load_configuration(contract_config_bytes,strict_product_changes=args.contract_product_history is not None,
                                        strict_product_shares=args.contract_product_shares)
            history_config = parsed if args.contract_product_history is not None else None
            r,replay=evaluate_bytes(contract_config_bytes,args.months.read_bytes())
        else:
            r,replay=evaluate(args.config,args.months)
        product_costs = product_costs_to_date = product_changes = product_shares = None
        submitted_details = None
        if args.product_costs is not None:
            import contract_products
            submitted_details = args.product_costs.read_bytes()
            product_costs = contract_products.reconcile(submitted_details,r)
            product_costs_to_date = contract_products.cost_to_date(product_costs)
        if args.contract_product_shares:
            import contract_product_shares as shares
            product_shares = shares.evaluate(product_costs,product_costs_to_date)
        if history_config is not None:
            import contract_product_changes
            product_changes = contract_product_changes.evaluate(args.contract_product_history.read_bytes(),history_config,r,
                itemized=product_costs,itemized_digest=None if submitted_details is None else sha256(submitted_details).hexdigest())
        if args.replay_out is not None and replay is None:
            raise ValueError("--replay-out requires at least one budget change event")
        if args.html:
            args.html.write_text(html(r,replay=replay,product_costs=product_costs,product_costs_to_date=product_costs_to_date,
                                      product_changes=product_changes,product_shares=product_shares),encoding="utf-8")
        if args.csv:
            args.csv.write_bytes(variance_csv(r))
        if args.replay_out:
            args.replay_out.write_bytes(replay)
        if args.product_csv:
            args.product_csv.write_bytes(contract_products.csv_bytes(product_costs))
        if args.product_to_date_csv:
            args.product_to_date_csv.write_bytes(contract_products.cost_to_date_csv(product_costs_to_date))
        if product_costs is not None:
            r["product_costs_to_date"] = json.loads(contract_products.json_bytes(product_costs_to_date))
            r["product_costs"] = json.loads(contract_products.json_bytes(product_costs))
        if product_changes is not None:
            if args.product_changes_csv is not None:
                args.product_changes_csv.write_bytes(contract_product_changes.csv_bytes(product_changes))
            r["product_cost_changes"] = json.loads(contract_product_changes.json_bytes(product_changes))
        if product_shares is not None:
            if args.product_shares_csv is not None:
                args.product_shares_csv.write_bytes(shares.csv_bytes(product_shares))
            r["product_cost_shares"] = json.loads(shares.json_bytes(product_shares))
        print(json.dumps(r,default=str,indent=2))
    except (ValueError,KeyError,ArithmeticError,OSError) as exc:
        cli.exit(2,f"error: {exc}\n")
