"""Normal CLI and Chromium acceptance of measured Job/STC group replay."""
from base64 import b64decode
import csv
from fractions import Fraction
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

from examples.make_job_group_plan import write_inputs
from examples.make_product_jobs import A, B, PRODUCT
from smf30 import parse_record as parse_job
from smf70 import iter_records
from smf72 import parse_record as parse_workload
from smf89 import rows as registrations
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
FIXTURE = tuple(ROOT/'examples'/('job-group-'+name) for name in
                ('capture.rdw', 'model.json', 'sid-map.csv', 'workload-map.csv', 'move.json'))
EXPORT = "job-group-plan"


def command(output, capture=FIXTURE[0], model=FIXTURE[1], sid=FIXTURE[2], assignments=FIXTURE[3], plan=FIXTURE[4], prices=False):
    cmd = [sys.executable, str(ROOT/'cost_analyzer.py'), str(capture), '--model', str(model), '--map', str(sid),
           '--workload-job-map', str(assignments), '--job-group-plan', str(plan), '--out', str(output)]
    return cmd + (['--show-prices'] if prices else [])


def report(path, **kwargs):
    subprocess.run(command(path, **kwargs), check=True, capture_output=True)
    with ZipFile(path) as archive:
        return json.loads(archive.read(EXPORT + '.json'))


def filtered_capture(path, edit):
    with FIXTURE[0].open('rb') as stream, path.open('wb') as output:
        for row in iter_records(stream):
            result = edit(row)
            if result is not None:
                output.write(result)
    return path


def peak_row(result, scope, name):
    return next(row for row in result['peaks'] if (row['scope'], row['name']) == (scope, name))


class JobGroupPlanTests(unittest.TestCase):
    def test_fixture_rebuild_normal_cli_and_exact_conservation(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            for generated, checked_in in zip(write_inputs(path / "generated"), FIXTURE):
                self.assertEqual(generated.read_bytes(), checked_in.read_bytes())
            archive = path/'report.zip'
            result = report(archive, prices=True)
            self.assertEqual(result['status'], 'moved')
            self.assertEqual((result['moved_from_source_million_su'], result['added_to_target_million_su']), ('40', '40'))
            self.assertEqual(result['capture_quality'], dict(exact_duplicates=1, same_name_other_run_rows_in_capture=1,
                                                              complete_job_capture=None))
            a, b = result['jobs']
            self.assertEqual((a['run']['job'], b['run']['jes_id']), ('MVBATCH', 'STC00101'))
            self.assertEqual([(r['cpt_seconds'], r['source_million_su_per_second'], r['observed_million_su']) for r in a['pieces']],
                             [('60','0.1','6'), ('120','0.2','24')])
            self.assertEqual(a['pieces'][0]['end_tod_ticks_exclusive'], a['pieces'][1]['start_tod_ticks'])
            self.assertEqual([(r['cpt_seconds'], r['cps_seconds'], r['observed_million_su']) for r in b['pieces']], [('45','5','10')])
            pairs = {('LPAR', A): ('110','100'), ('LPAR', B): ('80','90'), ('CPC', None): ('190','190'),
                     ('Product', PRODUCT): ('110','100'), ('Product','B-ONLY'): ('80','90'), ('Product','DEMO-DECLARED'): ('190','190')}
            for (scope, name), expected in pairs.items():
                row = peak_row(result, scope, name)
                self.assertEqual(len(row['windows']), 5)
                self.assertEqual((row['baseline_peak']['msu'], row['scenario_peak']['msu']), expected)
                self.assertEqual(row['scenario_peak']['window_ends_exclusive_utc'], ['2025-01-10T10:00:00+00:00'])
            self.assertEqual(peak_row(result, 'Product', 'NEVER')['scenario_peak'], dict(msu='0', window_ends_exclusive_utc=[]))
            self.assertTrue(all(row['baseline_msu'] == row['scenario_msu'] for row in peak_row(result,'CPC', None)['windows']))
            workload = result['workload_hours']
            for row in workload:
                self.assertEqual(Fraction(row['baseline_million_su']), Fraction(row['unmoved_million_su']) + Fraction(row['selected_debit_million_su']))
                self.assertEqual(Fraction(row['scenario_million_su']), Fraction(row['unmoved_million_su']) + Fraction(row['selected_credit_million_su']))
            target_online = next(row for row in workload if row['lpar'] == B and row['workload'] == 'ONLINE' and 'T09:' in row['hour_utc'])
            self.assertEqual((target_online['baseline_million_su'], target_online['unmoved_million_su'], target_online['scenario_million_su']), ('40','40','50'))
            source_batch = next(row for row in workload if row['lpar'] == A and row['workload'] == 'BATCH' and 'T09:' in row['hour_utc'])
            self.assertEqual((source_batch['baseline_million_su'], source_batch['unmoved_million_su'], source_batch['scenario_million_su']), ('160','136','136'))
            with ZipFile(archive) as z:
                self.assertIn(b'href="job-group-plan.html"', z.read('summary.html'))
                for member in (EXPORT+'.html', EXPORT+'.json', EXPORT+'.csv'):
                    self.assertNotIn(b'currency', z.read(member))
                self.assertNotIn(b'DEMO/MSU', z.read(EXPORT+'.html'))
                self.assertEqual(list(csv.DictReader(StringIO(z.read(EXPORT+'.csv').decode('utf-8-sig')))), workload)
                bound = path/'bound.json'
                bound.write_bytes(z.read(EXPORT+'-input.json'))
                replay = report(path/'replay.zip', plan=bound, prices=False)
                self.assertEqual(replay, result)
            # Changes to the normalized move or to evidence invalidate the bound replay.
            bound_edit = json.loads(bound.read_text())
            bound_edit['move']['jobs'].pop()
            changed_plan = path/'changed-plan.json'
            changed_plan.write_text(json.dumps(bound_edit))
            changed_map = path/'changed-assignments.csv'
            changed_map.write_bytes(FIXTURE[3].read_bytes().replace(b'Synthetic', b'Edited'))
            for edits in ({'plan':changed_plan}, {'plan':bound,'assignments':changed_map}):
                failed = subprocess.run(command(path/'rejected.zip', **edits), text=True, capture_output=True)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn('does not match the original', failed.stderr)

    def test_unknown_target_workload_and_unselected_entire_hour_gap(self):
        def missing(row, sid):
            item = parse_workload(row)[0] if row[5] == 72 else None
            if item and (item['sid'],item['class_type'],item['workload']) == (sid,'service','ONLINE') and 'T11:' in item['interval_start_local']:
                return None
            return row

        with TemporaryDirectory() as temp:
            path = Path(temp)
            for sid, member in [('DM01', A), ('DM02', B)]:
                binary = filtered_capture(path/f'{sid}.rdw', lambda row:missing(row,sid))
                data = report(path/f'{sid}.zip', capture=binary)
                self.assertEqual(data['status'], 'blocked')
                self.assertIsNone(data['moved_from_source_million_su'])
                self.assertTrue(any(f'{"source" if member == A else "target"}:missing_service_period' in row['reasons']
                                    for row in data['blockers']))
                self.assertIsNone(peak_row(data,'CPC',None)['baseline_peak'])
                self.assertIsNone(peak_row(data,'LPAR',member)['baseline_peak'])
                self.assertTrue(all(row['scenario_peak'] is None for row in data['peaks']))
                lp = next(row for row in data['lpar_hours'] if row['lpar'] == member and 'T09:' in row['hour_utc'])
                self.assertEqual(lp['evidence_status'],'missing_service_period')
                self.assertIsNone(lp['baseline_million_su'])
            raw = json.loads(FIXTURE[-1].read_text())
            raw['move']['jobs'].pop()  # Select only BATCH. Unmeasured ONLINE cannot disappear from the LPAR total.
            move = path/'only-batch.json'
            move.write_text(json.dumps(raw))
            data = report(path/'partial.zip', capture=path/'DM01.rdw', plan=move)
            self.assertEqual((data['status'], data['moved_from_source_million_su']), ('moved','30'))
            self.assertIsNone(peak_row(data,'CPC',None)['scenario_peak'])
            self.assertIsNone(peak_row(data,'Product',PRODUCT)['scenario_peak'])
            self.assertEqual(peak_row(data,'Product','B-ONLY')['scenario_peak']['msu'],'87.5')

    def test_missing_timer_overage_and_unverified_licensing(self):
        def edited(row, mode):
            job = parse_job(row) if row[5] == 30 else None
            if job and job['job'] == 'MVSTC' and 'T11:15' in job['interval_start_local']:
                row = bytearray(row)
                if mode == 'timer':
                    row[422] = 0xa0
                else:
                    # Converted service 22 exceeds this 15-minute ONLINE bucket (20), not the hour (80).
                    struct.pack_into('>II', row, 424, 11000, 0)
            return row

        with TemporaryDirectory() as temp:
            path = Path(temp)
            for mode, issue in (('timer','missing_cpt_or_cps'), ('bucket','selected_work_exceeds_source_workload_interval')):
                data = report(path/f'{mode}.zip', capture=filtered_capture(path/f'{mode}.rdw', lambda row:edited(row, mode)))
                self.assertEqual(data['status'], 'blocked')
                self.assertIn(issue, json.dumps(data['blockers']))
                self.assertTrue(all(row['scenario_million_su'] is None for row in data['workload_hours']))
            raw = json.loads(FIXTURE[-1].read_text())
            raw['move']['product_membership'] = 'unverified'
            plan = path/'unverified.json'
            plan.write_text(json.dumps(raw))
            data = report(path/'unverified.zip', plan=plan, prices=True)
            self.assertEqual(data['status'], 'moved')
            self.assertEqual(peak_row(data,'LPAR',B)['scenario_peak']['msu'], '90')
            self.assertEqual(peak_row(data,'Product','B-ONLY')['baseline_peak']['msu'], '80')
            self.assertIsNone(peak_row(data,'Product','B-ONLY')['scenario_peak'])

    def test_optional_native_writer_corroborates_sid_assignment(self):
        def with_subsystem(row, system, sysplex, width):
            job = parse_job(row) if row[5] == 30 else None
            if not job or job['job'] != 'MVSTC' or 'T11:15' not in job['interval_start_local']:
                return row
            result = bytearray(row)
            struct.pack_into('>IHH', result, 24, len(row), width, 1)
            result.extend(bytes(22) + system.ljust(8).encode('cp037') + sysplex.ljust(8).encode('cp037'))
            struct.pack_into('>H', result, 0, len(result))
            return result

        with TemporaryDirectory() as temp:
            path = Path(temp)
            for i, (system, sysplex, width, error) in enumerate([
                ('SYS1','PLEX',38,None), ('SYS9','PLEX',38,'writer_subsystem_mismatch'),
                ('SYS1','OTHER',38,'writer_subsystem_mismatch'), ('SYS1','PLEX',37,'invalid_smf30_subsystem'),
            ]):
                with self.subTest(system=system, sysplex=sysplex, width=width):
                    capture = filtered_capture(path/f'{i}.rdw', lambda row:with_subsystem(row,system,sysplex,width))
                    result = report(path/f'{i}.zip', capture=capture)
                    if error:
                        self.assertEqual(result['status'], 'blocked')
                        self.assertIn(f'source:{error}', result['jobs'][1]['issues'])
                    else:
                        self.assertEqual(result['moved_from_source_million_su'], '40')
                        self.assertEqual(result['jobs'][1]['pieces'][0]['native_system'], 'SYS1')
                    with ZipFile(path/f'{i}.zip') as z:
                        self.assertNotIn(b'native_system', z.read('jobs.csv').splitlines()[0])

    def test_unknown_registration_withholds_product_not_the_group(self):
        def unregistered_input(row):
            if row[5] == 89:
                observed = next(registrations(row))
                if observed[0] == 'DM01' and 'T11:' in observed[4]:
                    return None
            return row

        with TemporaryDirectory() as temp:
            path = Path(temp)
            data = report(path/'gap.zip', capture=filtered_capture(path/'gap.rdw', unregistered_input), prices=True)
            self.assertEqual(data['moved_from_source_million_su'], '40')
            self.assertEqual(peak_row(data,'LPAR',A)['scenario_peak']['msu'], '100')
            unknown_product = peak_row(data, 'Product', PRODUCT)
            self.assertIsNone(unknown_product['baseline_peak'])
            self.assertIsNone(unknown_product['scenario_peak'])
            self.assertIn('unknown_product_membership', [row['scenario_status'] for row in unknown_product['windows']])

    @unittest.skipUnless(os.environ.get('COST_ANALYZER_TEST_BROWSER'), 'requires browser acceptance')
    def test_chromium_follows_summary_link_and_exports_replay_and_csv(self):
        with TemporaryDirectory() as temp:
            archive = Path(temp)/'report.zip'
            report(archive)
            with ZipFile(archive) as z:
                summary, page = (z.read(x).decode() for x in ('summary.html', EXPORT+'.html'))
                expected = {name: z.read(name) for name in (EXPORT+'.csv', EXPORT+'-input.json')}
        entry = '<script>document.querySelector(\'a[href="job-group-plan.html"]\').click()</script>'
        probe = '''<script>
(async () => {
 const pages = [...document.querySelectorAll('a[download]')];
 const files = await Promise.all(pages.map(async a => {
   const bytes = new Uint8Array(await (await fetch(a.href)).arrayBuffer());
   a.click(); return [a.download, btoa(String.fromCharCode(...bytes))];
 }));
 const status = document.querySelector('#move-status').textContent;
 const heading = document.querySelector('h1').textContent;
 await fetch('/result', {method:'POST', body:JSON.stringify({heading,status,files})});
})();
</script>'''
        got = run_browser_page(summary+entry, os.environ['COST_ANALYZER_TEST_BROWSER'], {'/'+EXPORT+'.html':page+probe})
        self.assertEqual(got['heading'], 'Job/STC group move')
        self.assertIn('40 million SU removed from the source and 40 million SU added to the target', got['status'])
        self.assertEqual({name:b64decode(data) for name,data in got['files']}, expected)
