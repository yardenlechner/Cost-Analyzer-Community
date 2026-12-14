"""Normal CLI, exact selection, price gating and model-alone replay acceptance."""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_base_tier_pricing_demo import ABOVE, AT_TIER, EXCLUDED, FIRST, FLAT, NEXT, OMITTED, write_months
from test_mvm_monthly import document

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT/'examples'
REQUEST = EXAMPLES/'cost-coefficients-monthly.json'
REPLAY = 'cost-coefficients-input.json'
EDITED = 'adjusted-cost-model.json'
AUDIT = 'cost-coefficients.json'
PAGE = 'cost-coefficients.html'


class Fixture:
    def __init__(self, root):
        self.root = root
        self.capture, self.config, self.mapping, self.activity = write_months(root)

    def run(self, name, *, request=None, model=None, prices=True, fail=False):
        output = self.root/(name+'.zip')
        cmd = [sys.executable, str(ROOT/'cost_analyzer.py'), str(self.capture), '--map', str(self.mapping),
               '--model', str(model or self.config), '--activity', str(self.activity), '--out', str(output)]
        if request is not None:
            cmd += ['--adjust-cost-coefficients', str(request)]
        result = subprocess.run(cmd+(['--show-prices'] if prices else []), text=True, capture_output=True, timeout=30)
        if fail:
            if result.returncode == 0 or output.exists():
                raise AssertionError(result)
            return result.stderr
        if result.returncode:
            raise AssertionError(result)
        return output

    def json(self, name, data):
        destination = self.root/name
        destination.write_text(json.dumps(data))
        return destination


def months(archive):
    return document(archive)[1]['monthly']


def product(scope, month, name):
    return next(r for m in scope if m['usage']==month for r in m['rows'] if r['cpc']=='CPC-A' and r['product']==name)


class CostCoefficientTests(unittest.TestCase):
    def test_cli_selected_prices_bound_and_saved_model_replay(self):
        with TemporaryDirectory() as temp:
            fixture = Fixture(Path(temp))
            source = fixture.config.read_bytes()
            with ZipFile(fixture.run('baseline')) as baseline, ZipFile(fixture.run('edited', request=REQUEST)) as edited:
                old, new = months(baseline), months(edited)
                self.assertIn(b'href="cost-coefficients.html"', edited.read('summary.html'))
                self.assertIn(b'12.5% change', edited.read(PAGE))
                self.assertEqual(edited.read('capacity.json'), baseline.read('capacity.json'))
                self.assertEqual(edited.read('intervals.csv'), baseline.read('intervals.csv'))
                self.assertEqual(json.loads(edited.read('input-digests.json'))['activity_sha256'],
                                 sha256(fixture.activity.read_bytes()).hexdigest())
                self.assertEqual(new[1], old[1])  # February's activation, model and prices are unchanged.
                self.assertEqual(new[0]['currency'], 'DEMO')
                self.assertEqual(new[0]['cost_table'], FIRST)
                for name, before, expected in ((AT_TIER, '120', '135'), (ABOVE, '123', '123.375'), (FLAT, '7', '7.875')):
                    old_item, new_item = product(old, '2024-01', name), product(new, '2024-01', name)
                    self.assertEqual(Decimal(old_item['charge']), Decimal(before))
                    self.assertEqual(Decimal(new_item['charge']), Decimal(expected))
                    self.assertEqual(old_item['levels'], new_item['levels'])
                row = product(new,'2024-01',AT_TIER)
                self.assertEqual(tuple(Decimal(row[k]) for k in ('base_charge','usage_charge','marginal')),
                                 (Decimal('112.5'),Decimal('22.5'),Decimal('3')))
                self.assertEqual(product(new, '2024-01', EXCLUDED), product(old, '2024-01', EXCLUDED))
                replaced = json.loads(source)
                table = replaced['evaluation_cost_tables'][FIRST]
                table[AT_TIER]['base_if_active'] = '112.5'
                table[AT_TIER]['bands'][0]['rate'] = '2.25'
                table[ABOVE]['bands'][1]['rate'] = '3.375'
                table[FLAT]['flat_if_active'] = '7.875'
                self.assertEqual(json.loads(edited.read(EDITED)), replaced)
                audit = json.loads(edited.read(AUDIT))
                self.assertEqual((audit['table'],audit['currency'],audit['percentage'],audit['factor'],audit['activation_months']),
                                 (FIRST,'DEMO','12.5','1.125',['2024-01']))
                self.assertEqual({(r['product'],r['coefficient'],r.get('up_to')):(r['before'],r['after']) for r in audit['changes']},
                    {(AT_TIER,'base_if_active',None):('100','112.5'), (AT_TIER,'rate','10'):('2','2.25'),
                     (ABOVE,'rate',None):('3','3.375'), (FLAT,'flat_if_active',None):('7','7.875')})
                saved, replay = fixture.root/EDITED, fixture.root/REPLAY
                saved.write_bytes(edited.read(EDITED))
                replay.write_bytes(edited.read(REPLAY))
                self.assertEqual(fixture.config.read_bytes(), source)
                for kwargs in ({'request':replay}, {'model':saved}):
                    with ZipFile(fixture.run('reproduced', **kwargs)) as again:
                        self.assertEqual(months(again), new)
                        self.assertEqual(json.loads(again.read('input-digests.json'))['model_sha256'], audit['adjusted_model_sha256'])
                        if 'model' in kwargs:
                            self.assertNotIn(PAGE,again.namelist())
                        else:
                            self.assertEqual(edited.read(AUDIT),again.read(AUDIT))
                self.assertIn('does not match the original model', fixture.run('reapplied', request=replay, model=saved, fail=True))
                changed = json.loads(replay.read_bytes())
                changed['percentage'] = '13'
                self.assertIn('normalized adjustment', fixture.run('changed-edit', request=fixture.json('wrong.json',changed), fail=True))
                changed = json.loads(replay.read_bytes())
                changed['percentage'] = '+12.500'
                changed['targets'].reverse()
                with ZipFile(fixture.run('equiv', request=fixture.json('equiv.json',changed))) as equivalent:
                    self.assertEqual(edited.read(AUDIT),equivalent.read(AUDIT))
                    self.assertEqual(edited.read(REPLAY),equivalent.read(REPLAY))
            with ZipFile(fixture.run('hidden',request=REQUEST,prices=False)) as hidden, ZipFile(fixture.run('plain',prices=False)) as plain:
                for member in (AUDIT,EDITED,REPLAY,PAGE):
                    self.assertNotIn(member,hidden.namelist())
                self.assertEqual(hidden.read('summary.html'), plain.read('summary.html'))
                self.assertEqual(hidden.read('capacity.json'), plain.read('capacity.json'))

    def test_decrease_zero_percent_and_full_decrease(self):
        with TemporaryDirectory() as temp:
            fixture = Fixture(Path(temp))
            original = json.loads(fixture.config.read_bytes())
            with ZipFile(fixture.run('baseline')) as z:
                baseline = months(z)
            for percent, charge, flat, marginal in (('-10','108','6.3','3'), ('0','120','7','3'), ('-100','0','0','3')):
                with self.subTest(percent=percent):
                    selected = json.loads(REQUEST.read_bytes())
                    selected['percentage'] = percent
                    path = fixture.json('edit.json', selected)
                    with ZipFile(fixture.run('change', request=path)) as z:
                        actual = months(z)
                        self.assertEqual(actual[1], baseline[1])
                        row = product(actual,'2024-01',AT_TIER)
                        self.assertEqual(Decimal(row['charge']),Decimal(charge))
                        self.assertEqual(Decimal(product(actual,'2024-01',FLAT)['charge']),Decimal(flat))
                        self.assertEqual(Decimal(row['marginal']),Decimal(marginal))  # The final rate is not selected.
                        table = json.loads(z.read(EDITED))
                        if percent == '0':
                            self.assertEqual(table,original)
                            self.assertEqual(actual,baseline)
                        if percent == '-100':
                            self.assertEqual(table['evaluation_cost_tables'][FIRST][AT_TIER]['bands'][0]['rate'],'0')
                            self.assertEqual(table['evaluation_cost_tables'][FIRST][AT_TIER]['bands'][1]['rate'],'3')

    def test_long_legacy_tier_and_repeated_activation_edited_exactly(self):
        with TemporaryDirectory() as temp:
            fixture = Fixture(Path(temp))
            original = json.loads(fixture.config.read_bytes())
            original['evaluation_cost_tables'][FIRST][OMITTED] = {'bands':[{'up_to':'10','rate':'12345678901234567890123456789.125'},
                                                                         {'up_to':None,'rate':'3'}]}
            original['monthly_cost_table_events']['2024-02'] = FIRST
            original['monthly_cost_table_events']['2024-03'] = NEXT
            model = fixture.json('legacy.json',original)
            selector = dict(schema='workbench-cost-coefficients-v1',table=FIRST,percentage='12.5',
                            targets=[dict(product=OMITTED,coefficient='rate',up_to=10)])
            path = fixture.json('legacy-edit.json',selector)
            with ZipFile(fixture.run('output',request=path,model=model)) as z:
                new = months(z)
                row = json.loads(z.read(AUDIT))['changes'][0]
                self.assertEqual(row['after'], '13888888763888888876388888887.765625')
                self.assertEqual(product(new,'2024-01',OMITTED)['charge'],'138888887638888888763888888877.656250')
                self.assertEqual(product(new,'2024-02',OMITTED)['charge'],'138888887638888888763888888880.656250')
                self.assertEqual(product(new,'2024-02',OMITTED)['marginal'],'3.000000')
                self.assertEqual(json.loads(z.read(AUDIT))['activation_months'],['2024-01','2024-02'])
                saved = fixture.root/EDITED
                saved.write_bytes(z.read(EDITED))
            with ZipFile(fixture.run('reproduced',model=saved)) as z:
                self.assertEqual(months(z),new)

    def test_invalid_edit_never_publishes(self):
        with TemporaryDirectory() as temp:
            fixture = Fixture(Path(temp))
            tests = [
                ({'percentage':'-100.0001'}, 'negative'),
                ({'percentage':True}, 'plain decimal'),
                ({'percentage':0.1}, 'plain decimal'),
                ({'percentage':'NaN'}, 'plain decimal'),
                ({'table':'Model tariffs'}, 'not the default'),
                ({'table':'unknown'}, 'existing named'),
                ({'targets':[]}, 'at least one'),
                ({'targets':[{'product':OMITTED,'coefficient':'rate','up_to':None}]}, 'has no tariff'),
                ({'targets':[{'product':AT_TIER,'coefficient':'rate','up_to':'11'}]}, 'not present'),
                ({'targets':[{'product':AT_TIER,'coefficient':'flat_if_active'}]}, 'not present'),
                ({'targets':[{'product':AT_TIER,'coefficient':'rate','up_to':'10'},
                             {'product':AT_TIER,'coefficient':'rate','up_to':'10.00'}]}, 'duplicate selected'),
            ]
            for replacement, error in tests:
                with self.subTest(replacement=replacement):
                    request = dict(json.loads(REQUEST.read_bytes()),**replacement)
                    self.assertIn(error,fixture.run('invalid',request=fixture.json('bad.json',request),fail=True))
            raw = fixture.root/'duplicate-source.json'
            raw.write_text(fixture.config.read_text().replace('"currency": "DEMO",','"currency": "USD", "currency": "DEMO",'))
            self.assertIn('duplicate JSON key',fixture.run('bad-model',request=REQUEST,model=raw,fail=True))

    def test_export_preserves_original_source_scope_for_a_separate_no89_import(self):
        from test_no89_commands import MODEL, PRODUCT, cli
        with TemporaryDirectory() as temp:
            root = Path(temp)
            original = json.loads(MODEL.read_bytes())
            original['evaluation_cost_tables'] = {FIRST:{PRODUCT:{'flat_if_active':'20'}}}
            original['monthly_cost_table_events'] = {'2025-01':FIRST}
            source = root/'source.json'
            source.write_text(json.dumps(original))
            edit = root/'edit.json'
            edit.write_text(json.dumps(dict(schema='workbench-cost-coefficients-v1', table=FIRST, percentage='10',
                                            targets=[dict(product=PRODUCT,coefficient='flat_if_active')])))
            path = root/'edited.zip'
            result = cli(path, model=source, more=('--show-prices','--adjust-cost-coefficients',str(edit)))
            self.assertEqual(result.returncode,0,result.stderr)
            saved = root/EDITED
            with ZipFile(path) as edited:
                saved.write_bytes(edited.read(EDITED))
                expected = json.loads(source.read_bytes())
                expected['evaluation_cost_tables'][FIRST][PRODUCT]['flat_if_active'] = '22'
                self.assertEqual(json.loads(saved.read_bytes()),expected)
                copied = root/'replayed.zip'
                result = cli(copied, model=saved, more=('--show-prices',))
                self.assertEqual(result.returncode,0,result.stderr)
                with ZipFile(copied) as replayed:
                    self.assertEqual(edited.read('product-audit.csv'),replayed.read('product-audit.csv'))
                    self.assertEqual(edited.read('capacity.json'),replayed.read('capacity.json'))
                    self.assertEqual(months(edited),months(replayed))
