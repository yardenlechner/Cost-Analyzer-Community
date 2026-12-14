"""Native monthly WLM peak selection, evidence and safe comparisons."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_monthly_wlm_contributors_demo import write_inputs
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

ROOT=Path(__file__).resolve().parent
SELECT=ROOT/"examples/monthly-wlm-selection.json"
JSON="monthly-wlm-contributors.json"
CSV="monthly-wlm-contributors.csv"
PAGE="monthly-wlm-contributors.html"
INPUT="monthly-wlm-selection.json"


def by_name(data):
    return {row['workload']:row for row in data['rows']}


class MonthlyWlmTests(unittest.TestCase):
    def setUp(self):
        temporary=TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory=Path(temporary.name)

    def run_cli(self, name, fixture, *, selection=SELECT, prices=False, error=None):
        capture,model,mapping,activity=fixture
        output=self.directory/(name+'.zip')
        args=[sys.executable,str(ROOT/'cost_analyzer.py'),str(capture),'--model',str(model),
              '--map',str(mapping),'--activity',str(activity),'--out',str(output)]
        if selection is not None:
            args.extend(['--monthly-wlm-contributors',str(selection)])
        if prices:
            args.append('--show-prices')
        result=subprocess.run(args,capture_output=True,timeout=90)
        self.assertEqual(result.returncode,0 if error is None else 2,result.stderr)
        if error is not None:
            self.assertIn(error,result.stderr.decode())
        return output

    def new_request(self, **extra):
        file=self.directory/'request.json'
        file.write_text(json.dumps(dict(json.loads(SELECT.read_bytes()),**extra)))
        return file

    def test_default_and_alternate_actual_tied_windows_and_unchanged_raw_capacity(self):
        fixture=write_inputs(self.directory/'normal')
        with ZipFile(self.run_cli('base',fixture,selection=None,prices=True)) as base, \
                ZipFile(self.run_cli('wlm',fixture,prices=True)) as report:
            self.assertNotIn(JSON,base.namelist())
            self.assertIn(b'href="monthly-wlm-contributors.html"',report.read('summary.html'))
            for name in ('capacity.json','hourly-msu.json','intervals.csv'):
                self.assertEqual(base.read(name),report.read(name),name)
            self.assertEqual(document(base)[1]['monthly'],document(report)[1]['monthly'])
            data=json.loads(report.read(JSON))
            old,new=data['reference'],data['compared']
            self.assertEqual(data['comparison_status'],'comparable')
            self.assertEqual(old['tied_peak_hours'],['2024-02-01T22:00:00','2024-02-01T23:00:00'])
            self.assertEqual(new['tied_peak_hours'],['2024-02-02T00:00:00','2024-03-01T23:00:00'])
            self.assertEqual((old['billing_month'],new['billing_month']),('2024-04','2024-05'))
            self.assertEqual((float(old['raw_peak_msu']),float(new['raw_peak_msu'])),(100,120))
            self.assertEqual(new['window_start_local'],'2024-02-01T21:00:00')
            self.assertEqual(old['endpoint_eligible_lpars'],['ALPHA','BETA'])
            self.assertTrue(all(c['endpoint_scope_status']=='excluded_product_lpar'
                                and c['scope_status']=='outside_endpoint_roster' for c in old['cells'] if c['lpar']=='SPARE'))
            self.assertEqual((old['measured_scope_gp_seconds'],new['measured_scope_gp_seconds']),('168','168'))
            rows=by_name(data)
            self.assertEqual(set(rows),{'BATCH','ONLINE','ZERO'})
            for name,first,last,change,move in (('BATCH','120','48','-72',-1),('ONLINE','48','120','72',1),('ZERO','0','0','0',0)):
                row=rows[name]
                self.assertEqual((row['reference']['gp_seconds'],row['compared']['gp_seconds'],
                                  row['gp_seconds_change'],row['rank_move']),(first,last,change,move))
            self.assertEqual(rows['BATCH']['reference']['share_percent'],'71.428571429')
            self.assertEqual(rows['ZERO']['reference']['status'],'measured')
            records=list(csv.DictReader(io.StringIO(report.read(CSV).decode('utf-8-sig'))))
            self.assertEqual(records[0]['gp_seconds_change'],'-72')
            self.assertEqual(records[0]['reference_billing_month'],'2024-04')
            selected=self.directory/INPUT
            selected.write_bytes(report.read(INPUT))
            with ZipFile(self.run_cli('replay',fixture,selection=selected)) as replay:
                for name in (JSON,CSV,INPUT,PAGE):
                    self.assertEqual(report.read(name),replay.read(name),name)
        alternate=self.new_request(reference_peak_hour='2024-02-01T23:00:00',compared_peak_hour='2024-03-01T23:00:00')
        with ZipFile(self.run_cli('alternate',fixture,selection=alternate)) as report:
            data=json.loads(report.read(JSON)); rows=by_name(data)
            self.assertEqual(data['comparison_status'],'comparable')
            self.assertEqual([rows[k]['reference']['gp_seconds'] for k in ('BATCH','ONLINE')],['84','84'])
            self.assertEqual([rows[k]['reference']['rank'] for k in ('BATCH','ONLINE')],[1,1])
            self.assertEqual([rows[k]['compared']['gp_seconds'] for k in ('BATCH','ONLINE')],['16','48'])
        stored=self.directory/'alternate.zip'
        accepted=stored.read_bytes()
        invalid=self.new_request(reference_peak_hour='2024-02-01T21:00:00')
        self.run_cli('alternate',fixture,selection=invalid,error='actual tied raw peak')
        self.assertEqual(stored.read_bytes(),accepted)

    def test_withholds_change_for_missing_duplicate_clock_roster_and_identity(self):
        cases=(
          ('gap','Incomplete or unstable','missing_72_3'),
          ('duplicate','Incomplete or unstable','invalid_72_3'),
          ('clock','Incomplete or unstable','conflicting_service_clock'),
          ('definition','Incomplete or unstable','conflicting_service_definition'),
          ('unmeasured','Incomplete or unstable','measured'),
          ('machine','Conflicting recorded CPC or writer identity','measured'),
          ('eligibility','Different eligible LPAR-hour scopes','measured'),
          ('partial_month','Incomplete ordinary usage-month evidence','measured'),
        )
        for variant,reason,status in cases:
            with self.subTest(variant=variant):
                fixture=write_inputs(self.directory/variant,variant=variant)
                with ZipFile(self.run_cli(variant,fixture)) as report:
                    data=json.loads(report.read(JSON))
                    self.assertEqual(data['comparison_status'],'withheld')
                    self.assertIn(reason,' · '.join(data['withheld_reasons']))
                    self.assertTrue(all(row['gp_seconds_change'] is None and row['rank_move'] is None for row in data['rows']))
                    cell=next(c for c in data['compared']['cells'] if c['lpar']=='ALPHA' and c['relative_hour']==3)
                    self.assertEqual(cell['capture_status'],status)
                    if variant in {'gap','duplicate','clock','definition','unmeasured'}:
                        row=by_name(data)['ZERO']
                        self.assertIsNone(row['compared']['gp_seconds'])
                        self.assertEqual(row['compared']['known_gp_seconds'],'0')
                        self.assertEqual(row['reference']['gp_seconds'],'0')
                    if variant in {'machine','eligibility','partial_month'}:
                        self.assertIsNotNone(by_name(data)['BATCH']['compared']['gp_seconds'])
                    if variant=='definition':
                        self.assertIsNone(cell['service_definition'])
                    if variant=='eligibility':
                        earlier=next(c for c in data['compared']['cells'] if c['lpar']=='BETA' and c['relative_hour']==2)
                        self.assertEqual(earlier['scope_status'],'excluded_product_lpar')
                        self.assertEqual(earlier['endpoint_scope_status'],'eligible')

    @unittest.skipUnless(os.environ.get('COST_ANALYZER_TEST_BROWSER'), 'requires browser acceptance')
    def test_capacity_view_filters_csv_and_exports_exact_tie_selection(self):
        fixture=write_inputs(self.directory/'browser')
        with ZipFile(self.run_cli('report',fixture)) as report:
            summary=report.read('summary.html').decode()
            page=report.read(PAGE).decode()
            expected=report.read(CSV).decode('utf-8').splitlines(keepends=True)
        follow = """<script>document.querySelector('a[href="monthly-wlm-contributors.html"]').click()</script>"""
        probe = """<script>
const filter=document.querySelector('#wlm-filter'); filter.value='1';filter.dispatchEvent(new Event('change'));
const selected=[...document.querySelectorAll('#wlm-grid tbody tr:not([hidden])')].map(r=>r.cells[0].textContent);
const csv=decodeURIComponent(document.querySelector('#wlm-csv').href.split(',').slice(1).join(','));
const tie=document.querySelector('#wlm-reference-tie');tie.value='2024-02-01T23:00:00';tie.dispatchEvent(new Event('change'));
const replay=JSON.parse(decodeURIComponent(document.querySelector('#wlm-revised').href.split(',').slice(1).join(',')));
fetch('/result',{method:'POST',body:JSON.stringify({selected,csv,replay})});
</script>"""
        got=run_browser_page(summary+follow,os.environ['COST_ANALYZER_TEST_BROWSER'],{'/'+PAGE:page+probe})
        self.assertEqual(got.get('selected'),['PLEX / MONTHLY / ONLINE'],got)
        self.assertEqual(got['csv'],expected[0]+expected[2])
        self.assertEqual(got['replay']['reference_peak_hour'],'2024-02-01T23:00:00')
        self.assertEqual(got['replay']['compared_peak_hour'],'2024-02-02T00:00:00')
