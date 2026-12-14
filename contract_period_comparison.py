"""Group two explicitly declared billing terms of the same contract by ordinal month."""
import csv
from decimal import Decimal, localcontext
from io import StringIO
import json

from contract import evaluate_bytes, literal_cell, month_key

SCHEMA = "workbench-contract-period-comparison-v1"
INPUT_FIELDS = ("schema", "contract_scope", "reference_label", "comparison_label", "comparison_contract")
SIDE_FIELDS = ("billing_month", "currency", "budget", "charge", "variance", "charge_source",
               "budget_event_effective_billing_month", "budget_event_label", "cumulative_budget",
               "cumulative_charge", "cumulative_variance", "cumulative_charge_source",
               "cumulative_missing_billing_months")
DELTAS = ("budget", "charge", "variance", "cumulative_budget", "cumulative_charge", "cumulative_variance")
CSV_FIELDS = ("ordinal_month", "contract_scope", "solution", "reference_label", "comparison_label", "delta_status",
              *(f"{side}_{field}" for side in ("reference", "comparison") for field in SIDE_FIELDS),
              *(f"delta_{field}" for field in DELTAS))


def _text(value, label):
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise ValueError(f"contract period comparison requires a trimmed, nonempty {label}")
    return value


def read_request(data):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate contract period comparison JSON key")
        return result

    request = json.loads(data, object_pairs_hook=unique)
    if not isinstance(request, dict) or set(request) != set(INPUT_FIELDS) or request["schema"] != SCHEMA:
        raise ValueError(f"contract period comparison requires {SCHEMA} with " + ", ".join(INPUT_FIELDS[1:]))
    for label in ("contract_scope", "reference_label", "comparison_label"):
        _text(request[label], label)
    if request["reference_label"].casefold() == request["comparison_label"].casefold():
        raise ValueError("contract period comparison requires distinct labels")
    if not isinstance(request["comparison_contract"], dict):
        raise ValueError("comparison_contract must contain a normal contract configuration")
    return request


def _delta(before, after):
    if before is None or after is None:
        return None
    # The terms were individually validated. Their opposite decimal extremes
    # can need more room than either individual ledger.
    high = max(0, before.adjusted(), after.adjusted())
    low = min(0, before.as_tuple().exponent, after.as_tuple().exponent)
    with localcontext() as context:
        context.prec = max(context.prec, high - low + 3)
        return after - before


def _month(row, currency):
    return dict(billing_month=row["month"], currency=currency, budget=row["budget"], charge=row["charge"],
                variance=row["variance"], charge_source=row["status"],
                budget_event_effective_billing_month=row.get("budget_event_effective_billing_month"),
                budget_event_label=row.get("budget_event_label"), cumulative_budget=row["cumulative_budget"],
                cumulative_charge=row["cumulative_charge"], cumulative_variance=row["cumulative_variance"],
                cumulative_charge_source=row["cumulative_charge_status"],
                cumulative_missing_billing_months=row["cumulative_missing_billing_months"])


def evaluate(reference, request, budget_bytes, provenance):
    config = json.dumps(request["comparison_contract"],allow_nan=False).encode("utf-8")
    comparison, _ = evaluate_bytes(config, budget_bytes, period_comparison=True)
    if reference["solution"] != comparison["solution"]:
        raise ValueError("contract period comparison requires the same Production or DevTest solution")
    start = [book["months"][0]["month"] for book in (reference, comparison)]
    end = [book["months"][-1]["month"] for book in (reference, comparison)]
    if max(map(month_key, start)) <= min(map(month_key, end)):
        raise ValueError("contract period comparison requires non-overlapping billing terms")
    currencies = [_text(book["currency"], "currency") for book in (reference, comparison)]
    comparable = currencies[0] == currencies[1]
    keys = ("contract_sha256", "budget_sha256", "contract_period_comparison_sha256", "contract_comparison_budget_sha256")
    rows = []
    for index, (left, right) in enumerate(zip(reference["months"], comparison["months"]), 1):
        a, b = _month(left, currencies[0]), _month(right, currencies[1])
        delta = ({key:_delta(a[key], b[key]) for key in DELTAS} if comparable else dict.fromkeys(DELTAS))
        rows.append(dict(ordinal_month=index, reference=a, comparison=b, delta=delta,
                         delta_status="currency_mismatch" if not comparable else
                         "complete" if all(val is not None for val in delta.values()) else "partial"))
    return dict(schema=SCHEMA, contract_scope=request["contract_scope"], solution=reference["solution"],
                reference=dict(label=request["reference_label"], currency=currencies[0], start_billing_month=start[0],
                               end_billing_month=end[0]),
                comparison=dict(label=request["comparison_label"], currency=currencies[1], start_billing_month=start[1],
                                end_billing_month=end[1]),
                delta_currency=currencies[0] if comparable else None,
                source_digests={key:provenance[key] for key in keys}, months=rows)


def fixed(value):
    return format(value, "f") if isinstance(value, Decimal) else value


def json_bytes(report):
    return (json.dumps(report, default=fixed, indent=2) + "\n").encode("utf-8")


def csv_bytes(report):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(CSV_FIELDS)
    context = (literal_cell(report["contract_scope"]), report["solution"],
               literal_cell(report["reference"]["label"]), literal_cell(report["comparison"]["label"]))
    for row in report["months"]:
        cells = []
        for side in ("reference", "comparison"):
            values = row[side]
            for key in SIDE_FIELDS:
                value = values[key]
                if key == "cumulative_missing_billing_months":
                    value = " ".join(value)
                elif key in ("currency", "budget_event_label"):
                    value = literal_cell(value)
                cells.append(fixed(value))
        writer.writerow((row["ordinal_month"], *context, row["delta_status"], *cells,
                         *(fixed(row["delta"][key]) for key in DELTAS)))
    return stream.getvalue().encode("utf-8-sig")
