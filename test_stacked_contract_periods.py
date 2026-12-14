"""Normal comparison archives: per-term stacked scales, evidence, and exact exports."""
from base64 import b64decode
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from test_contract_period_comparison import BUDGET, COMPARISON, NAME, REFERENCE, REQUEST
from test_contract_product_costs import command
from test_product_export_browser import run_browser_page


class StackedContractPeriods(unittest.TestCase):
    def report(self, *, mixed=False, reverse=False):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            requested=root/"request.json"
            request=json.loads(REQUEST.read_bytes())
            contract,budget,comparison=REFERENCE,BUDGET,COMPARISON
            if reverse:
                contract=root/"later-contract.json"
                contract.write_text(json.dumps(request["comparison_contract"]))
                request["comparison_contract"]=json.loads(REFERENCE.read_bytes())
                request["reference_label"],request["comparison_label"]=request["comparison_label"],request["reference_label"]
                budget,comparison=COMPARISON,BUDGET
            if mixed:
                request["comparison_contract"]["currency"]="EUR"
            requested.write_text(json.dumps(request))
            archive=root/"report.zip"
            subprocess.run([*command(archive,config=contract,budget=budget,detail=None),
                            "--contract-period-comparison",str(requested),
                            "--contract-comparison-budget",str(comparison)],check=True,capture_output=True)
            with ZipFile(archive) as report:
                return tuple(report.read(NAME+suffix) for suffix in (".html",".csv",".json"))

    def test_render_explicit_same_currency_and_separate_currency_axes(self):
        same,_,_=self.report()
        self.assertIn(b'data-default-view="grouped"',same)
        self.assertIn(b'data-view="stacked" data-metric="charge" hidden',same)
        self.assertEqual(same.count(b'data-currency="DEMO" data-scale-max="100"'),2)
        self.assertEqual(same.count(b'data-currency="DEMO" data-scale-max="90"'),2)
        self.assertIn(b'Shared scale in DEMO',same)
        self.assertIn(b'data-month="2026-08" data-budget="80" data-charge="0" data-variance="-80"',same)
        self.assertIn('data-month="2026-09" data-budget="80" data-charge="—" data-variance="—"'.encode(),same)
        self.assertIn(b'data-mark="zero"',same)
        self.assertIn(b'data-mark="missing"',same)
        self.assertIn(b'data-mark="negative"',same)
        cross,_,_=self.report(mixed=True)
        self.assertIn(b'data-default-view="stacked"',cross)
        self.assertIn(b'Independent scales for different currencies',cross)
        self.assertNotIn(b'id="comparison-chart-charge"',cross)
        self.assertIn(b'data-currency="DEMO" data-scale-max="80"',cross)
        self.assertIn(b'data-currency="EUR" data-scale-max="100"',cross)
        self.assertIn(b'data-currency="DEMO" data-scale-max="9.75"',cross)
        self.assertIn(b'data-currency="EUR" data-scale-max="90"',cross)

    def test_stacked_chart_order_is_chronological_without_reversing_comparison_deltas(self):
        html,_,structured=self.report(reverse=True)
        charge=html.split(b'id="comparison-stacked-charge"',1)[1].split(b'id="comparison-stacked-variance"',1)[0]
        self.assertLess(charge.index(b'data-stack-side="comparison"'),charge.index(b'data-stack-side="reference"'))
        grouped=html.split(b'id="comparison-chart-charge"',1)[1].split(b'id="comparison-chart-variance"',1)[0]
        self.assertLess(grouped.index(b'July 2026 period'),grouped.index(b'January 2025 period'))
        model=json.loads(structured)
        self.assertEqual(model["reference"]["start_billing_month"],"2026-07")
        self.assertEqual(model["comparison"]["start_billing_month"],"2025-01")
        self.assertEqual(model["months"][0]["delta"]["variance"],"-10")

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires Chromium")
    def test_keyboard_selects_aligned_month_and_metric_without_altering_exports(self):
        html,csv,structured=self.report()
        probe="""<script>
(()=>{
const press=(el,key)=>el.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true}));
const id=key=>document.getElementById(key), button=(type,value)=>document.querySelector('button[data-'+type+'="'+value+'"]');
const points=(section,side)=>[...section.querySelectorAll('[data-stack-point="'+side+'"]')];
const display=panel=>[...panel.querySelectorAll('.stack-detail')].map(detail=>
    Object.fromEntries([...detail.querySelectorAll('[data-detail]')].map(field=>[field.dataset.detail,field.textContent])));
const grouped=id('comparison-chart-charge'), charge=id('comparison-stacked-charge'), variance=id('comparison-stacked-variance');
const initial=[grouped.hidden,charge.hidden,variance.hidden];
button('layout','stacked').click();
const phases=[grouped.hidden,charge.hidden,variance.hidden];
const widths=['reference','comparison'].map(side=>points(charge,side).map(p=>p.getBoundingClientRect().x));
const chosen=points(charge,'comparison'); chosen[0].focus();
press(chosen[0],'ArrowRight');
const zero=display(charge), focusAfterArrow=document.activeElement.dataset.month;
press(chosen[1],'ArrowRight');
const gap=display(charge);
button('chart','variance').click();
const kept=display(variance), hiddenMetrics=[charge.hidden,variance.hidden];
const fourth=points(variance,'reference')[3]; fourth.click();
const october=display(variance);
press(fourth,'End');
const end=display(variance), focusAfterEnd=document.activeElement.dataset.month;
button('layout','grouped').click();
const restored=[id('comparison-chart-variance').hidden,variance.hidden];
const csv=document.querySelector('a[download$=".csv"]').href.split(',')[1];
const json=document.querySelector('a[download$=".json"]').href.split(',')[1];
fetch('/result',{method:'POST',body:JSON.stringify({initial,phases,widths,zero,focusAfterArrow,gap,kept,hiddenMetrics,october,end,focusAfterEnd,restored,csv,json})});
})();
</script>"""
        result=run_browser_page(html.decode()+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("initial",result,result)
        self.assertEqual(result["initial"],[False,True,True])
        self.assertEqual(result["phases"],[True,False,True])
        self.assertEqual(result["widths"][0],result["widths"][1])
        self.assertEqual(result["focusAfterArrow"],"2026-08")
        zero=result["zero"][1]
        self.assertEqual([zero[k] for k in ("month","budget","charge","variance","source")],
                         ["2026-08","80","0","-80","Actual"])
        gap=result["gap"][1]
        self.assertEqual([gap[k] for k in ("month","charge","variance","source")],["2026-09","—","—","Unavailable"])
        self.assertEqual(result["kept"],result["gap"])
        self.assertEqual(result["hiddenMetrics"],[True,False])
        self.assertEqual(result["october"][0]["month"],"2025-04")
        octo=result["october"][1]
        self.assertEqual([octo[k] for k in ("month","budget","charge","variance","source","event")],
                         ["2026-10","85","79","-6","Supplied projection","2026-10 · October budget revision"])
        self.assertEqual(result["focusAfterEnd"],"2025-12")
        self.assertEqual(result["end"][1]["month"],"2027-06")
        self.assertEqual(result["restored"],[False,True])
        self.assertEqual(b64decode(result["csv"]),csv)
        self.assertEqual(b64decode(result["json"]),structured)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires Chromium")
    def test_cross_currency_defaults_to_two_separate_stacked_scales(self):
        html,_,_=self.report(mixed=True)
        probe="""<script>
(()=>{
 const id=key=>document.getElementById(key);
 const charge=id('comparison-stacked-charge'), variance=id('comparison-stacked-variance');
 const disabled=document.querySelector('[data-layout="grouped"]').disabled;
 const axes=panel=>[...panel.querySelectorAll('[data-stack-side]')].map(side=>[side.dataset.currency,side.dataset.scaleMax]);
 const initial=[charge.hidden,variance.hidden];
 document.querySelector('[data-chart="variance"]').click();
 fetch('/result',{method:'POST',body:JSON.stringify({
    disabled,initial,after:[charge.hidden,variance.hidden],charge:axes(charge),variance:axes(variance),
    shared:!!id('comparison-chart-variance')
 })});
})();
</script>"""
        result=run_browser_page(html.decode()+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("disabled",result,result)
        self.assertTrue(result["disabled"])
        self.assertFalse(result["shared"])
        self.assertEqual(result["initial"],[False,True])
        self.assertEqual(result["after"],[True,False])
        self.assertEqual(result["charge"],[["DEMO","80"],["EUR","100"]])
        self.assertEqual(result["variance"],[["DEMO","9.75"],["EUR","90"]])
