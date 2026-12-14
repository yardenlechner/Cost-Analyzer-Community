"""Reconcile operator-supplied product charges against a billing-month contract ledger."""
import csv
from decimal import Decimal, localcontext
from io import StringIO
import json
import re

from contract import literal_cell

INPUT_FIELDS = ("billing_month", "product", "currency", "charge_source", "amount")
SOURCES = ("actual", "projected")
CSV_FIELDS = (
    "row_kind", "billing_month", "currency", "control_source", "control_total", "itemization_source",
    "known_itemized_total", "unallocated_residual", "reconciliation_status", "supplied_product_count",
    "known_product_count", "unknown_product_count", "not_itemized_product_count",
    "product", "charge_source", "amount", "product_status",
)


def read_details(data, ledger):
    """Validate the explicit billing-month and source keys before totaling anything."""
    controls = {row["month"]: row for row in ledger["months"]}
    details = {}
    sources = {}
    products = set()
    with StringIO(data.decode("utf-8-sig"), newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        try:
            headers = reader.fieldnames or []
            if len(headers) != len(INPUT_FIELDS) or set(headers) != set(INPUT_FIELDS):
                raise ValueError("product costs CSV requires billing_month, product, currency, charge_source, amount")
            for row in reader:
                where = f"product costs CSV line {reader.line_num}"
                if None in row or any(row[key] is None for key in INPUT_FIELDS):
                    raise ValueError(f"{where}: incomplete or ambiguous row")
                month, product, currency, source, cell = (row[key] for key in INPUT_FIELDS)
                if month not in controls:
                    raise ValueError(f"{where}: billing_month is not in the contract billing term")
                if not product or product != product.strip() or not product.isprintable():
                    raise ValueError(f"{where}: product must be a nonempty, trimmed and printable identifier")
                if currency != ledger["currency"]:
                    raise ValueError(f"{where}: currency must match the contract currency exactly")
                if source not in SOURCES:
                    raise ValueError(f"{where}: charge_source must be actual or projected")
                expected = controls[month]["status"]
                if expected != "unknown" and source != expected:
                    raise ValueError(f"{where}: charge_source contradicts the {expected} control for {month}")
                if month in sources and sources[month] != source:
                    raise ValueError(f"{where}: cannot mix actual and projected product rows for {month}")
                fields = details.setdefault(month, {})
                if product in fields:
                    raise ValueError(f"{where}: duplicate product for billing month {month}")
                if cell and (len(cell) > 500 or not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", cell)):
                    raise ValueError(f"{where}: amount must be a signed plain decimal or blank for unknown")
                amount = Decimal(cell) if cell else None
                if amount is not None and not amount:
                    amount = amount.copy_abs()
                status = ("unknown_amount" if amount is None else "reported_zero" if not amount
                          else "reported_credit" if amount < 0 else "reported")
                fields[product] = dict(product=product, charge_source=source, amount=amount, status=status)
                sources[month] = source
                products.add(product)
        except csv.Error as exc:
            raise ValueError(f"product costs CSV line {reader.line_num}: malformed CSV") from exc
    return details, sources, sorted(products)


def totals(control, amounts, *, max_places=1000):
    """Keep each minor unit exactly, including when netting charges and credits."""
    values = [*amounts, *([control] if control is not None else [])]
    exponents = [value.as_tuple().exponent for value in values]
    adjusted = [value.adjusted() for value in values if value]
    low, high = min((0,*exponents)), max((0,*adjusted))
    places = high - low + len(str(len(values))) + 2  # Allow a carry over all components.
    if places > max_places or any(abs(exponent) > 1000 for exponent in exponents):
        raise ValueError("product cost reconciliation exceeds the supported exact decimal range")
    with localcontext() as context:
        context.prec = max(context.prec, places)
        subtotal = sum(amounts, Decimal(0))
        residual = control - subtotal if control is not None else None
    return subtotal if amounts else None, residual


def reconcile(data, ledger):
    currency = ledger["currency"]
    if not isinstance(currency, str) or not currency or currency != currency.strip() or not currency.isprintable():
        raise ValueError("product costs require one nonempty, trimmed contract currency code")
    details, sources, products = read_details(data, ledger)
    months = []
    for row in ledger["months"]:
        month, control = row["month"], row["charge"]
        lines = details.get(month, {})
        amounts = [entry["amount"] for entry in lines.values() if entry["amount"] is not None]
        unknown = len(lines) - len(amounts)
        subtotal, residual = totals(control, amounts)
        if control is None:
            status = "missing_control"
        elif not lines:
            status = "missing_itemization"
        elif residual < 0:
            status = "over_itemized"
        elif unknown:
            status = "unknown_components"
        elif residual > 0:
            status = "partial"
        else:
            status = "reconciled"
        months.append(dict(
            billing_month=month, control_source=row["status"], control_total=control,
            itemization_source=sources.get(month), known_itemized_total=subtotal, unallocated_residual=residual,
            reconciliation_status=status, supplied_product_count=len(lines), known_product_count=len(amounts),
            unknown_product_count=unknown, not_itemized_product_count=len(products)-len(lines),
            products=[lines.get(name, dict(product=name, charge_source=None, amount=None, status="not_itemized"))
                      for name in products]))
    return dict(currency=currency, solution=ledger["solution"], products=products, months=months)


def fixed_decimal(value):
    return format(value, "f") if isinstance(value, Decimal) else value


def json_bytes(report):
    return json.dumps(report, default=fixed_decimal, indent=2).encode("utf-8")


def csv_bytes(report):
    """Controls are written once per month, not repeated across product rows."""
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_FIELDS)
    currency = literal_cell(report["currency"])
    control_fields = CSV_FIELDS[3:13]
    for month in report["months"]:
        context = month["billing_month"], currency
        writer.writerow(("control", *context, *(fixed_decimal(month[key]) for key in control_fields), None, None, None, None))
        for row in month["products"]:
            writer.writerow(("product", *context, *((None,) * len(control_fields)), literal_cell(row["product"]),
                             row["charge_source"], fixed_decimal(row["amount"]), row["status"]))
    return output.getvalue().encode("utf-8-sig")


# Two independently valid monthly values can occupy opposite ends of the
# 1000-place monthly range. A 12-month prefix needs both ends and carry space.
PREFIX_MAX_PLACES = 2010
TO_DATE_SCOPES = ("actual", "projected", "combined")
TO_DATE_AMOUNT_FIELDS = (
    "amount_status", "known_subtotal", "complete_amount", "scope_month_count", "unclassified_month_count",
    "known_month_count", "unknown_month_count", "not_itemized_month_count",
)
TO_DATE_CONTROL_FIELDS = (
    "known_itemized_subtotal", "control_minus_known_itemized", "submitted_reconciliation_status",
    "reconciled_month_count",
)
TO_DATE_CSV_FIELDS = (
    "row_kind", "first_billing_month", "through_billing_month", "currency", "scope", "through_month_phase", "product",
    *TO_DATE_AMOUNT_FIELDS, *TO_DATE_CONTROL_FIELDS,
)


def _prefix_amount(amounts, unclassified, *, not_itemized=0):
    known = [value for value in amounts if value is not None]
    missing = len(amounts) - len(known)
    if not amounts and not unclassified:
        status = "not_applicable"
    elif not known:
        status = "unavailable"
    elif missing or unclassified:
        status = "partial"
    else:
        status = "complete"
    subtotal, _ = totals(None, known, max_places=PREFIX_MAX_PLACES)
    return dict(amount_status=status, known_subtotal=subtotal,
                complete_amount=subtotal if status == "complete" else None,
                scope_month_count=len(amounts), unclassified_month_count=unclassified,
                known_month_count=len(known), unknown_month_count=missing - not_itemized,
                not_itemized_month_count=not_itemized)


def cost_to_date(report):
    """Accumulate from the contract start with no assumed zero before first itemization."""
    months = report["months"]
    phases = [row["control_source"] if row["control_source"] in SOURCES else row["itemization_source"] for row in months]
    results = []
    for end, month in enumerate(months, 1):
        prefix = months[:end]
        prefix_phases = phases[:end]
        scopes = []
        for scope in TO_DATE_SCOPES:
            relevant = list(prefix) if scope == "combined" else [
                row for row, phase in zip(prefix, prefix_phases) if phase == scope]
            # An unknown phase could belong to either source. Combined includes that
            # month explicitly instead of treating it as an extra conditional month.
            ambiguity = prefix_phases.count(None)
            unclassified = 0 if scope == "combined" else ambiguity
            control = _prefix_amount([row["control_total"] for row in relevant], unclassified)
            control["unclassified_month_count"] = ambiguity
            itemized = [row["known_itemized_total"] for row in relevant if row["known_itemized_total"] is not None]
            subtotal, residual = totals(control["complete_amount"], itemized, max_places=PREFIX_MAX_PLACES)
            reconciled = sum(row["reconciliation_status"] == "reconciled" for row in relevant)
            if control["amount_status"] == "not_applicable":
                reconciliation = "not_applicable"
            elif len(relevant) == reconciled and not unclassified:
                reconciliation = "reconciled"
            elif not itemized:
                reconciliation = "unavailable"
            else:
                reconciliation = "partial"
            control.update(known_itemized_subtotal=subtotal, control_minus_known_itemized=residual,
                           submitted_reconciliation_status=reconciliation, reconciled_month_count=reconciled)

            products = []
            for index, name in enumerate(report["products"]):
                entries = [row["products"][index] for row in relevant]
                values = [entry["amount"] for entry in entries]
                absent = sum(entry["status"] == "not_itemized" for entry in entries)
                coverage = _prefix_amount(values, unclassified, not_itemized=absent)
                coverage["unclassified_month_count"] = ambiguity
                products.append(dict(product=name, **coverage))
            scopes.append(dict(scope=scope, control=control, products=products))
        results.append(dict(through_billing_month=month["billing_month"], billing_phase=phases[end - 1],
                            scopes=scopes))
    return dict(currency=report["currency"], solution=report["solution"], first_billing_month=months[0]["billing_month"],
                products=report["products"], months=results)


def cost_to_date_csv(report):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(TO_DATE_CSV_FIELDS)
    currency = literal_cell(report["currency"])
    for month in report["months"]:
        base = report["first_billing_month"], month["through_billing_month"], currency
        for scope in month["scopes"]:
            context = (*base, scope["scope"], month["billing_phase"])
            control = scope["control"]
            writer.writerow(("control", *context, None,
                             *(fixed_decimal(control[key]) for key in (*TO_DATE_AMOUNT_FIELDS, *TO_DATE_CONTROL_FIELDS))))
            for row in scope["products"]:
                writer.writerow(("product", *context, literal_cell(row["product"]),
                                 *(fixed_decimal(row[key]) for key in TO_DATE_AMOUNT_FIELDS),
                                 *((None,) * len(TO_DATE_CONTROL_FIELDS))))
    return output.getvalue().encode("utf-8-sig")
