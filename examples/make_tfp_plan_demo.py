"""Add a synthetic twelve-month Production series to the existing TFP usage fixture."""
import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_tfp_usage_demo import write_inputs as monthly_inputs


def plan_inputs(*, partial=False):
    months = [
        {"usage_month": key, "state": "observed", "consumed_msu": value}
        for key, value in zip(("2024-10", "2024-11", "2024-12"), ("0", "10.125", "20.875"))
    ]
    months.extend({"usage_month": f"2025-{i:02d}", "state": "forecast", "consumed_msu": "10"}
                  for i in range(1, 10))
    scale = {"2025-01": "150", "2025-02": "125.5"}
    if partial:
        months[3] = {"usage_month": "2025-01", "state": "observed", "source": "tfp-monthly"}
        del scale["2025-01"]
    scope = {"solution_id": "PRD", "usage_period": "bmc", "first_usage_month": "2024-10", "unit": "MSU"}
    return {**scope, "months": months, "scale_forecast_percent": scale,
            "annual_terms": {**scope, "end_usage_month_exclusive": "2025-10", "entitlement_msu": "125",
                             "pricing": {"currency": "USD", "overage_per_msu": "2.40"}}}


def write_inputs(directory, *, partial=False):
    binary, monthly, mapping = monthly_inputs(directory)
    model = json.loads(monthly.read_text(encoding="utf-8"))
    model["tfp_production_plan"] = plan_inputs(partial=partial)
    config = directory / "tfp-plan.json"
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return binary, config, mapping


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--partial", action="store_true", help="request a month with incomplete capture evidence")
    args = cli.parse_args()
    write_inputs(args.directory, partial=args.partial)
