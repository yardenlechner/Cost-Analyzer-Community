"""Exact named tariff clearing, replay, masks and normal-report behavior."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_coefficient_adjustment import adjust, json_bytes
from cost_tables import catalog
from examples.make_base_tier_pricing_demo import ABOVE, AT_TIER, FIRST, FLAT, NEXT, OMITTED, ZERO, write_planning
from test_contract_cost_table_forecast import BUDGET, command, configured, overlay
from test_cost_coefficient_adjustment import AUDIT, EDITED, EXAMPLES, PAGE, REPLAY, Fixture, months, product
from test_product_export_browser import run_browser_page
from cost_analyzer import build
from monthly import build as monthly_build

REQUEST = EXAMPLES / 'clear-pricing-monthly.json'


class ClearPricingTests(unittest.TestCase):
    def test_monthly_remains_named_preserves_unrelated_values_and_replays(self):
        with TemporaryDirectory() as tmp:
            fixture = Fixture(Path(tmp))
            original = fixture.config.read_bytes()
            model = json.loads(original)
            # Same product's default rule is deliberately different and must never fill the gap.
            model['products'][ABOVE]['bands'] = [{'up_to':None,'rate':'12'}]
            model['evaluation_cost_tables'][FIRST][ZERO]['base_if_active'] = '0.000'
            source = fixture.json('source.json', model)
            with ZipFile(fixture.run('baseline', model=source)) as baseline, \
                    ZipFile(fixture.run('clear', model=source, request=REQUEST)) as edited:
                old, new = months(baseline), months(edited)
                self.assertEqual(old[1], new[1])
                self.assertIn(b'>Clear scenario pricing metrics', edited.read('summary.html'))
                self.assertIn(b'Cleared (not zero)', edited.read(PAGE))
                for name, before, after in ((AT_TIER,'120','20'), (ABOVE,'123',None), (FLAT,'7',None), (ZERO,'0','0')):
                    prev, curr = (product(rows,'2024-01',name) for rows in (old,new))
                    self.assertEqual((prev.get('charge'),curr.get('charge')), (before,after))
                    self.assertEqual(prev['levels'],curr['levels'])
                tier = product(new, '2024-01', AT_TIER)
                self.assertEqual((tier.get('base_charge'),tier['usage_charge'],tier['marginal']), (None,'20','3'))
                self.assertEqual((tier['tariff_basis'],tier['tariff_status']), ('Remaining named tier rates','Fixed base cleared; Active'))
                inactive = next(r for r in new[0]['rows'] if r['cpc']=='CPC-B' and r['product']==AT_TIER)
                self.assertEqual((inactive['charge'],inactive['marginal'],inactive['tariff_status']),
                                 ('0','0','Fixed base cleared; Known inactive'))
                explicit_zero = next(r for r in new[0]['rows'] if r['cpc']=='CPC-B' and r['product']==ZERO)
                self.assertEqual((explicit_zero['base_charge'],explicit_zero['charge']), ('0.000','0.000'))
                self.assertEqual(product(new,'2024-01',ABOVE)['tariff_status'], 'Metric cleared; charge withheld')
                self.assertNotIn('tariff_status',product(new,'2024-01',OMITTED))
                for name in ('capacity.json','intervals.csv'):
                    self.assertEqual(edited.read(name),baseline.read(name))

                audit = json.loads(edited.read(AUDIT))
                self.assertEqual(audit['operation'],'clear_pricing_metrics')
                self.assertEqual(audit['table'],FIRST)
                self.assertEqual(audit['activation_months'],['2024-01'])
                self.assertEqual({(row['product'],row['coefficient'],row.get('up_to'),str(row['before']),row['after'])
                                  for row in audit['changes']},
                                 {(AT_TIER,'base_if_active',None,'100',None),
                                  (ABOVE,'rate',None,'3',None),(FLAT,'flat_if_active',None,'7',None)})
                self.assertEqual({row['product']:(row['tariff_status'],row['tariff_source']) for row in audit['outcomes']},
                                 {AT_TIER:('remaining_tiers',FIRST),ABOVE:('withheld',None),FLAT:('withheld',None)})
                expected = json.loads(source.read_bytes())
                site = expected['evaluation_cost_tables'][FIRST]
                site[AT_TIER]['base_if_active'] = None
                site[ABOVE]['bands'][1]['rate'] = None
                site[FLAT]['flat_if_active'] = None
                self.assertEqual(json.loads(edited.read(EDITED)),expected)
                model_file, replay = fixture.root / EDITED, fixture.root / REPLAY
                model_file.write_bytes(edited.read(EDITED))
                replay.write_bytes(edited.read(REPLAY))
                with ZipFile(fixture.run('model-only',model=model_file)) as alone, \
                        ZipFile(fixture.run('replay',model=source,request=replay)) as reproduced:
                    self.assertEqual(months(alone),new)
                    self.assertEqual(months(reproduced),new)
                    self.assertNotIn(PAGE,alone.namelist())
                    self.assertEqual(reproduced.read(AUDIT),edited.read(AUDIT))
                self.assertIn('does not match the original model', fixture.run('wrong',model=model_file,request=replay,fail=True))
                self.assertIn('already cleared', fixture.run('again',model=model_file,request=REQUEST,fail=True))
            self.assertEqual(fixture.config.read_bytes(),original)
            with ZipFile(fixture.run('hidden',model=source,request=REQUEST,prices=False)) as hidden, \
                    ZipFile(fixture.run('plain',model=source,prices=False)) as plain:
                self.assertFalse({PAGE,AUDIT,EDITED,REPLAY} & set(hidden.namelist()))
                self.assertEqual(hidden.read('summary.html'),plain.read('summary.html'))

    def test_exact_validation_and_incomplete_schedule_even_below_missing_tier(self):
        original = {'currency':'DEMO', 'products':{'A':{},'B':{'flat_if_active':'9'}},
                    'evaluation_cost_tables':{FIRST:{'A':{'bands':[{'up_to':10,'rate':'0'}, {'up_to':None,'rate':'2'}]},
                                                     'B':{'flat_if_active':'0'}}}}
        choice = {'schema':'workbench-clear-pricing-metrics-v1','table':FIRST,
                  'targets':[{'product':'A','coefficient':'rate','up_to':None}]}
        model, replay, _ = adjust(original,json_bytes(choice))
        self.assertEqual(model['evaluation_cost_tables'][FIRST]['A']['bands'],
                         [{'up_to':10,'rate':'0'}, {'up_to':None,'rate':None}])
        tables,_ = catalog(model)
        self.assertNotIn('A',tables[FIRST])
        self.assertEqual(tables[FIRST]['B']['flat_if_active'],'0')
        self.assertEqual(tables['Model tariffs']['B']['flat_if_active'],'9')
        bad_requests = [
            (dict(choice,table='Model tariffs'),'not the default'),
            (dict(choice,percentage=0),'pricing clear requires'),
            (dict(choice,targets=[dict(choice['targets'][0],up_to=8)]),'coefficient not present'),
            (dict(choice,targets=choice['targets']*2),'duplicate selected'),
            (dict(choice,targets=[dict(choice['targets'][0],product='C')]),'has no tariff'),
        ]
        for item, error in bad_requests:
            with self.subTest(item=item), self.assertRaisesRegex(ValueError,error):
                adjust(original,json_bytes(item))
        with self.assertRaisesRegex(ValueError,'original model'):
            adjust(model,json_bytes(replay))
        model['evaluation_cost_tables'][FIRST]['A']['bands'][0]['up_to'] = 0
        with self.assertRaisesRegex(ValueError,'bounds must increase'):
            catalog(model)

    def test_remaining_tiers_do_not_bypass_membership_or_usage_coverage(self):
        model = {'products':{'P':{}}, 'currency':'DEMO', 'monthly_cost_table_events':{'2025-01':FIRST},
                 'evaluation_cost_tables':{FIRST:{'P':{'base_if_active':None,'bands':[{'up_to':None,'rate':'1'}]}}}}
        start = datetime(2025,1,1)
        points = [dict(cpc='CPC-A', hour=(start+timedelta(hours=i)).isoformat(), complete=True,
                       lpar_means={'LPAR':'0'}, product_means={'P':'0'}, active_product_lpars={'P':[]})
                  for i in range(744)]
        def summary():
            return product(monthly_build({'hours':points},model,include_prices=True),'2025-01','P')

        self.assertEqual((summary()['charge'],summary()['marginal']), ('0','0'))
        points[0].pop('active_product_lpars')
        self.assertNotIn('charge',summary())
        self.assertEqual(summary()['tariff_status'],'Fixed base cleared; Unknown eligible activity')
        points.pop(0)
        self.assertNotIn('charge',summary())
        self.assertEqual(summary()['tariff_status'],'Fixed base cleared; Incomplete usage evidence')

    def test_supplied_actual_and_projection_are_not_cleared(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = Fixture(root)
            budget = root / 'budget.csv'
            budget.write_text(BUDGET.read_text().replace('2024-04,100,,,','2024-04,100,,77,'))
            def changes(config):
                config['cost_table_forecast']['scopes'][0]['product'] = ABOVE
            terms = configured(root / 'contract.json', changes)
            inputs = (fixture.capture, fixture.config, fixture.mapping, fixture.activity)
            for label, extra in [('before', []), ('after',['--adjust-cost-coefficients',str(REQUEST)])]:
                subprocess.run(command(inputs,root / f'{label}.zip',config=terms,budget=budget) + extra,
                               check=True,capture_output=True,timeout=30)
            with ZipFile(root / 'before.zip') as before, ZipFile(root / 'after.zip') as after:
                base, cleared = overlay(before), overlay(after)
                self.assertEqual(base['2024-04']['modeled_projected_charge'],'123')
                april = cleared['2024-04']
                self.assertEqual((april['supplied_projected_charge'],april['effective_charge'],april['modeled_projected_charge']),
                                 ('77','77',None))
                self.assertEqual((april['forecast_status'],april['scopes'][0]['basis_status']),
                                 ('insufficient_pricing_basis','missing_named_tariff'))
                self.assertEqual(cleared['2024-05']['modeled_projected_charge'],base['2024-05']['modeled_projected_charge'])
                self.assertEqual(cleared['2024-06']['effective_charge'],'0')
                for name in ('contract.json','contract-variance.csv'):
                    self.assertEqual(before.read(name),after.read(name))

    @unittest.skipUnless(os.environ.get('COST_ANALYZER_TEST_BROWSER'),'requires browser acceptance')
    def test_review_and_dated_planner_use_remaining_tiers_without_fallback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw, model_path, mapping = write_planning(root)
            model = json.loads(model_path.read_bytes())
            # One remaining composite, which will lose its base. The other cleared rule is tier-only.
            rules = model['evaluation_cost_tables'][FIRST]
            rules['DEMO-DECLARED'].pop('base_if_active')
            rules.pop('INACTIVE')
            for tariff in model['evaluation_cost_tables'][NEXT].values():
                tariff.pop('base_if_active')
            model_path.write_text(json.dumps(model))
            path = root / 'plan.zip'
            build([raw],path,model_path,mapping,derive_profiles=True,show_prices=True,
                  cost_coefficient_adjustment=EXAMPLES/'clear-pricing-planning.json')
            with ZipFile(path) as z:
                start = z.read('summary.html').decode()
                review = z.read(PAGE).decode()
                plan = z.read('planning.html').decode()
        probe = r"""<script>
        const lines=id=>Array.from(document.querySelectorAll('#'+id+' tr'),
          tr=>Array.from(tr.cells,c=>c.textContent));
        fetch('/result',{method:'POST',body:JSON.stringify({
          note:document.getElementById('policy-table-note').textContent, money:lines('policy-money')
        })});
        </script>"""
        go = '<script>document.querySelector(\'a[href="cost-coefficients.html"]\').click()</script>'
        go_plan = '<script>location.href="/planning.html"</script>'
        result = run_browser_page(start+go,os.environ['COST_ANALYZER_TEST_BROWSER'],
                                  {'/cost-coefficients.html':review+go_plan,'/planning.html':plan+probe})
        self.assertIn('note',result,result)
        self.assertIn(FIRST,result['note'])
        charged = next(row for row in result['money'] if 'DEMO-REGISTERED' in row[0])
        missing = next(row for row in result['money'] if 'DEMO-DECLARED' in row[0])
        self.assertEqual(charged[1:4],['230 DEMO']*3)
        self.assertEqual(missing[1:4],['No tariff']*3)
