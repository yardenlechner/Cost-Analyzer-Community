"""Compare explicitly supplied actual product charges at exact billing-month offsets."""
import csv
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
import re

from contract import month_key, literal_cell
from contract_products import INPUT_FIELDS as DETAIL_FIELDS, SOURCES, totals, PREFIX_MAX_PLACES
from tfp_production_plan import exact


SETTING = "product_cost_changes"
INPUT_FIELDS = (*DETAIL_FIELDS, "site_id", "contract_id", "cpc")
OFFSETS = (("MoM",1), ("QoQ",3), ("YoY",12))
BASIS = ("Compare the same site, contract ID, product, billed scope and currency at exact billing months 1, 3 and 12 "
         "months earlier. Both operands must be explicitly supplied actual product charges. No group totals, forecasts, "
         "CPC allocations, usage-month inference or invoice verification.")
PERCENT_BASIS = ("Percent change is (current minus prior) divided by the signed prior actual, times 100. "
                 "A negative prior credit reverses the rate sign relative to the currency change. With prior zero there "
                 "is no percentage. Recurring rates are displayed to four decimal places, half to even, with the exact ratio retained.")
NUMBER = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?", re.ASCII)
MONTH = re.compile(r"[0-9]{4}-[0-9]{2}", re.ASCII)


def clean_name(value):
    return isinstance(value,str) and bool(value) and len(value) <= 256 and value == value.strip() and value.isprintable()


def ordinal(value):
    if not isinstance(value,str) or not MONTH.fullmatch(value):
        raise ValueError("expected YYYY-MM billing month")
    return month_key(value)


def month_name(key):
    year, month = divmod(key, 12)
    return None if year < 1 else f"{year:04d}-{month+1:02d}"


def configuration(config, ledger):
    source = config.get(SETTING)
    if not isinstance(source,dict) or not {"site_id","contract_id"} <= source.keys() or (
            source.keys() - {"site_id","contract_id","default_billing_month","cpcs","usage_scopes"}):
        raise ValueError("contract product_cost_changes requires site_id and contract_id, with optional default_billing_month, cpcs and usage_scopes")
    site, contract = source["site_id"], source["contract_id"]
    currency = ledger["currency"]
    if not all(clean_name(x) for x in (site,contract,currency)):
        raise ValueError("product cost changes require one exact site ID, contract ID and currency")
    cpcs = source.get("cpcs", [])
    if not isinstance(cpcs,list) or not all(map(clean_name,cpcs)) or len(cpcs) != len(set(cpcs)):
        raise ValueError("product cost changes cpcs must list distinct nonempty billed CPC identifiers")
    months = {row["month"]: row["status"] for row in ledger["months"]}
    current = source.get("default_billing_month", ledger["months"][0]["month"])
    if not isinstance(current,str) or current not in months:
        raise ValueError("default_billing_month must be in the current contract billing term")
    return site, contract, currency, cpcs, months, current


def history(data, site, contract, currency, cpcs, months):
    items = {}
    last = max(ordinal(s) for s in months)
    with StringIO(data.decode("utf-8-sig"),newline="") as f:
        reader = csv.DictReader(f,strict=True)
        try:
            fields = reader.fieldnames or []
            if len(fields) != len(INPUT_FIELDS) or set(fields) != set(INPUT_FIELDS):
                raise ValueError("product charge history CSV requires " + ", ".join(INPUT_FIELDS))
            for row in reader:
                where = f"product charge history CSV line {reader.line_num}"
                if None in row or any(row[key] is None for key in INPUT_FIELDS):
                    raise ValueError(f"{where}: incomplete or ambiguous row")
                month, product, shown_currency, phase, cell, shown_site, shown_contract, cpc = (row[key] for key in INPUT_FIELDS)
                try:
                    key_month = ordinal(month)
                except ValueError as exc:
                    raise ValueError(f"{where}: invalid billing month") from exc
                if key_month > last:
                    raise ValueError(f"{where}: billing month is later than the current term")
                if (shown_site,shown_contract,shown_currency) != (site,contract,currency):
                    raise ValueError(f"{where}: site, contract ID and currency must match the declared scope exactly")
                if cpc and cpc not in cpcs:
                    raise ValueError(f"{where}: unknown billed CPC identifier {cpc!r}")
                if not clean_name(product):
                    raise ValueError(f"{where}: product must be a stable nonempty, trimmed and printable identifier")
                if phase not in SOURCES:
                    raise ValueError(f"{where}: charge_source must be actual or projected")
                if not cpc and months.get(month) in SOURCES and months[month] != phase:
                    raise ValueError(f"{where}: charge_source contradicts the {months[month]} contract control for {month}")
                if cell and (len(cell) > 500 or not NUMBER.fullmatch(cell)):
                    raise ValueError(f"{where}: amount must be a signed plain decimal or blank for unknown")
                key = cpc, product, month
                if key in items:
                    raise ValueError(f"{where}: duplicate scope, product and billing month")
                value = Decimal(cell) if cell else None
                items[key] = dict(charge_source=phase,amount=value.copy_abs() if value is not None and not value else value,
                                  origin="history_csv",history_line=reader.line_num,submitted_reconciliation_status=None)
        except csv.Error as exc:
            raise ValueError(f"product charge history CSV line {reader.line_num}: malformed CSV") from exc
    return items


def combine(items, itemized):
    if itemized is None:
        return
    for month in itemized["months"]:
        for row in month["products"]:
            if row["charge_source"] is None:
                continue
            key = "", row["product"], month["billing_month"]
            sent = dict(charge_source=row["charge_source"],amount=row["amount"],
                        origin="contract_product_costs_csv",history_line=None,
                        submitted_reconciliation_status=month["reconciliation_status"])
            explicit = items.get(key)
            if explicit is not None:
                if (explicit["charge_source"],explicit["amount"]) != (sent["charge_source"],sent["amount"]):
                    raise ValueError(f"conflicting history and contract product charge for {key[1]}/{key[2]}")
                sent.update(origin="both_submitted_csvs",history_line=explicit["history_line"])
            items[key] = sent


def endpoint(items, cpc, product, month):
    supplied = items.get((cpc,product,month))
    if supplied is None:
        return dict(billing_month=month,status="missing_product_month" if month else "before_supported_calendar",
                    charge_source=None,amount=None,origin=None,history_line=None,submitted_reconciliation_status=None)
    if supplied["charge_source"] != "actual":
        status = "projected_not_actual"
    elif supplied["amount"] is None:
        status = "unknown_actual"
    else:
        status = "actual_zero" if not supplied["amount"] else "actual_credit" if supplied["amount"] < 0 else "actual"
    return dict(billing_month=month,status=status,**supplied)


def as_rate(value):
    canonical = exact(value)
    if "/" not in canonical:
        return canonical, "exact"
    denominator = value.denominator
    whole, rem = divmod(abs(value.numerator)*10000,denominator)
    if rem*2 > denominator or rem*2 == denominator and whole % 2:
        whole += 1
    absolute = f"{whole//10000}.{whole%10000:04d}"
    return ("-" if value < 0 else "") + absolute, "rounded_to_4_places"


def comparison(items,cpc,product,current,months,window):
    previous = endpoint(items,cpc,product,month_name(ordinal(current["billing_month"])-months))
    row = dict(window=window,offset_months=months,cpc=cpc or None,product=product,current=current,prior=previous,
               currency_change=None,percentage_change=None,percentage_change_exact=None,percentage_precision=None)
    if current["charge_source"] != "actual" or current["amount"] is None:
        row.update(comparison_status="current_actual_unavailable",percentage_status="actual_pair_unavailable")
    elif previous["charge_source"] != "actual" or previous["amount"] is None:
        row.update(comparison_status="prior_actual_unavailable",percentage_status="actual_pair_unavailable")
    else:
        prior = Fraction(previous["amount"])
        change = Fraction(current["amount"])-prior
        row.update(currency_change=exact(change),comparison_status="compared",
                   percentage_status="zero_prior" if not prior else "credit_prior" if prior < 0 else "available")
        if prior:
            percentage = change*100/prior
            shown, precision = as_rate(percentage)
            row.update(percentage_change=shown,percentage_change_exact=str(percentage),percentage_precision=precision)
    return row


def cpc_comparisons(items, cpcs, months):
    """Compare independent billing scopes once per product/month, before expanding offsets."""
    if not cpcs:
        return {}
    grouped = {month: {} for month in months}
    for cpc, product, month in items:
        if month in grouped:
            grouped[month].setdefault(product, {})[cpc] = endpoint(items, cpc, product, month)

    def actual(entry):
        return entry["amount"] if entry["charge_source"] == "actual" else None

    result = {}
    for month, products in grouped.items():
        rows = []
        for product, entries in sorted(products.items()):
            billed = entries.pop("", None)
            amount = actual(billed) if billed else None
            known = [value for entry in entries.values() if (value := actual(entry)) is not None]
            # Each independently valid input can have up to 500 characters, at opposite scales.
            subtotal, gap = totals(amount, known, max_places=PREFIX_MAX_PLACES)
            rows.append(dict(product=product, billed_actual=amount, billed_status=billed["status"] if billed
                             else "missing_product_month", supplied_cpcs=entries,
                             known_cpc_subtotal=subtotal, known_cpc_count=len(known),
                             difference=gap if len(known) == len(cpcs) else None))
        result[month] = rows
    return result


def evaluate(data,config,ledger,*,itemized=None,itemized_digest=None):
    site, contract, currency, cpcs, months, current = configuration(config,ledger)
    items = history(data,site,contract,currency,cpcs,months)
    combine(items,itemized)
    buckets = {cpc: set() for cpc in ("",*cpcs)}
    for cpc, product, _ in items:
        buckets[cpc].add(product)
    if not any(buckets.values()):
        raise ValueError("product cost changes need at least one submitted product charge or explicit unknown")
    scopes = [dict(cpc=cpc or None,products=sorted(names)) for cpc,names in buckets.items() if names]
    rows = []
    for month in months:
        for scope in scopes:
            cpc = scope["cpc"] or ""
            for product in scope["products"]:
                charge = endpoint(items,cpc,product,month)
                rows.extend(comparison(items,cpc,product,charge,n,window) for window,n in OFFSETS)
    return dict(schema="workbench-contract-product-cost-changes-v1",basis=BASIS,percentage_basis=PERCENT_BASIS,
                currency=currency,site_id=site,contract_id=contract,history_sha256=sha256(data).hexdigest(),
                product_costs_sha256=itemized_digest,billing_months=list(months),default_billing_month=current,
                scopes=scopes,rows=rows,configured_cpcs=cpcs,
                cpc_comparisons=cpc_comparisons(items,cpcs,months))


CONTEXT_FIELDS = ("site_id","contract_id","currency","history_sha256","product_costs_sha256")
ENDPOINT_FIELDS = ("billing_month","status","charge_source","amount","origin","history_line","submitted_reconciliation_status")
CHANGE_FIELDS = ("comparison_status","currency_change","percentage_status","percentage_change",
                 "percentage_change_exact","percentage_precision")
LABEL_FIELDS = (*CONTEXT_FIELDS,"cpc","product","window","offset_months")
CSV_FIELDS = (*LABEL_FIELDS,*(f"{period}_{key}" for period in ("current","prior") for key in ENDPOINT_FIELDS),*CHANGE_FIELDS)


def wire(value):
    return format(value,"f") if isinstance(value,Decimal) else value


def json_bytes(report):
    return (json.dumps(report,default=wire,indent=2,ensure_ascii=False) + "\n").encode("utf-8")


def csv_line(cells):
    f = StringIO(newline="")
    csv.writer(f).writerow(cells)
    return f.getvalue()


USAGE_FIELDS = ("usage_month", "status", "peak_msu", "cost_table", "tariff", "modeled_charge")
EFFECT_FIELDS = ("current_at_prior_tariff", "quantity_effect", "tariff_effect",
                 "prior_at_current_tariff", "tariff_first_tariff_effect", "tariff_first_quantity_effect")


def csv_fields(report):
    if "usage_period" not in report:
        return CSV_FIELDS
    return (*CSV_FIELDS, "usage_period", "explanation_status",
            *(f"{side}_basis_{key}" for side in ("prior", "current") for key in USAGE_FIELDS),
            "current_actual_minus_model", *EFFECT_FIELDS)


def csv_row(report,row):
    labels = [report[key] for key in CONTEXT_FIELDS] + [row[key] for key in LABEL_FIELDS[len(CONTEXT_FIELDS):]]
    extra = []
    if "usage_period" in report:
        change = row.get("explanation", {})
        extra.extend((report["usage_period"], change.get("status")))
        check = row.get("tariff_check", {})
        for basis in (change.get("prior", {}), check):
            extra.extend(literal_cell(wire(basis.get(key))) for key in USAGE_FIELDS)
        extra.append(check.get("actual_minus_model"))
        extra.extend(wire(change.get(key)) for key in EFFECT_FIELDS)
    return csv_line([*(literal_cell(value) if value is not None and isinstance(value,str) else value for value in labels),
                     *(wire(row[period][key]) for period in ("current","prior") for key in ENDPOINT_FIELDS),
                     *(row[key] for key in CHANGE_FIELDS), *extra])


def csv_bytes(report,rows=None):
    return (csv_line(csv_fields(report)) + "".join(csv_row(report,row) for row in
            (report["rows"] if rows is None else rows))).encode("utf-8-sig")


def explain(report, scopes, model, capacity, clock_conflicts, native_identities):
    """Check each mapped actual independently. Explain changes only when both actuals reconcile."""
    from contract_cost_table_forecast import basis_for_scope, billing_mapping, charge, native_scope_conflicts
    from cost_tables import catalog, DEFAULT, pricing_clear_status
    import monthly
    from hourly_msu import scope_native_conflict
    from usage_period import Policy

    selected = set()
    billed = {(s["cpc"], p) for s in report["scopes"] for p in s["products"]}
    if not isinstance(scopes, list) or not scopes:
        raise ValueError("usage_scopes must list billed CPC/product pairs")
    for scope in scopes:
        if (not isinstance(scope, dict) or scope.keys() != {"cpc", "product"}
                or not all(map(clean_name, scope.values()))):
            raise ValueError("each usage scope requires a named cpc and product")
        pair = scope["cpc"], scope["product"]
        if pair not in billed or pair in selected:
            raise ValueError("usage_scopes requires distinct billed CPC/product pairs")
        selected.add(pair)

    mapping = billing_mapping(model)
    tables, _ = catalog(model)
    policy = Policy(model)
    clocks = {(cpc, policy.key(hour.isoformat())) for cpc, hour in clock_conflicts}
    conflicts = native_scope_conflicts(native_identities)
    usage_rows = {(m["usage"], r["cpc"], r["product"]): (m.get("cost_table"), r)
                  for m in monthly.build(capacity, model, include_prices=True, include_pricing_evidence=True)
                  for r in m["rows"] if (r["cpc"], r["product"]) in selected}

    def match(endpoint, cpc, product):
        usage = mapping.get(endpoint["billing_month"])
        detail = dict(usage_month=usage)
        if usage is None:
            return dict(detail, status="billing_month_not_mapped")
        name, row = usage_rows.get((usage, cpc, product), (None, None))
        if row is None:
            return dict(detail, status="usage_month_or_scope_absent")
        if name == DEFAULT:
            return dict(detail, status="no_usage_effective_named_table")
        detail.update(cost_table=name)
        raw = model["evaluation_cost_tables"][name].get(product, {})
        if pricing_clear_status(raw):
            return dict(detail, status="tariff_cleared")
        if any(band.keys() != {"up_to","rate"} for band in raw.get("bands", ())):
            return dict(detail, status="invalid_tariff_band")
        table = tables[name]
        try:
            basis = basis_for_scope(dict(cpc=cpc, product=product), row, table,
                                    (cpc, usage) in clocks, (cpc, usage) in conflicts)
        except ValueError:
            return dict(detail, status="exact_decimal_tariff_required")
        if basis["basis_status"] != "eligible":
            return dict(detail, status=basis["basis_status"])
        if basis["eligible_activity"] != "active":
            return dict(detail, status="product_inactive")
        amount = charge(basis, table[product])
        return dict(detail, status="matched" if endpoint["amount"] == amount else "actual_charge_mismatch",
                    peak_msu=basis["peak_msu"], eligible_activity="active", tariff=basis["tariff_basis"],
                    modeled_charge=amount, actual_minus_model=exact(Fraction(endpoint["amount"]) - Fraction(amount)))

    report["usage_period"] = policy.mode
    for row in report["rows"]:
        cpc, product = row["cpc"], row["product"]
        if (cpc, product) not in selected or row["comparison_status"] == "current_actual_unavailable":
            continue
        if model.get("currency") != report["currency"]:
            row["tariff_check"] = dict(status="model_currency_mismatch")
            if row["comparison_status"] == "compared":
                row["explanation"] = row["tariff_check"]
            continue
        current = row["tariff_check"] = match(row["current"], cpc, product)
        if row["comparison_status"] != "compared":
            continue
        prior = match(row["prior"], cpc, product)
        change = row["explanation"] = dict(prior=prior, current=current, status="unreconciled")
        if prior["status"] != "matched" or current["status"] != "matched":
            continue
        if scope_native_conflict({"identities": native_identities}, cpc, model["cpcs"][cpc],
                                 {prior["usage_month"], current["usage_month"]}):
            change["status"] = "conflicting_native_identity"
            continue
        at_prior = charge(current, tables[prior["cost_table"]][product])
        at_current = charge(prior, tables[current["cost_table"]][product])
        before, after = Fraction(row["prior"]["amount"]), Fraction(row["current"]["amount"])
        # Keep the v1 status and original fields for consumers of the quantity-first split.
        change.update(status="quantity_first", current_at_prior_tariff=at_prior,
                      quantity_effect=exact(Fraction(at_prior) - before),
                      tariff_effect=exact(after - Fraction(at_prior)),
                      prior_at_current_tariff=at_current,
                      tariff_first_tariff_effect=exact(Fraction(at_current) - before),
                      tariff_first_quantity_effect=exact(after - Fraction(at_current)))
