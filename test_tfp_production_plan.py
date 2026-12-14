"""Acceptance for annual Production planning through the normal Workbench report."""
import base64
from copy import deepcopy
import csv
from datetime import datetime, timedelta
from fractions import Fraction
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_tfp_plan_demo import plan_inputs, write_inputs
from test_product_export_browser import run_browser_page
from tfp_production_plan import evaluate
from tfp_production_plan_view import render_experiment
from tfp_usage import Configuration, build

ROOT = Path(__file__).resolve().parent


def report(directory, *, edit=lambda model: None, partial=False, prices=True, name="report"):
    capture, config, mapping = write_inputs(directory, partial=partial)
    model = json.loads(config.read_text())
    edit(model)
    config.write_text(json.dumps(model), encoding="utf-8")
    target = directory / f"{name}.zip"
    cli = [sys.executable, str(ROOT / "cost_analyzer.py"), str(capture), "--model", str(config),
           "--map", str(mapping), "--out", str(target)]
    if prices:
        cli.extend(("--show-prices", "--contract", str(ROOT / "examples" / "demo-contract.json"),
                    "--budget", str(ROOT / "examples" / "demo-budget.csv")))
    subprocess.run(cli, check=True, capture_output=True)
    return ZipFile(target)


def evaluation(archive):
    return json.loads(archive.read("tfp-production-plan.json"))


class TfpProductionPlanTests(unittest.TestCase):
    def test_cli_cross_year_no_op_modeled_change_and_legacy_artifacts(self):
        def no_op(model):
            model["tfp_production_plan"]["scale_forecast_percent"] = {"2025-01": "100"}

        def no_plan(model):
            del model["tfp_production_plan"]

        with TemporaryDirectory() as temp, report(Path(temp)) as changed, \
                report(Path(temp), edit=no_op, name="no-op") as unchanged, \
                report(Path(temp), edit=no_plan, name="old") as old:
            data = evaluation(changed)
            self.assertEqual((data["first_usage_month"], data["end_usage_month_exclusive"]), ("2024-10", "2025-10"))
            months = data["months"]
            self.assertEqual([r["usage_month"] for r in months],
                             ["2024-10","2024-11","2024-12"] + [f"2025-{n:02d}" for n in range(1,10)])
            self.assertEqual(months[0]["period_start"], "2024-10-02T00:00:00")
            self.assertEqual(months[-1]["period_end_exclusive"], "2025-10-02T00:00:00")
            self.assertEqual([m["baseline_msu"] for m in months], ["0", "10.125", "20.875"] + ["10"] * 9)
            self.assertEqual([m["modeled_msu"] for m in months], ["0", "10.125", "20.875", "15", "12.55"] + ["10"] * 7)
            self.assertEqual([m["state"] for m in months], ["observed"] * 3 + ["forecast"] * 9)
            annual = data["annual"]
            self.assertTrue(annual["complete"])
            self.assertEqual([annual[k] for k in ("baseline_msu", "modeled_msu", "change_msu")], ["121", "128.55", "7.55"])
            self.assertEqual([annual[k] for k in ("baseline_over_under_msu", "modeled_over_under_msu")], ["-4", "3.55"])
            self.assertEqual([annual[k] for k in ("baseline_overage_charge", "modeled_overage_charge", "change_in_overage_charge")],
                             ["0", "8.52", "8.52"])
            resets = data["forecast_resets"]
            self.assertEqual([r["usage_month"] for r in resets], [m["usage_month"] for m in months[3:]])
            self.assertEqual([(r["annual_msu"], r["annual_over_under_msu"], r["annual_overage_charge"])
                              for r in resets], [("123.55", "-1.45", "0"), ("126", "1", "2.4")]
                             + [("128.55", "3.55", "8.52")] * 7)
            annual_no_op = evaluation(unchanged)["annual"]
            self.assertEqual([annual_no_op[k] for k in ("baseline_msu", "modeled_msu", "change_msu", "change_in_overage_charge")],
                             ["121", "121", "0", "0"])
            cumulative = data['cumulative']
            self.assertEqual(cumulative['default_through_usage_month'], '2024-12')
            self.assertEqual(cumulative, evaluation(unchanged)['cumulative'])
            self.assertEqual(changed.read('tfp-production-cumulative.csv'), unchanged.read('tfp-production-cumulative.csv'))
            self.assertEqual(len(cumulative['rows']), 12)
            october, _, december, january = cumulative['rows'][:4]
            keys = ('observed_msu','allocated_entitlement_msu','observed_minus_entitlement_msu')
            self.assertEqual(tuple(october[k] for k in keys), ('0','10','-10'))
            self.assertEqual(tuple(december[k] for k in keys), ('31','31.25','-0.25'))
            self.assertEqual((december['period_start'],december['period_end_exclusive']),
                             ('2024-10-02T00:00:00','2025-01-02T00:00:00'))
            self.assertEqual(tuple(january[k] for k in keys), (None,'41.25',None))
            self.assertEqual((january['observed_months'],january['forecast_usage_months'],january['missing_usage_months']),
                             (3,['2025-01'],[]))
            self.assertEqual(january['period_end_exclusive'],'2025-02-02T00:00:00')
            cumulative_csv = list(csv.DictReader(StringIO(changed.read('tfp-production-cumulative.csv').decode('utf-8-sig'))))
            self.assertEqual(len(cumulative_csv),12)
            self.assertEqual({(r['solution_id'],r['kind'],r['unit'],r['usage_period']) for r in cumulative_csv},
                             {('PRD','Production','MSU','bmc')})
            for r,row in zip(cumulative_csv,cumulative['rows']):
                for name,item in row.items():
                    self.assertEqual(r[name], ' '.join(item) if isinstance(item,list) else '' if item is None else str(item))
            self.assertIn(b'href="tfp-production-plan.html"', changed.read("summary.html"))
            self.assertNotIn("tfp-production-plan.html", old.namelist())
            for member in ("contract.json", "contract-variance.csv", "contract.html", "tfp-monthly.json",
                           "tfp-monthly.html", "tfp-monthly.csv", "hourly-msu.json"):
                self.assertEqual(changed.read(member), old.read(member), member)
            monthly = json.loads(changed.read("tfp-monthly.json"))["months"]
            self.assertEqual([r["known_value"] for r in monthly[0]["rows"]], ["48","38","8"])
            page = changed.read("tfp-production-plan.html")
            b64 = re.search(rb"data:text/csv;charset=utf-8;base64,([A-Za-z0-9+/=]+)", page)[1]
            self.assertEqual(base64.b64decode(b64), changed.read("tfp-production-plan.csv"))
            embedded = re.search(rb'download="tfp-production-cumulative.csv" href="data:text/csv;charset=utf-8;base64,([A-Za-z0-9+/=]+)"',page)[1]
            self.assertEqual(base64.b64decode(embedded),changed.read('tfp-production-cumulative.csv'))

    def test_cumulative_custom_as_of_zero_and_missing_capture(self):
        def edit(model):
            plan = model['tfp_production_plan']
            plan['as_of_usage_month'] = '2025-02'
            plan['annual_terms']['monthly_entitlement_percent'] = ['0','0','25','25','0','50'] + ['0']*6
            plan['months'][4] = dict(usage_month='2025-02',state='observed',consumed_msu='7')
            plan['scale_forecast_percent'].pop('2025-02')
            # Even a forecast explicitly set to zero does not become an observation.
            plan['scale_forecast_percent']['2025-03'] = '0'

        with TemporaryDirectory() as temp, report(Path(temp),partial=True,edit=edit,prices=False) as archive:
            data = evaluation(archive)
            rows = data['cumulative']['rows']
            self.assertEqual(data['cumulative']['default_through_usage_month'],'2025-02')
            values = ('observed_msu','allocated_entitlement_msu','observed_minus_entitlement_msu')
            self.assertEqual(tuple(rows[0][k] for k in values),('0','0','0'))
            self.assertEqual(tuple(rows[2][k] for k in values),('31','31.25','-0.25'))
            self.assertEqual(tuple(rows[3][k] for k in values),(None,'62.5',None))
            self.assertEqual(tuple(rows[4][k] for k in values),(None,'62.5',None))
            self.assertEqual((rows[4]['observed_months'],rows[4]['missing_usage_months'],rows[4]['forecast_usage_months']),
                             (4,['2025-01'],[]))
            self.assertEqual((data['months'][5]['state'],data['months'][5]['modeled_msu']),('forecast','0'))
            self.assertEqual((rows[5]['forecast_usage_months'],rows[5]['missing_usage_months'],rows[5]['observed_msu']),
                             (['2025-03'],['2025-01'],None))
            self.assertIn(b'<option value="2025-02" selected>',archive.read('tfp-production-plan.html'))

    def test_forecast_zero_and_later_observation_do_not_complete_an_observed_prefix(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            config = Configuration(json.loads(path.read_text()))
        plan = plan_inputs()
        plan['months'][0].update(state='forecast',consumed_msu='8')
        plan['scale_forecast_percent']['2024-10'] = '0'
        plan['annual_terms']['entitlement_msu'] = '0'
        evaluation = evaluate(plan,config,{'months':[]})
        self.assertEqual(evaluation["remaining"], dict(observed_through=None, observed_msu=None,
                         remaining_entitlement_msu="0", remaining_months=12, later_observed_msu="31",
                         baseline_forecast_msu="98", modeled_forecast_msu="97.55"))
        cumulative = evaluation['cumulative']
        self.assertEqual(evaluation['months'][0]['modeled_msu'],'0')
        self.assertEqual(cumulative['default_through_usage_month'],'2024-12')
        october, _, december = cumulative['rows'][:3]
        for row in (october,december):
            self.assertEqual(row['allocated_entitlement_msu'],'0')
            self.assertEqual(row['forecast_usage_months'],['2024-10'])
            self.assertEqual(row['missing_usage_months'],[])
            self.assertIsNone(row['observed_msu'])
            self.assertIsNone(row['observed_minus_entitlement_msu'])
        self.assertEqual(december['observed_months'],2)

    def test_incomplete_capture_withholds_annual_total_and_cost(self):
        def explicit_gap(model):
            model["tfp_production_plan"]["months"][7] = {"usage_month": "2025-05", "state": "missing"}

        with TemporaryDirectory() as temp, report(Path(temp), partial=True, edit=explicit_gap) as archive:
            data = evaluation(archive)
            annual = data["annual"]
            self.assertEqual(annual["missing_usage_months"], ["2025-01", "2025-05"])
            self.assertEqual(data["months"][3]["source"], "tfp-monthly")
            self.assertFalse(annual["complete"])
            self.assertIsNone(annual["baseline_msu"])
            self.assertIsNone(annual["modeled_msu"])
            self.assertIsNone(annual["change_msu"])
            self.assertIsNone(annual["modeled_over_under_msu"])
            self.assertEqual(annual["entitlement_msu"], "125")
            self.assertEqual([data["months"][i]["allocated_entitlement_msu"] for i in (3, 7)], ["10", "10"])
            self.assertEqual((annual["known_baseline_msu"], annual["known_modeled_msu"]), ("101", "103.55"))
            self.assertEqual(annual["overage_status"], "incomplete usage")
            self.assertNotIn("modeled_overage_charge", annual)
            reader = csv.DictReader(StringIO(archive.read("tfp-production-plan.csv").decode("utf-8-sig")))
            monthly = list(reader)
            self.assertEqual([monthly[i]["baseline_msu"] for i in (0,3,7)], ["0", "", ""])

    def test_cli_default_entitlement_distribution_over_dated_usage_months(self):
        def total(model):
            model["tfp_production_plan"]["annual_terms"]["entitlement_msu"] = "1200"

        with TemporaryDirectory() as temp, report(Path(temp), edit=total, prices=False) as archive:
            data = evaluation(archive)
            self.assertEqual(data["annual"]["entitlement_distribution_source"], "default")
            self.assertEqual(data["annual"]["entitlement_msu"], "1200")
            rows = data["months"]
            self.assertEqual([row["entitlement_percent"] for row in rows], ["8", "8", "9"] * 4)
            self.assertEqual([row["allocated_entitlement_msu"] for row in rows], ["96", "96", "108"] * 4)
            self.assertEqual([(rows[i]["usage_month"], rows[i]["period_start"], rows[i]["period_end_exclusive"])
                              for i in (2, 3, 11)],
                             [("2024-12", "2024-12-02T00:00:00", "2025-01-02T00:00:00"),
                              ("2025-01", "2025-01-02T00:00:00", "2025-02-02T00:00:00"),
                              ("2025-09", "2025-09-02T00:00:00", "2025-10-02T00:00:00")])
            self.assertEqual((rows[0]["baseline_msu"], rows[3]["modeled_msu"]), ("0", "15"))
            exported = list(csv.DictReader(StringIO(archive.read("tfp-production-plan.csv").decode("utf-8-sig"))))
            keys = ("usage_month", "period_start", "period_end_exclusive", "entitlement_percent", "allocated_entitlement_msu")
            self.assertEqual([[row[k] for k in keys] for row in exported], [[row[k] for k in keys] for row in rows])
            page = archive.read("tfp-production-plan.html")
            self.assertIn(b"Monthly entitlement allocation", page)
            self.assertIn(b"<td>2024-10-02</td><td>2024-11-02</td><td class=\"num\">8</td><td class=\"num\">96</td>", page)

    def test_cli_custom_allocation_is_exact_and_does_not_change_annual_overage(self):
        def custom(model):
            model["tfp_production_plan"]["annual_terms"]["monthly_entitlement_percent"] = ["10.125", "0", "89.875"] + ["0"] * 9

        with TemporaryDirectory() as temp, report(Path(temp), edit=custom, name="custom") as archive, \
                report(Path(temp)) as control:
            data = evaluation(archive)
            expected = ["12.65625", "0", "112.34375"] + ["0"] * 9
            self.assertEqual([row["allocated_entitlement_msu"] for row in data["months"]], expected)
            self.assertEqual(sum(Fraction(value) for value in expected), 125)
            self.assertEqual(data["annual"].pop("entitlement_distribution_source"), "supplied")
            self.assertEqual(data["annual"], {key: item for key, item in evaluation(control)["annual"].items()
                                            if key != "entitlement_distribution_source"})
            for member in ("contract.json", "contract-variance.csv", "tfp-monthly.json", "tfp-monthly.csv"):
                self.assertEqual(archive.read(member), control.read(member), member)

    def test_default_uses_plan_quarters_not_calendar_quarters(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            config = Configuration(json.loads(path.read_text()))
        plan = plan_inputs()
        plan.update(first_usage_month="2024-11", scale_forecast_percent={})
        plan["annual_terms"].update(first_usage_month="2024-11", end_usage_month_exclusive="2025-11")
        months = ["2024-11", "2024-12"] + [f"2025-{month:02d}" for month in range(1, 11)]
        for row, month in zip(plan["months"], months):
            row["usage_month"] = month
        result = evaluate(plan, config, {"months": []})
        self.assertEqual([(row["usage_month"], row["allocated_entitlement_msu"]) for row in result["months"][:3]],
                         [("2024-11", "10"), ("2024-12", "10"), ("2025-01", "11.25")])

    def test_exact_distribution_validation_and_known_zero_entitlement(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            config = Configuration(json.loads(path.read_text()))
        valid = ["99.999999999999999999999999999", "0.000000000000000000000000001"] + ["0"] * 10
        plan = plan_inputs()
        terms = plan["annual_terms"]
        for bad in (None, {"2024-10": "100"}, valid[:-1], valid + ["0"], ["8"] * 12,
                    ["100", valid[1]] + valid[2:], [100] + ["0"] * 11, ["101", "-1"] + ["0"] * 10):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "TFP monthly entitlement"):
                terms["monthly_entitlement_percent"] = bad
                evaluate(plan, config, {"months": []})
        terms.update(monthly_entitlement_percent=valid, entitlement_msu="0")
        result = evaluate(plan, config, {"months": []})
        self.assertEqual(result["annual"]["entitlement_distribution_source"], "supplied")
        self.assertEqual([row["entitlement_percent"] for row in result["months"]], valid)
        self.assertEqual([row["allocated_entitlement_msu"] for row in result["months"]], ["0"] * 12)

    def test_inapplicable_entitlements_and_hidden_prices(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            for key, wrong, status in [
                ("end_usage_month_exclusive", "2025-09", "does not cover the exact plan year"),
                ("solution_id", "DT", "wrong solution, usage basis or unit"),
                ("usage_period", "calendar", "wrong solution, usage basis or unit"),
                ("unit", "MSU/h", "wrong solution, usage basis or unit"),
                ("entitlement_msu", None, "not supplied"),
                ("pricing", None, "applicable"),
            ]:
                def edit(model):
                    terms = model["tfp_production_plan"]["annual_terms"]
                    if wrong is None:
                        del terms[key]
                    else:
                        terms[key] = wrong

                with self.subTest(key=key), report(path, edit=edit) as archive:
                    data = evaluation(archive)
                    annual = data["annual"]
                    self.assertEqual(annual["baseline_msu"], "121")
                    self.assertEqual(annual["entitlement_status"], status)
                    self.assertNotIn("modeled_overage_charge", annual)
                    if key != "pricing":
                        self.assertIsNone(annual["entitlement_msu"])
                        self.assertIsNone(annual["entitlement_distribution_source"])
                        self.assertTrue(all(row["allocated_entitlement_msu"] is None and row["entitlement_percent"] is None
                                            for row in data["months"]))
                        self.assertIn(b"No applicable annual entitlement to distribute.", archive.read("tfp-production-plan.html"))
                        december = data['cumulative']['rows'][2]
                        self.assertEqual(december['observed_msu'],'31')
                        self.assertIsNone(december['allocated_entitlement_msu'])
                        self.assertIsNone(december['observed_minus_entitlement_msu'])
            with report(path, prices=False) as hidden:
                annual = evaluation(hidden)["annual"]
                self.assertEqual(annual["modeled_over_under_msu"], "3.55")
                self.assertFalse(any("charge" in key or key in {"currency","overage_status"} for key in annual))
                for member in ("tfp-production-plan.html", "tfp-production-plan.json", "tfp-production-plan.csv",
                               'tfp-production-cumulative.csv'):
                    for secret in (b"USD", b"2.40", b"8.52"):
                        self.assertNotIn(secret, hidden.read(member), member)

    def test_exact_support_for_complete_captured_fraction_and_tiny_supplied_quantity(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            model = json.loads(path.read_text())
        model.update(start="2025-01-02T00:00:00", end="2025-02-02T00:00:00")
        config = Configuration(model)
        start = datetime.fromisoformat(model["start"])
        capture = []
        for i in range(744):
            hour = (start + timedelta(hours=i)).isoformat()
            capture.append(dict(hour_local=hour, hour_utc=hour+"+00:00", issues=[],
                                dispatch_consumed_msu_fraction=(1, 7) if i == 0 else (0, 1),
                                raw_lac_fraction=(200, 1)))
        usage = build(config, {"series":[{"cpc":"CPC-A","lpar":"PROD1","hours":capture}]}, include_exact=True)
        plan = plan_inputs(partial=True)
        plan["months"][4]["consumed_msu"] = "0.00000000000000000000000000003"
        result = evaluate(plan, config, usage)
        self.assertEqual(result["months"][3]["baseline_msu"], "1/7")
        self.assertEqual(result["months"][3]["state"], "observed")
        self.assertEqual(result["months"][4]["baseline_msu"], "0.00000000000000000000000000003")
        self.assertEqual(result["months"][4]["modeled_msu"], "0.00000000000000000000000000003765")
        self.assertTrue(result["annual"]["complete"])
        self.assertEqual(result["forecast_limits"][0]["maximum_msu"], "167/7")
        feb = result["forecast_resets"][0]
        self.assertEqual(feb["usage_month"], "2025-02")
        self.assertEqual(Fraction(feb["annual_msu"]), Fraction(218, 7) + 70 + Fraction("3e-29"))
        through = result['cumulative']['rows'][3]
        self.assertEqual(result['remaining']['remaining_entitlement_msu'], '657/7')
        plan["annual_terms"]["entitlement_msu"] = "31"
        crossing = evaluate(plan, config, usage)["first_crossing"]["modeled"]
        self.assertEqual(crossing["cumulative_msu"], "218/7")
        self.assertEqual(crossing["usage_month"], "2025-01")
        self.assertEqual(through['observed_msu'],'218/7')
        self.assertEqual(through['observed_minus_entitlement_msu'],'-283/28')

        if os.environ.get("COST_ANALYZER_TEST_BROWSER"):
            page = render_experiment(evaluate(plan, config, usage, show_prices=True))
            probe = """<script>
            const field = document.querySelector('input');
            field.value = '0';
            field.dispatchEvent(new Event('input', {bubbles:true}));
            navigator.sendBeacon('/result', JSON.stringify({result:document.querySelector('output').textContent}))
            </script>"""
            got = run_browser_page(page+probe, os.environ["COST_ANALYZER_TEST_BROWSER"], {})
            self.assertEqual(got["result"], "Experimental year: 708/7 MSU. Over/under entitlement: 491/7 MSU. "
                             "Illustrative annual overage: 5892/35 USD.")

    def test_rejects_ambiguous_or_wrong_scope_series(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            config = Configuration(json.loads(path.read_text()))
        changes = {
            "DevTest": lambda p: p.update(solution_id="DT"),
            "Unknown": lambda p: p.update(solution_id="unknown"),
            "Rolling": lambda p: p.update(unit="MSU/h"),
            "Wrong basis": lambda p: p.update(usage_period="calendar"),
            "Missing row": lambda p: p["months"].pop(),
            "Duplicate month": lambda p: p["months"][1].update(usage_month="2024-10"),
            "Numeric float": lambda p: p["months"][1].update(consumed_msu=10.125),
            "Missing with value": lambda p: p["months"][1].update(state="missing"),
            "Mutated observations": lambda p: p["scale_forecast_percent"].update({"2024-11":"90"}),
            "Out-of-range scale": lambda p: p["scale_forecast_percent"].update({"2025-10":"90"}),
            "Out-of-range as-of": lambda p: p.update(as_of_usage_month='2025-10'),
            "Malformed as-of": lambda p: p.update(as_of_usage_month=None),
        }
        base = plan_inputs()
        for case, change in changes.items():
            with self.subTest(case=case), self.assertRaises(ValueError):
                plan = deepcopy(base)
                change(plan)
                evaluate(plan, config, {"months":[]})

    def test_zero_limit_and_impossible_forecast(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            config = Configuration(json.loads(path.read_text()))
        plan = plan_inputs()
        for limit, expected in (("125", "11.45"), ("113.55", "0"), ("110", None)):
            plan["annual_terms"]["entitlement_msu"] = limit
            result = evaluate(plan, config, {"months": []})
            self.assertEqual(result["forecast_limits"][0], dict(usage_month="2025-01", modeled_msu="15",
                             other_months_msu="113.55", feasible=expected is not None, maximum_msu=expected))

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_browser_impossible_forecast_limit(self):
        def lower_limit(model):
            model["tfp_production_plan"]["annual_terms"]["entitlement_msu"] = "110"

        with TemporaryDirectory() as temp, report(Path(temp), edit=lower_limit, prices=False) as archive:
            page = archive.read("tfp-production-plan.html").decode()
        probe = """<script>
document.querySelector('#tfpLimits summary').click();
navigator.sendBeacon('/result',JSON.stringify({text:document.querySelector('#tfpLimits [data-month]:not([hidden])').innerText}));
</script>"""
        got = run_browser_page(page+probe, os.environ["COST_ANALYZER_TEST_BROWSER"], {})
        self.assertEqual(got["text"], "Modeled for 2025-01: 15 MSU. Other months combined: 113.55 MSU. "
                              "Even zero usage this month would exceed annual entitlement.")

    def test_first_crossing_preserves_exact_threshold_and_evidence(self):
        with TemporaryDirectory() as temp:
            _, path, _ = write_inputs(Path(temp))
            config = Configuration(json.loads(path.read_text()))
        plan = plan_inputs()

        def crossings(limit):
            plan["annual_terms"]["entitlement_msu"] = limit
            return evaluate(plan, config, {"months": []})["first_crossing"]

        self.assertEqual(crossings("128.55")["modeled"]["status"], "within")
        self.assertEqual(crossings("128.549999999999999999999")["modeled"]["usage_month"], "2025-09")
        self.assertEqual(crossings("121")["baseline"]["status"], "within")
        plan["months"][0].update(consumed_msu="1")
        first = crossings("0")["baseline"]
        self.assertEqual(first["usage_month"], "2024-10")
        self.assertIsNone(first["previous_usage_month"])
        self.assertIsNone(first["previous_msu"])
        plan["months"][0].update(state="forecast")
        mixed = crossings("1")["modeled"]
        self.assertEqual(mixed["state"], "observed")
        self.assertTrue(mixed["includes_forecast"])

        plan = plan_inputs(partial=True)
        self.assertEqual(crossings("31")["baseline"], dict(status="incomplete", missing_usage_month="2025-01"))
        earlier = crossings("10.125")
        self.assertEqual(earlier["baseline"], earlier["modeled"])
        self.assertEqual(earlier["baseline"], dict(status="crossed", usage_month="2024-12", state="observed",
                         includes_forecast=False, cumulative_msu="31", previous_usage_month="2024-11",
                         previous_msu="10.125"))

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_browser_partial_and_inapplicable_terms(self):
        def mismatch(model):
            model["tfp_production_plan"]["annual_terms"]["solution_id"] = "DT"

        entry = """<script>document.querySelector('a[href="tfp-production-plan.html"]').click()</script>"""
        probe = """<script>navigator.sendBeacon('/result', JSON.stringify({
            experiment:document.querySelector('#tfpExperiment output')?.textContent,
            fields:document.querySelectorAll('#tfpExperiment input').length,
            limits:document.getElementById('tfpLimits').textContent,
            resets:document.getElementById('tfpResets').textContent,
            crossing:document.getElementById('tfpCrossing').innerText,
            balance:document.getElementById('tfpRemaining').innerText
        }))</script>"""
        for partial in (True, False):
            options = dict(partial=True) if partial else dict(edit=mismatch, prices=True)
            with self.subTest(partial=partial), TemporaryDirectory() as temp, report(Path(temp), **options) as archive:
                summary = archive.read("summary.html").decode()
                page = archive.read("tfp-production-plan.html").decode()
                got = run_browser_page(summary+entry, os.environ["COST_ANALYZER_TEST_BROWSER"],
                                       {"/tfp-production-plan.html":page+probe})
                expected = ("Annual balance: 94 MSU for 9 remaining months. "
                            "Missing usage prevents a forecast total for the remaining period." if partial else
                            "Annual balance unavailable. Forecast only: 90 MSU baseline, 97.55 MSU modeled.")
                self.assertEqual(got["balance"], "Observed through 2024-12: 31 MSU. " + expected)
                status = "unknown from 2025-01 (missing usage)" if partial else "annual entitlement unavailable"
                self.assertIn(f"Baseline: {status}.\nModeled: {status}.", got["crossing"])
                self.assertNotIn("data-rate=", page)
                self.assertNotIn("overage_per_msu", evaluation(archive)["annual"])
                self.assertEqual(got["fields"], 0 if partial else 9)
                self.assertEqual(got.get("experiment"), None if partial else
                                 "Experimental year: 128.55 MSU. Annual entitlement unavailable.")
                self.assertEqual(evaluation(archive)["forecast_limits"], [])
                self.assertIn("Forecast limits unavailable", got["limits"])
                resets = evaluation(archive)["forecast_resets"]
                if partial:
                    self.assertEqual(resets, [])
                    self.assertIn("Missing usage prevents annual forecast reset comparisons", got["resets"])
                else:
                    self.assertEqual(resets[0]["annual_msu"], "123.55")
                    self.assertIsNone(resets[0]["annual_over_under_msu"])
                    self.assertNotIn("annual_overage_charge", resets[0])
                    self.assertIn("123.55", got["resets"])
                remaining = evaluation(archive)["remaining"]
                self.assertEqual(remaining["remaining_entitlement_msu"], "94" if partial else None)
                self.assertEqual(remaining["baseline_forecast_msu"], None if partial else "90")
                self.assertEqual(remaining["modeled_forecast_msu"], None if partial else "97.55")

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_browser_navigates_to_plan_and_reads_exact_cells(self):
        with TemporaryDirectory() as temp, report(Path(temp)) as archive:
            summary = archive.read("summary.html").decode()
            page = archive.read("tfp-production-plan.html").decode()
        entry = """<script>document.querySelector('a[href="tfp-production-plan.html"]').click()</script>"""
        probe = """<script>
const table = [...document.querySelectorAll('table')];
const cells = row => [...row.cells].map(cell => cell.textContent);
const picker=document.getElementById('tfpCumulativeThrough');
const point=()=>{
  const section=document.querySelector('.tfpCumulativeCheckpoint:not([hidden])');
  return [section.dataset.through,section.querySelector('.tfpCumulativeWindow').textContent,
    [...section.querySelectorAll('tbody td')].map(cell=>cell.textContent)];
};
const initial=point();
picker.value='2025-01'; picker.dispatchEvent(new Event('change'));
const forecast=point();
navigator.sendBeacon('/result',JSON.stringify({
  heading:document.querySelector('h1').textContent,
  annual:cells(table[0].tBodies[0].rows[0]),
  overage:cells(table[0].tBodies[0].rows[2]),
  months:table[1].tBodies[0].rows.length,
  first:cells(table[1].tBodies[0].rows[0]),
  csv:document.querySelector('[download]').download, initial, forecast}));
</script>"""
        got = run_browser_page(summary+entry, os.environ["COST_ANALYZER_TEST_BROWSER"], {"/tfp-production-plan.html":page+probe})
        self.assertEqual(got, {"heading":"TFP Production plan", "annual":["12-month consumption (MSU)","121","128.55","7.55"],
                               "overage":["Illustrative annual overage (USD)","0","8.52","8.52"], "months":12,
                               "first":["2024-10","Observed","Operator supplied","0","0","0","—"], "csv":"tfp-production-plan.csv",
                               'initial':['2024-12','Site-local window from 2024-10-02 up to, but not including, 2025-01-02.',
                                          ['31','31.25','-0.25']],
                               'forecast':['2025-01','Site-local window from 2024-10-02 up to, but not including, 2025-02-02.',
                                           ['—','41.25','—']]})
