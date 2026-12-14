"""Normal report tests for one exact named-table product tariff copy."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_base_tier_pricing_demo import ABOVE, AT_TIER, EXCLUDED, FIRST, FLAT, OMITTED, write_months
from test_cost_coefficient_adjustment import AUDIT, EDITED, EXAMPLES, PAGE, REPLAY, ROOT, Fixture, months, product

REQUEST = EXAMPLES / 'copy-product-pricing-monthly.json'


class CopyFixture(Fixture):
    def __init__(self, root):
        self.root = root
        self.capture, self.config, self.mapping, self.activity = write_months(root, product_copy=True)


class CopyProductPricingTests(unittest.TestCase):
    def test_monthly_source_and_target_replay_effective_scope_and_mask(self):
        with TemporaryDirectory() as tmp:
            fixture = CopyFixture(Path(tmp))
            source_model = fixture.config.read_bytes()
            expected = json.loads(source_model)
            site = expected['evaluation_cost_tables'][FIRST]
            before, source = site[ABOVE], site[AT_TIER]
            site[ABOVE] = deepcopy(source)
            with ZipFile(fixture.run('before')) as baseline, ZipFile(fixture.run('after', request=REQUEST)) as changed:
                self.assertIn(b'Copy product pricing', changed.read(PAGE))
                self.assertIn(b'>Copy product pricing', changed.read('summary.html'))
                self.assertIn(b'Target before copy', changed.read(PAGE))
                self.assertEqual(changed.read('capacity.json'), baseline.read('capacity.json'))
                self.assertEqual(changed.read('intervals.csv'), baseline.read('intervals.csv'))
                old, new = months(baseline), months(changed)
                self.assertEqual(old[1], new[1])  # Renewal and the later usage month are untouched.
                self.assertEqual((new[0]['cost_table'], new[0]['currency']), (FIRST, 'DEMO'))
                for name, prior, after, peak in ((AT_TIER,'120','120','10'),(ABOVE,'108','123','11'),(FLAT,'7','7','10')):
                    with self.subTest(product=name):
                        a,b = (product(scope,'2024-01',name) for scope in (old,new))
                        self.assertEqual((a['charge'],b['charge']), (prior,after))
                        self.assertEqual(a['levels'][0][0], peak)
                        self.assertEqual(a['levels'],b['levels'])
                self.assertEqual(product(old,'2024-01',EXCLUDED), product(new,'2024-01',EXCLUDED))

                audit = json.loads(changed.read(AUDIT))
                self.assertEqual((audit['operation'], audit['pricing_rule_kind'], audit['target_before'], audit['target_after']),
                                 ('copy_product_pricing','base_plus_tier',before,source))
                self.assertEqual((audit['source_product'], audit['target_product'], audit['activation_months'], audit['changed']),
                                 (AT_TIER,ABOVE,['2024-01'],True))
                self.assertEqual(json.loads(changed.read(EDITED)), expected)
                model,replay = fixture.root/EDITED,fixture.root/REPLAY
                model.write_bytes(changed.read(EDITED))
                replay.write_bytes(changed.read(REPLAY))
                for i, inputs in enumerate(({'model':model}, {'request':replay}, {'model':model,'request':REQUEST})):
                    with ZipFile(fixture.run(f'replay{i}', **inputs)) as again:
                        self.assertEqual(months(again),new)
                        if i == 0:
                            self.assertNotIn(PAGE, again.namelist())
                        elif i == 1:
                            self.assertEqual(again.read(AUDIT),changed.read(AUDIT))
                        else:
                            self.assertFalse(json.loads(again.read(AUDIT))['changed'])
                self.assertIn('does not match the original model', fixture.run('bound-wrong-model', model=model, request=replay, fail=True))
                changed_request = json.loads(replay.read_bytes())
                changed_request['target_product'] = EXCLUDED
                self.assertIn('normalized adjustment',
                              fixture.run('bound-wrong-request',request=fixture.json('wrong.json',changed_request),fail=True))
            self.assertEqual(fixture.config.read_bytes(), source_model)
            with ZipFile(fixture.run('hidden', request=REQUEST, prices=False)) as masked, \
                    ZipFile(fixture.run('plain', prices=False)) as plain:
                self.assertFalse({PAGE,AUDIT,EDITED,REPLAY} & set(masked.namelist()))
                for name in ('capacity.json','summary.html','intervals.csv'):
                    self.assertEqual(masked.read(name),plain.read(name),name)

    def test_flat_known_zero_and_exact_tier_width_and_precision(self):
        with TemporaryDirectory() as tmp:
            fixture = CopyFixture(Path(tmp))
            config = json.loads(fixture.config.read_bytes())
            table = config['evaluation_cost_tables'][FIRST]
            table[FLAT] = {'flat_if_active':'0.000'}
            table[OMITTED] = {'flat_if_active':'4.275'}
            table[AT_TIER] = {'bands':[{'up_to':'8','rate':'10000000000000000000000000000.125'},
                                      {'up_to':'10','rate':'4.125'},
                                      {'up_to':None,'rate':'7.95'}]}
            table[ABOVE] = {'bands':[{'up_to':None,'rate':'1.5'}]}
            model = fixture.json('formats.json',config)
            with ZipFile(fixture.run('baseline',model=model)) as base:
                old = months(base)
            for kind, src, dst, start, finish in (
                ('flat',FLAT,OMITTED,'4.275','0.000'),
                ('tier_only',AT_TIER,ABOVE,'16.5','80000000000000000000000000017.200'),
            ):
                with self.subTest(kind=kind):
                    request = fixture.json('copy.json',dict(json.loads(REQUEST.read_bytes()),
                                                            source_product=src,target_product=dst))
                    with ZipFile(fixture.run(kind,model=model,request=request)) as result:
                        item = product(months(result),'2024-01',dst)
                        self.assertEqual(product(old,'2024-01',dst)['charge'],start)
                        self.assertEqual(item['charge'],finish)
                        self.assertEqual(json.loads(result.read(AUDIT))['pricing_rule_kind'],kind)
                        edited = json.loads(result.read(EDITED))
                        self.assertEqual(edited['evaluation_cost_tables'][FIRST][dst],table[src])
                        self.assertEqual(edited['products'],config['products'])

    def test_rejects_bad_selection_and_unsupported_rules_without_publishing(self):
        with TemporaryDirectory() as tmp:
            fixture = CopyFixture(Path(tmp))
            config = json.loads(fixture.config.read_bytes())
            choice = json.loads(REQUEST.read_bytes())
            with ZipFile(fixture.run('keep')) as existing:
                target = Path(existing.filename)
            old_bytes = target.read_bytes()
            bad = [
                ({'table':'Model tariffs'}, 'not the default'),
                ({'table':'Unknown table'}, 'existing named scenario'),
                ({'source_product':OMITTED}, 'has no tariff'),
                ({'target_product':'UNKNOWN'}, 'has no tariff'),
                ({'target_product':AT_TIER}, 'distinct source and target'),
                ({'target_product':FLAT}, 'same tariff kind'),
                ({'target_product':['ABOVE-TIER']}, 'nonblank exact model name'),
                ({'targets':[]}, 'pricing copy requires'),
            ]
            for change,message in bad:
                with self.subTest(change=change):
                    request = fixture.json('bad.json',dict(choice,**change))
                    self.assertIn(message,fixture.run('invalid',request=request,prices=False,fail=True))
            duplicate = fixture.root/'duplicate.json'
            duplicate.write_text(REQUEST.read_text().replace('"target_product"', '"target_product": "EXCLUDED", "target_product"'))
            self.assertIn('duplicate JSON key',fixture.run('invalid',request=duplicate,prices=False,fail=True))
            failed = subprocess.run([sys.executable, str(ROOT/'cost_analyzer.py'), str(fixture.capture),
                '--model', str(fixture.config), '--map', str(fixture.mapping), '--activity', str(fixture.activity),
                '--adjust-cost-coefficients', str(duplicate), '--out', str(target)], capture_output=True)
            self.assertEqual(failed.returncode, 2, failed.stderr)
            for operand, rule, message in (
                (ABOVE,{'bands':[{'up_to':None,'rate':'2'}]},'same tariff kind'),
                (ABOVE,{'bands':[{'up_to':None,'rate':'2','note':'not a pricing metric'}]}, 'only explicit upper bounds'),
                (ABOVE,{'flat_if_active':2.1},'plain decimal string or an exact integer'),
                (AT_TIER,{'bands':[{'up_to':None,'rate':'2','note':'do not copy me'}]}, 'only explicit upper bounds'),
            ):
                with self.subTest(message=message, operand=operand):
                    altered = deepcopy(config)
                    altered['evaluation_cost_tables'][FIRST][operand] = rule
                    model = fixture.json('altered.json',altered)
                    self.assertIn(message, fixture.run('invalid',model=model,request=REQUEST,prices=False,fail=True))
            self.assertEqual(target.read_bytes(),old_bytes)
