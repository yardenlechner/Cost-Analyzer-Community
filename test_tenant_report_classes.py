"""Native tenant report-class evidence through the ordinary product window."""
import base64
from collections import Counter
import csv
from io import StringIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_tenant_report_classes import write_inputs
from examples.make_product_jobs import A, B, PRODUCT
from framing import normalize
from smf70 import iter_records
from smf72 import parse_record as parse_wlm
from smf89 import rows as registrations
from tenant_report_classes import Capture
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EX = ROOT/'examples'
INPUTS = tuple(EX/name for name in ('tenant-report-classes.rdw','tenant-report-classes-model.json','tenant-report-classes-map.csv'))


def cli(output, *, binary=INPUTS[0], opt_in=True, window='2025-01-10T14:00:00'):
    args = [sys.executable,str(ROOT/'cost_analyzer.py'),str(binary),'--model',str(INPUTS[1]),'--map',str(INPUTS[2]),
            '--derive-profiles','--peak-jobs','--job-hour',window,'--out',str(output)]
    return args+(['--tenant-report-classes'] if opt_in else [])


def report(output, **options):
    subprocess.run(cli(output,**options),check=True,capture_output=True)
    return ZipFile(output)


def selected(archive, product=PRODUCT, hour=None):
    entries = json.loads(archive.read('product-job-windows.json'))
    scope = next(entry for entry in entries if entry['product']==product)
    page = scope if hour is None else next(row for row in scope['interval_windows'] if row['hour']==hour)
    return page['html'],json.loads(archive.read(page['json']))


def evidence_row(evidence, hour, lpar, name):
    return next(row for row in evidence['rows'] if (row['hour_local'],row['lpar'],row['tenant_class'])==
                (f'2025-01-10T{hour:02}:00:00',lpar,name))


def rewrite(path, edit):
    with INPUTS[0].open('rb') as source,path.open('wb') as output:
        for raw in iter_records(source):
            record = edit(raw)
            if record is not None:
                output.write(record)
    return path


class TenantReportClassTests(unittest.TestCase):
    def test_real_cli_exact_scope_nonaddition_complete_zero_and_missing(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            regenerated = write_inputs(path/'regen')
            self.assertEqual([p.read_bytes() for p in regenerated], [p.read_bytes() for p in INPUTS])
            with report(path/'new.zip') as archive, report(path/'old.zip',opt_in=False) as old:
                for name in ('capacity.json','gp-control.json','hourly-workloads.csv','gp-importance.csv'):
                    self.assertEqual(archive.read(name),old.read(name),name)
                raw = json.loads(archive.read('gp-control.json'))
                baseline = next(h for h in raw['hours'] if h['lpar']==A and 'T09:' in h['hour_local'])
                self.assertEqual((baseline['captured_gp_seconds'],baseline['captured_million_su']),('120','18'))
                classes = baseline['breakdowns']
                self.assertEqual([(r['name'],r['gp_seconds']) for r in classes['service_class']],[('AUX','80'),('ONLINE','40')])
                self.assertEqual([(r['name'],r['gp_seconds']) for r in classes['report_class']],[('AUXRPT','100')])
                self.assertNotIn('tenant_report_classes',selected(old)[1])
                self.assertFalse(any('tenant-report-classes.csv' in name for name in old.namelist()))
                page, scoped = selected(archive)
                self.assertEqual((scoped['selected_hour'],scoped['active_lpars']),('2025-01-10T11:00:00',[A,B]))
                self.assertIn(b'View Tenant Report Class observations',archive.read(page))
                evidence = scoped['tenant_report_classes']
                self.assertEqual(evidence['status'],'available')
                self.assertEqual(evidence_row(evidence,8,A,None)['scope_status'],'inactive_product_lpar')
                self.assertEqual(evidence_row(evidence,10,B,None)['scope_status'],'excluded_product_lpar')
                values=('observation_status','gp_seconds','million_su','known_gp_seconds','known_million_su')
                for member,hour,expected in [(A,9,('measured','40','6','40','6')),
                                             (B,9,('partial',None,None,'10','1')),
                                             (A,10,('missing',None,None,None,None)),
                                             (A,11,('measured','0','0','0','0'))]:
                    row = evidence_row(evidence,hour,member,'AUX')
                    self.assertEqual(tuple(row[key] for key in values),expected)
                    self.assertEqual(row['service_definition'],'DEF1')
                    self.assertEqual(row['policy'],'POLICY')
                row = evidence_row(evidence,9,B,'AUX')
                self.assertEqual((row['expected_intervals'], row['measured_intervals'],row['missing_intervals'],row['unusable_intervals']),
                                 (4,2,1,1))
                self.assertEqual([r['status'] for r in row['intervals']],['measured','unusable','measured','missing'])
                self.assertEqual(row['hour_utc'],'2025-01-10T07:00:00+00:00')
                csv_rows = list(csv.DictReader(StringIO(archive.read(evidence['export']).decode('utf-8-sig'))))
                self.assertEqual(len(csv_rows),len(evidence['rows']))
                self.assertEqual(evidence_row(dict(rows=csv_rows),11,A,'AUX')['gp_seconds'],'0')
                self.assertEqual(evidence_row(dict(rows=csv_rows),10,A,'AUX')['gp_seconds'],'')
                other = selected(archive,'DEMO-DECLARED','2025-01-10T14:00:00')[1]
                self.assertEqual(evidence_row(other['tenant_report_classes'],11,A,'AUX')['observation_status'],'measured')
                later = selected(archive,hour='2025-01-10T14:00:00')[1]
                self.assertEqual(later['active_lpars'],[B])
                self.assertEqual({row['lpar'] for row in later['tenant_report_classes']['rows']},{B})
                self.assertEqual(evidence_row(later['tenant_report_classes'],12,B,None)['scope_status'],'inactive_product_lpar')
                inactive = selected(archive,'NEVER')[1]['tenant_report_classes']
                self.assertEqual((inactive['status'],inactive['rows']),('unavailable_product_window',[]))
                self.assertNotIn('export',inactive)

    def test_rejects_local_clock_definition_and_duplicate_even_at_same_utc(self):
        def contradictory(row):
            decoded = parse_wlm(row) if row[5]==72 else []
            if not decoded:
                return row
            first = decoded[0]
            if (first['sid'],first['class_type']) != ('DM01','tenant_report') or 'T09:' not in first['interval_start_local']:
                return row
            row = bytearray(row)
            minute = first['interval_start_local'][14:16]
            product, wlm, period = (struct.unpack_from('>I',row,at)[0] for at in (28,36,60))
            if minute == '00':
                row[wlm+176:wlm+184] = 'FOREIGN '.encode('cp037')
            elif minute == '15':
                # Invalid raw actuals don't abort other accounting.
                row[period+32] |= 0x80
            elif minute == '30':
                row[product+10:product+14] = bytes.fromhex('0103000f')
                struct.pack_into('>q',row,product+60,3*3600*1000000*4096)
            else:
                return row+row
            return row
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            with report(path/'bad.zip',binary=rewrite(path/'bad.rdw',contradictory)) as archive:
                evidence = selected(archive)[1]['tenant_report_classes']
                row = evidence_row(evidence,9,A,'AUX')
                self.assertEqual((row['observation_status'],row['gp_seconds'],row['known_gp_seconds'],row['unusable_intervals']),
                                 ('unavailable',None,None,4))
                self.assertEqual({i['issue'] for i in row['intervals']},{'tenant_service_definition_does_not_match',
                                 'unavailable_tenant_period_or_gp_fields','tenant_local_clock_does_not_match_writer',
                                 'duplicate_tenant_class_interval'})
                self.assertEqual(evidence_row(evidence,11,A,'AUX')['gp_seconds'],'0')
                raw = json.loads(archive.read('gp-control.json'))
                self.assertEqual(next(h['captured_gp_seconds'] for h in raw['hours'] if h['lpar']==A and 'T09:' in h['hour_local']),'120')

    def test_product_unknown_and_absent_tenant_evidence_are_not_zero(self):
        def missing_product(row):
            if row[5] == 89:
                first = next(registrations(row))
                if first[0] == 'DM01' and 'T09:' in first[4]:
                    return None
            return row
        def missing_tenant(row):
            if row[5] == 72 and parse_wlm(row)[0]['class_type'] == 'tenant_report':
                return None
            return row
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            with report(path/'missing.zip',binary=rewrite(path/'missing.rdw',missing_product),window='2025-01-10T11:00:00') as archive:
                evidence = selected(archive,hour='2025-01-10T11:00:00')[1]['tenant_report_classes']
                self.assertEqual(evidence_row(evidence,9,A,None)['scope_status'],'incomplete_product_hour')
                self.assertEqual(evidence_row(evidence,9,B,None)['scope_status'],'incomplete_product_hour')
            with report(path/'none.zip',binary=rewrite(path/'none.rdw',missing_tenant)) as archive:
                evidence = selected(archive)[1]['tenant_report_classes']
                row = evidence_row(evidence,9,A,None)
                self.assertEqual((row['observation_status'],row['expected_intervals'],row['gp_seconds']),('no_tenant_observations',4,None))
                self.assertFalse(any(row['tenant_class'] for row in evidence['rows']))

    def test_utc_clocks_disagree_before_any_tenant_value_is_emitted(self):
        capture = Capture()
        label = '2025-01-10T09:00:00'
        hours = {label:dict(complete=True,active_product_lpars={PRODUCT:[A,B]},product_means={PRODUCT:1})}
        coverage = {'rows':[dict(hour_local=label,lpar=member,hour_utc=utc,status='compared') for member,utc in
                            ((A,'2025-01-10T07:00:00+00:00'),(B,'2025-01-10T06:00:00+00:00'))]}
        scoped = dict(cpc='CPC',product=PRODUCT,status='available',selected_hour=label,
                      accounting=dict(window_start=label,window_end_exclusive='2025-01-10T10:00:00'))
        for row in coverage['rows']:
            capture.hours['CPC',row['lpar'],row['hour_utc']] = dict(status='matched')
        result = capture.window(scoped,coverage,hours)['rows']
        self.assertEqual({row['scope_status'] for row in result},{'conflicting_product_writer_clocks'})
        self.assertTrue(all(row['hour_utc'] is None and row['gp_seconds'] is None for row in result))

    @unittest.skipUnless(os.environ.get('COST_ANALYZER_TEST_BROWSER'),'requires Chromium acceptance')
    def test_report_navigation_selects_eligible_lpar_and_interval_and_exports(self):
        with TemporaryDirectory() as tmp, report(Path(tmp)/'report.zip') as archive:
            index = archive.read('peak-jobs.html').decode()
            name, data = selected(archive)
            alt_name, alt_data = selected(archive,hour='2025-01-10T14:00:00')
            browser_pages = {f'/{page}':archive.read(page).decode() for page in (name,alt_name)}
            expected = archive.read(data['tenant_report_classes']['export'])
        entry = f'<script>document.querySelector(\'a[href="{name}"]\').click()</script>'
        first = f'''<script>
(async()=>{{
 const blob = new Map(), make = URL.createObjectURL.bind(URL);
 URL.createObjectURL = payload => {{ const url = make(payload); blob.set(url,payload); return url; }};
 let bytes;
 HTMLAnchorElement.prototype.click=function(){{ bytes=blob.get(this.href).arrayBuffer(); }};
 const encode=raw=>btoa(String.fromCharCode(...new Uint8Array(raw)));
 const button=document.getElementById('tenant-csv');
 button.click(); const all=encode(await bytes);
 document.querySelector('#product-ranking input[value="{B}"]').click();
 const select=document.getElementById('tenant-class'); select.value='AUX'; select.dispatchEvent(new Event('change'));
 button.click(); const filtered=encode(await bytes);
 const count=document.getElementById('tenant-row-count').textContent;
 sessionStorage['tenant-probe']=JSON.stringify({{all,filtered,count}});
 location.href={json.dumps('/'+alt_name)};
}})();
</script>'''
        last = '''<script>
const got=JSON.parse(sessionStorage['tenant-probe']);
got.lpars=[...document.querySelectorAll('#product-ranking input:checked')].map(x=>x.value);
fetch('/result',{method:'POST',body:JSON.stringify(got)});
</script>'''
        browser_pages['/'+name] += first
        browser_pages['/'+alt_name] += last
        got=run_browser_page(index+entry,os.environ['COST_ANALYZER_TEST_BROWSER'],browser_pages)
        self.assertEqual(base64.b64decode(got['all']),expected)
        self.assertEqual(got['count'],'Showing 4 evidence rows.')
        filtered=list(csv.DictReader(StringIO(base64.b64decode(got['filtered']).decode('utf-8-sig'))))
        self.assertEqual({row['lpar'] for row in filtered},{A})
        self.assertEqual([row['gp_seconds'] for row in filtered],['','40','','0'])
        self.assertEqual(got['lpars'],alt_data['active_lpars'])
