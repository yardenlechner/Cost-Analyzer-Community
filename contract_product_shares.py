"""Compare supplied product totals with authoritative contract billing controls."""
from collections import Counter
import csv
from fractions import Fraction
from io import StringIO
from itertools import takewhile
import json

from contract import literal_cell
from contract_product_changes import as_rate
from contract_products import fixed_decimal


ACTUAL = "actual_to_selected"
TERM = "full_term_actual_plus_projected"
BASIS = ("Actual through the selected billing month requires an all-actual elapsed prefix. The full-term total includes "
         "only supplied actual charges and supplied projections. A percentage compares a complete product amount to the "
         "complete authoritative control for the same span and source scope. Unitemized residuals are never allocated.")
PERCENT_BASIS = ("Product amount divided by the signed contract control, times 100. Credits can give negative shares "
                 "or shares above 100%. A zero or incomplete denominator has no percentage. Recurring percentages "
                 "are displayed at four decimal places, half to even, and retained as exact fractions.")
SCOPE_FIELDS = ("scope", "first_billing_month", "through_billing_month", "scheduled_months")
CONTROL_FIELDS = ("control_status", "control_known_subtotal", "denominator_amount", "control_known_actual",
                  "control_known_projected", "actual_control_months", "projected_control_months", "missing_control_months",
                  "known_itemized_subtotal", "unallocated_residual", "monthly_reconciliation")
PRODUCT_FIELDS = ("product", "amount_status", "known_subtotal", "complete_amount", "known_actual", "known_projected",
                  "known_amount_months", "not_itemized_months", "unknown_amount_months", "outside_actual_scope_months",
                  "share_status", "share_percent", "share_exact", "share_precision")
CSV_FIELDS = ("row_kind", "currency", *SCOPE_FIELDS, *CONTROL_FIELDS, *PRODUCT_FIELDS)


def phases(month):
    return month["control_source"] if month["control_source"] in ("actual", "projected") else month["itemization_source"]


def coverage(record, strict):
    complete = record["complete_amount"] if strict else None
    known = record["known_subtotal"]
    status = "complete" if complete is not None else "partial" if known is not None else "unavailable"
    return status, known, complete


def control_evidence(months, mode, block, actual, projected):
    is_actual = mode == ACTUAL
    eligible = [m for m in months if not is_actual or phases(m) == "actual"]
    control = block["control"]
    strict = not is_actual or all(m["control_source"] == "actual" for m in months)
    status, known, complete = coverage(control, strict)
    for_kind = lambda kind: [m["billing_month"] for m in months if m["control_source"] == kind]
    return dict(control_status=status, control_known_subtotal=known, denominator_amount=complete,
                control_known_actual=actual["control"]["known_subtotal"],
                control_known_projected=None if is_actual else projected["control"]["known_subtotal"],
                actual_control_months=for_kind("actual"), projected_control_months=for_kind("projected"),
                missing_control_months=for_kind("unknown"),
                known_itemized_subtotal=control["known_itemized_subtotal"],
                unallocated_residual=control["control_minus_known_itemized"] if complete is not None else None,
                monthly_reconciliation=dict(sorted(Counter(m["reconciliation_status"] for m in eligible).items())))


def percentage(denominator, product):
    result = dict(share_percent=None, share_exact=None, share_precision=None)
    if denominator is None:
        return dict(result, share_status="incomplete_control")
    if not denominator:
        return dict(result, share_status="zero_control")
    if product is None:
        return dict(result, share_status="incomplete_product")
    exact_share = Fraction(product) * 100 / Fraction(denominator)
    shown, precision = as_rate(exact_share)
    return dict(share_status="calculated", share_percent=shown, share_exact=str(exact_share), share_precision=precision)


def product_evidence(months, index, mode, cumulative, actual, projected, denominator):
    outside, known_months, missing, unknown = [], [], [], []
    for month in months:
        stamp, row = month["billing_month"], month["products"][index]
        if mode == ACTUAL and phases(month) != "actual":
            outside.append(stamp)
        elif row["amount"] is not None:
            known_months.append(stamp)
        elif row["status"] == "not_itemized":
            missing.append(stamp)
        else:
            unknown.append(stamp)
    status, known, complete = coverage(cumulative, not outside)
    return dict(product=cumulative["product"], amount_status=status, known_subtotal=known, complete_amount=complete,
                known_actual=actual["known_subtotal"], known_projected=None if mode == ACTUAL else projected["known_subtotal"],
                known_amount_months=known_months, not_itemized_months=missing, unknown_amount_months=unknown,
                outside_actual_scope_months=outside, **percentage(denominator, complete))


def scope(months, prefix, mode):
    blocks = {part["scope"]: part for part in prefix["scopes"]}
    actual, projected = blocks["actual"], blocks["projected"]
    block = actual if mode == ACTUAL else blocks["combined"]
    denominator = control_evidence(months, mode, block, actual, projected)
    products = [product_evidence(months, index, mode, row, actual["products"][index], projected["products"][index],
                                 denominator["denominator_amount"]) for index, row in enumerate(block["products"])]
    return dict(scope=mode, first_billing_month=months[0]["billing_month"], through_billing_month=months[-1]["billing_month"],
                scheduled_months=len(months), control=denominator, products=products)


def evaluate(itemized, cumulative):
    monthly = itemized["months"]
    prefixes = cumulative["months"]
    initial_actual = list(takewhile(lambda row: row["control_source"] == "actual",monthly))
    default = (initial_actual or monthly[:1])[-1]["billing_month"]
    return dict(schema="workbench-contract-product-cost-shares-v1", currency=itemized["currency"],
                solution=itemized["solution"], basis=BASIS, percentage_basis=PERCENT_BASIS,
                products=itemized["products"], default_billing_month=default,
                actual=[scope(monthly[:i], prefix, ACTUAL) for i,prefix in enumerate(prefixes, 1)],
                full_term=scope(monthly, prefixes[-1], TERM))


def json_bytes(report):
    return (json.dumps(report,default=fixed_decimal,indent=2,ensure_ascii=False) + "\n").encode("utf-8")


def csv_line(cells):
    out = StringIO(newline="")
    csv.writer(out).writerow(cells)
    return out.getvalue()


def cell(value):
    if isinstance(value,list):
        return " ".join(value)
    if isinstance(value,dict):
        return json.dumps(value,ensure_ascii=False,separators=(",", ":"))
    return fixed_decimal(value)


def csv_row(currency, scope_row, product=None):
    product_values = [None] * len(PRODUCT_FIELDS) if product is None else [
        literal_cell(product[key]) if key == "product" else cell(product[key]) for key in PRODUCT_FIELDS]
    control_values = [cell(scope_row["control"][k]) for k in CONTROL_FIELDS] if product is None else [None] * len(CONTROL_FIELDS)
    return csv_line(["control" if product is None else "product",literal_cell(currency),
                     *(scope_row[k] for k in SCOPE_FIELDS),*control_values,*product_values])


def csv_bytes(report, *, through=None, products=None):
    scopes = report["actual"] if through is None else [r for r in report["actual"] if r["through_billing_month"] == through]
    if through is not None and not scopes:
        raise ValueError("product shares selection is outside the contract billing term")
    lines = [csv_line(CSV_FIELDS)]
    for entry in [*scopes,report["full_term"]]:
        lines.append(csv_row(report["currency"],entry))
        lines.extend(csv_row(report["currency"],entry,row) for row in entry["products"]
                     if products is None or row["product"] in products)
    return "".join(lines).encode("utf-8-sig")
