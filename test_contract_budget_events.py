"""Dated budget replacements through the normal priced reports and ledger replay."""
import base64
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from contract import evaluate, forecast, report, variance_csv
from test_contract_variance import BUDGET, CAPTURE, CONFIG, EX, MAP, MODEL, ROOT, csv_rows, unknown_june
from test_product_export_browser import run_browser_page

EVENT_CONFIG = EX/'demo-contract-budget-events.json'


def priced_command(output, model=MODEL, budget=BUDGET, config=EVENT_CONFIG, prices=True):
    cmd = [sys.executable, str(ROOT/'cost_analyzer.py'), str(CAPTURE), '--model', str(model), '--map', str(MAP),
           '--out', str(output), '--contract', str(config), '--budget', str(budget)]
    return cmd + (['--show-prices'] if prices else [])


def run_priced(output, **kwargs):
    subprocess.run(priced_command(output, **kwargs), check=True, capture_output=True)
    return ZipFile(output)


def context(first='2024-11'):
    return dict(currency='USD', solution='DevTest', first_billing_month=first)


def cross_year():
    rows = []
    for i in range(12):
        year, month = divmod(2024*12 + 10 + i,12)
        label = date(year,month+1,1).isoformat()[:7]
        actual, projected = (
            ('0',''), ('92',''), ('','0'), ('120',''), ('',''), ('','160'), ('70',''),
        )[i] if i < 7 else ('','80')
        rows.append(dict(billing_month=label,budget=str(70+20*i),actual_charge=actual,projected_charge=projected,
                         consumed_msu='90' if i<3 else ''))
    return rows


def event(month, value, label=None):
    row = dict(effective_billing_month=month, monthly_budget=value)
    if label is not None:
        row['label'] = label
    return row


class ContractBudgetEventsTests(unittest.TestCase):
    def test_checked_in_demo_and_mixed_source_gap_recalculate_only_budget(self):
        legacy = report(CONFIG,BUDGET)
        actual = report(EVENT_CONFIG,BUDGET)
        self.assertEqual([value['effective_billing_month'] for value in actual['budget_change_events']],
                         ['2025-04','2025-07'])
        for before, after in zip(legacy['months'][:3],actual['months'][:3]):
            self.assertEqual({key: after[key] for key in before},before)
            self.assertIsNone(after['budget_event_effective_billing_month'])
        for before, after in zip(legacy['months'],actual['months']):
            for key in ('variance','cumulative_variance','charge','status'):
                expected_key = {'variance':'baseline_variance','cumulative_variance':'cumulative_baseline_variance'}.get(key,key)
                self.assertEqual(after[expected_key],before[key])
        december = csv_rows(variance_csv(actual))[-1]
        self.assertEqual([december[k] for k in ('cumulative_charge','cumulative_baseline_budget','cumulative_budget',
                         'cumulative_baseline_variance','cumulative_variance')],['945','900','894.00','45','51.00'])
        april, july = actual['months'][3],actual['months'][6]
        self.assertEqual([str(april[key]) for key in ('budget','variance','cumulative_budget','cumulative_variance')],
                         ['82.50','-2.50','307.50','-2.50'])
        self.assertEqual([str(july[key]) for key in ('budget','variance','cumulative_budget','cumulative_variance')],
                         ['70.25','9.75','542.75','2.25'])
        self.assertEqual((july['baseline_budget'],july['cumulative_baseline_budget'],july['budget_event_effective_billing_month']),
                         (75,525,'2025-07'))
        self.assertEqual([str(actual[key]) for key in ('baseline_budget','budget_change','budget','contract_variance')],
                         ['900','-6.00','894.00','51.00'])
        for key in ('observed_consumption_months','estimated_annual_consumption','projected_overage_charge','known_charge_total'):
            self.assertEqual(actual[key],legacy[key])
        with TemporaryDirectory() as temp:
            missing = report(EVENT_CONFIG,unknown_june(Path(temp)/'missing.csv'))
        june, july = missing['months'][5:7]
        self.assertEqual([str(june[key]) for key in ('budget','cumulative_budget')],['82.50','472.50'])
        self.assertEqual((june['status'],june['variance'],july['cumulative_charge_status']),('unknown',None,'unknown'))
        self.assertEqual((str(july['variance']),str(july['cumulative_budget']),july['cumulative_variance']),('9.75','542.75',None))
        self.assertEqual((missing['known_charge_total'],missing['contract_variance']),(865,None))
        exported = csv_rows(variance_csv(missing))
        for row in exported[5:]:
            self.assertEqual((row['cumulative_baseline_variance'],row['cumulative_variance']),('',''))
        self.assertEqual((exported[5]['baseline_variance'],exported[6]['baseline_variance']),('','5'))
        july_csv = exported[6]
        self.assertEqual((july_csv['budget'],july_csv['baseline_budget'],july_csv['cumulative_variance'],july_csv['charge_status']),
                         ('70.25','75','','projected'))

    def test_unsorted_cross_year_events_zero_budgets_and_activity_sources(self):
        cfg = context()
        cfg['budget_change_events'] = [event('2025-07','90.75'),event('2025-01','100.25'),event('2025-04',0)]
        result = forecast(cfg,cross_year())
        november, december, january, february, march, april = result['months'][:6]
        self.assertEqual((november['actual_charge'],november['status'],november['budget'],november['variance']),(0,'actual',70,-70))
        self.assertEqual((december['budget'],december['cumulative_variance']),(90,-68))
        self.assertEqual((january['projected_charge'],january['status'],str(january['budget']),str(january['cumulative_variance'])),
                         (0,'projected','100.25','-168.25'))
        self.assertEqual((february['status'],february['cumulative_charge_status'],str(february['cumulative_variance'])),
                         ('actual','projected','-148.50'))
        self.assertIsNone(march['cumulative_charge'])
        self.assertEqual((april['baseline_budget'],april['budget'],april['variance'],str(april['cumulative_budget'])),
                         (170,0,160,'460.75'))
        self.assertIsNone(april['cumulative_variance'])
        self.assertEqual(april['cumulative_missing_billing_months'],['2025-03'])
        self.assertEqual([x['effective_billing_month'] for x in result['budget_change_events']],['2025-01','2025-04','2025-07'])
        self.assertEqual((str(result['budget']),result['baseline_budget'],result['observed_consumption_months'],result['estimated_annual_consumption']),
                         ('823.75',2160,3,1080))
        self.assertEqual(cfg['budget_change_events'][0]['effective_billing_month'],'2025-07')
        # The first and final contract billing months are legal inclusive boundaries.
        bounded = forecast(dict(context(),budget_change_events=[event('2024-11','71'),event('2025-10','7')]),cross_year())
        self.assertEqual([row['budget'] for row in bounded['months']],[71]*11+[7])

    def test_event_validation_exact_precision_and_formula_safe_csv_labels(self):
        invalid = [(None,'must be a list'),
                   ([event('2025-1','90')],'valid YYYY-MM'), ([event('2025-01',True)],'nonnegative decimal'),
                   ([event('2025-01',12.3)],'nonnegative decimal'), ([event('2025-01','Infinity')],'nonnegative decimal'),
                   ([event('2025-11','90')],'outside the contract'), ([event('2024-10','90')],'outside the contract'),
                   ([event('2025-01','-5')],'nonnegative decimal'), ([event('2025-01','90',' ')],'label must be nonempty'),
                   ([event('2025-01','90'),event('2025-01','80')],'duplicate budget event'),
                   ([dict(event('2025-01','90'),currency='EUR')],'each budget change')]
        for events,error in invalid:
            with self.subTest(events=events), self.assertRaisesRegex(ValueError,error):
                forecast(dict(context(),budget_change_events=events),cross_year())
        large = '100000000000000000000000000000000000000.01'
        rows = cross_year()
        for row in rows:
            row.update(budget=large,actual_charge=large,projected_charge='')
        changed = forecast(dict(context(),budget_change_events=[event('2025-01',large[:-1]+'2','=FORMULA <b>')]),rows)
        self.assertEqual(changed['months'][2]['variance'],Decimal('-0.01'))
        self.assertEqual(changed['months'][-1]['cumulative_variance'],Decimal('-0.10'))
        self.assertEqual(csv_rows(variance_csv(changed))[2]['budget_event_label'],"'=FORMULA <b>")
        for row in rows:
            row.update(budget='1e-1000030',actual_charge='1e-1000029')
        with self.assertRaisesRegex(ValueError,'supported exact budget variance range'):
            forecast(dict(context(),budget_change_events=[event('2024-11','1e-1000030')]),rows)

    def test_price_gate_archive_replay_binding_and_legacy_noop(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            model = path/'bmc.json'
            original = json.loads(MODEL.read_text())
            original.update(usage_period='bmc',billing_months={'2025-01':'2025-07'})
            model.write_text(json.dumps(original))
            blocked = subprocess.run(priced_command(path/'hidden.zip',model=model,prices=False),capture_output=True,text=True)
            self.assertNotEqual(blocked.returncode,0)
            self.assertIn('enable --show-prices',blocked.stderr)
            self.assertFalse((path/'hidden.zip').exists())
            contract_file, replay = path/'contract.html', path/'replay.json'
            with run_priced(path/'changed.zip',model=model) as archive:
                encoded = archive.read('contract-replay.json')
                replay.write_bytes(encoded)
                self.assertEqual(json.loads(encoded)['budget_input_sha256'],sha256(BUDGET.read_bytes()).hexdigest())
                original_report = archive.read('contract.json')
                original_csv = archive.read('contract-variance.csv')
                contract_file.write_bytes(archive.read('contract.html'))
                self.assertIn(b'href="contract.html"',archive.read('summary.html'))
                self.assertEqual(json.loads(archive.read('input-digests.json'))['budget_sha256'],
                                 json.loads(original_report)['budget_input_sha256'])
                self.assertEqual(json.loads(original_report)['months'][3]['budget'],'82.50')
                self.assertIn(b'download="contract-replay.json"',contract_file.read_bytes())
            with run_priced(path/'replay.zip',model=model,config=replay) as archive:
                self.assertEqual(archive.read('contract.json'),original_report)
                self.assertEqual(archive.read('contract-variance.csv'),original_csv)
                self.assertEqual(archive.read('contract-replay.json'),encoded)
            standalone = subprocess.run([sys.executable,str(ROOT/'contract.py'),str(replay),str(BUDGET),
                                         '--replay-out',str(path/'standalone-replay.json')],check=True,capture_output=True)
            self.assertEqual(json.loads(standalone.stdout),json.loads(original_report))
            self.assertEqual((path/'standalone-replay.json').read_bytes(),encoded)
            mismatched = subprocess.run(priced_command(path/'wrong.zip',model=model,config=replay,
                                                       budget=unknown_june(path/'gap.csv')),capture_output=True,text=True)
            self.assertNotEqual(mismatched.returncode,0)
            self.assertIn('SHA-256 mismatch',mismatched.stderr)
            self.assertFalse((path/'wrong.zip').exists())
            with self.assertRaisesRegex(ValueError,'changed while building'):
                evaluate(EVENT_CONFIG,BUDGET,source_digests=dict(contract_sha256='wrong',budget_sha256=sha256(BUDGET.read_bytes()).hexdigest()))
            legacy = path/'empty-events.json'
            legacy.write_text(json.dumps(dict(json.loads(CONFIG.read_text()),budget_change_events=[])))
            with run_priced(path/'legacy.zip',config=CONFIG) as unchanged, run_priced(path/'empty.zip',config=legacy) as empty:
                for name in ('contract.html','contract.json','contract-variance.csv'):
                    self.assertEqual(unchanged.read(name),empty.read(name))
                for item in (unchanged,empty):
                    self.assertNotIn('contract-replay.json',item.namelist())

    @unittest.skipUnless(os.environ.get('COST_ANALYZER_TEST_BROWSER'),'requires Chromium acceptance')
    def test_normal_report_clicks_effective_month_and_downloads_both_formats(self):
        with TemporaryDirectory() as temp, run_priced(Path(temp)/'events.zip') as archive:
            summary, page = (archive.read(name).decode() for name in ('summary.html','contract.html'))
            exports = {name:archive.read(name) for name in ('contract-variance.csv','contract-replay.json')}
        entry = '<script>document.querySelector(\'a[href="contract.html"]\').click()</script>'
        probe = '''<script>
(async () => {
 document.getElementById('to-date-button').click();
 document.querySelector('#budget-events + p + div a[href="#billing-2025-04"]').click();
 const status = document.activeElement.id;
 const data = [...document.activeElement.querySelectorAll('td')].map(x => x.textContent);
 const rows = [...document.querySelectorAll('#budget-events + p + div tbody tr')].length;
 const transfers = await Promise.all([...document.querySelectorAll('[download]')].map(async a => {
   const bytes = new Uint8Array(await (await fetch(a.href)).arrayBuffer());
   a.click(); return [a.download,btoa(String.fromCharCode(...bytes))];
 }));
 const point = document.querySelector('#to-date-chart a[href="#billing-2025-04"] title').textContent;
 await fetch('/result',{method:'POST',body:JSON.stringify({status,data,rows,transfers,point})});
})();
</script>'''
        got = run_browser_page(summary+entry,os.environ['COST_ANALYZER_TEST_BROWSER'],{'/contract.html':page+probe})
        self.assertEqual(got['status'],'billing-2025-04')
        self.assertEqual(got['rows'],2)
        self.assertEqual(got['data'],['82.50','—','80','Projected','-2.50','307.50','305','-2.50','Includes projections','None',
                                      '75','+7.50','300','2025-04 · April budget revision'])
        self.assertEqual(got['point'],'2025-04 · Includes projections · -2.50 DEMO')
        self.assertEqual({name:base64.b64decode(data) for name,data in got['transfers']},exports)
