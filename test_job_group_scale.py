"""CLI acceptance for scaling measured batch and STC work in place."""
import csv
from fractions import Fraction
from io import StringIO
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_job_group_plan import write_inputs
from examples.make_product_jobs import A, B, PRODUCT
from smf30 import parse_record as parse_job
from smf72 import parse_record as parse_workload
from test_job_group_plan import EXPORT, FIXTURE, command, filtered_capture, peak_row, report

SCALE = FIXTURE[-1].with_name('job-group-scale.json')
END = '2025-01-10T10:00:00+00:00'


def edited_plan(path, **edits):
    plan = json.loads(SCALE.read_bytes())
    plan['scale'].update(edits)
    path.write_text(json.dumps(plan))
    return path


class JobGroupScaleTests(unittest.TestCase):
    def test_exact_scale_and_unchanged_work_cli(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            self.assertEqual(write_inputs(path/'generated')[-1].read_bytes(), SCALE.read_bytes())
            for factor, selected, source, cpc, batch_09, online_09 in (
                (0, '0', '100', '180', '136', '70'),
                (1, '40', '110', '190', '160', '80'),
                ('0.5', '20', '105', '185', '148', '75'),
                ('1.25', '50', '112.5', '192.5', '166', '82.5'),
            ):
                with self.subTest(factor=factor):
                    out = path/'report.zip'
                    plan = edited_plan(path/'edited.json', factor=factor) if factor != '0.5' else SCALE
                    data = report(out, plan=plan, prices=True)
                    self.assertEqual(data['status'], 'scaled')
                    self.assertEqual(data['money_status'], 'not_evaluated')
                    self.assertEqual(data['source'], {key:data['jobs'][0]['run'][key] for key in ('cpc', 'lpar')})
                    self.assertEqual(data['plan']['scale']['factor'], str(factor))
                    self.assertNotIn('target', data)
                    self.assertEqual((data['selected_baseline_million_su'], data['selected_scenario_million_su']), ('40', selected))
                    self.assertEqual(data['capture_quality'], dict(exact_duplicates=1, same_name_other_run_rows_in_capture=1,
                                                                   complete_job_capture=None))
                    self.assertEqual((data['start_utc'], data['end_exclusive_utc']),
                                     ('2025-01-10T06:00:00+00:00', '2025-01-10T14:00:00+00:00'))
                    pieces = [piece for job in data['jobs'] for piece in job['pieces']]
                    self.assertEqual([p['observed_million_su'] for p in pieces], ['6', '24', '10'])
                    self.assertEqual([Fraction(p['scaled_million_su']) for p in pieces],
                                     [Fraction(factor) * units for units in (6, 24, 10)])
                    for scope, name, baseline, scenario in (
                        ('LPAR', A, '110', source), ('LPAR', B, '80', '80'), ('CPC', None, '190', cpc),
                        ('Product', PRODUCT, '110', source), ('Product', 'B-ONLY', '80', '80'),
                        ('Product', 'DEMO-DECLARED', '190', cpc),
                    ):
                        row = peak_row(data, scope, name)
                        self.assertEqual(len(row['windows']), 5)
                        self.assertEqual(row['baseline_peak']['msu'], baseline)
                        self.assertEqual(row['scenario_peak'], dict(msu=scenario, window_ends_exclusive_utc=[END]))
                        if factor == 1 or name in (B, 'B-ONLY'):
                            self.assertTrue(all(r['scenario_msu'] == r['baseline_msu'] for r in row['windows']))
                    selected_buckets = {(A, 'BATCH', '08'): '6', (A, 'BATCH', '09'): '24', (A, 'ONLINE', '09'): '10'}
                    for row in data['workload_hours']:
                        orig, scaled, unchanged, before, after = (Fraction(row[key]) for key in (
                            'selected_baseline_million_su', 'selected_scenario_million_su', 'unchanged_million_su',
                            'baseline_million_su', 'scenario_million_su'))
                        key = row['lpar'], row['workload'], row['hour_utc'][11:13]
                        self.assertEqual(orig, Fraction(selected_buckets.get(key, '0')))
                        self.assertEqual(before, unchanged + orig)
                        self.assertEqual(after, unchanged + scaled)
                        self.assertEqual(scaled, orig * Fraction(factor))
                        if key in ((A, 'BATCH', '09'), (A, 'ONLINE', '09')):
                            self.assertEqual(after, Fraction(batch_09 if key[1] == 'BATCH' else online_09))
                    with ZipFile(out) as archive:
                        self.assertIn(b'Job/STC group scale', archive.read('summary.html'))
                        self.assertIn(b'No charges are evaluated', archive.read(EXPORT+'.html'))
                        self.assertEqual(list(csv.DictReader(StringIO(archive.read(EXPORT+'.csv').decode('utf-8-sig')))),
                                         data['workload_hours'])
                        self.assertNotIn(b'currency', archive.read(EXPORT+'.json'))

    def test_bound_cli_replay_canonicalizes_factor_and_rejects_changes(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            plan = path/'precise.json'
            plan.write_bytes(SCALE.read_bytes().replace(b'"0.5"', b'0.5000000000000000000001'))
            cli = path/'cli.zip'
            first = report(cli, plan=plan)
            self.assertEqual(first['selected_scenario_million_su'], '20.000000000000000000004')
            bound = path/'bound.json'
            with ZipFile(cli) as archive:
                bound.write_bytes(archive.read(EXPORT+'-input.json'))
            saved = json.loads(bound.read_bytes())
            self.assertEqual(saved['scale']['factor'], '0.5000000000000000000001')
            self.assertIn('scale_sha256', saved['binding'])
            self.assertEqual(report(path/'replay.zip', plan=bound), first)
            edited = path/'edited.json'
            edited.write_bytes(bound.read_bytes().replace(b'"0.5000000000000000000001"', b'5.000000000000000000001e-1'))
            self.assertEqual(report(path/'equivalent.zip', plan=edited), first)
            saved['scale']['factor'] = '1'
            edited.write_text(json.dumps(saved))
            workload_map = path/'workload.csv'
            workload_map.write_bytes(FIXTURE[3].read_bytes().replace(b'Synthetic', b'Changed'))
            for edits in (dict(plan=edited), dict(plan=bound, assignments=workload_map)):
                proc = subprocess.run(command(path/'rejected.zip', **edits), text=True, capture_output=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('does not match the original scale', proc.stderr)

    def test_invalid_factors_and_ambiguous_operations(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            plan = path/'invalid.json'
            for raw in (b'true', b'null', b'"NaN"', b'Infinity', b'-0.1', b'1e9999999', b'1e-9999999', b'"1/2"'):
                with self.subTest(raw=raw):
                    plan.write_bytes(SCALE.read_bytes().replace(b'"0.5"', raw))
                    failed = subprocess.run(command(path/'invalid.zip', plan=plan), text=True, capture_output=True)
                    self.assertNotEqual(failed.returncode, 0)
                    self.assertIn('scale factor must be a nonnegative decimal number', failed.stderr)
            both = {**json.loads(FIXTURE[-1].read_bytes()), **json.loads(SCALE.read_bytes())}
            plan.write_text(json.dumps(both))
            proc = subprocess.run(command(path/'invalid.zip', plan=plan), text=True, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('exactly one of move, scale or shift', proc.stderr)

    def test_zero_and_one_still_require_evidence_original_component_fits(self):
        def edit(row, mode):
            job = parse_job(row) if row[5] == 30 else None
            if job and job['job'] == 'MVSTC' and 'T11:15' in job['interval_start_local']:
                row = bytearray(row)
                if mode == 'timer':
                    row[422] = 0xa0
                else:
                    # 22 million SU exceeds the original source interval's 20, even if scaled to 0.
                    struct.pack_into('>II', row, 424, 11000, 0)
            return row

        with TemporaryDirectory() as temp:
            path = Path(temp)
            for factor, mode, reason in ((0, 'over', 'selected_work_exceeds_source_workload_interval'),
                                         (1, 'timer', 'missing_cpt_or_cps')):
                plan = edited_plan(path/'plan.json', factor=factor)
                binary = filtered_capture(path/'capture.rdw', lambda row: edit(row, mode))
                result = report(path/'blocked.zip', plan=plan, capture=binary)
                self.assertEqual(result['status'], 'blocked')
                self.assertIsNone(result['selected_scenario_million_su'])
                self.assertIn(reason, json.dumps(result['blockers']))
                self.assertTrue(all(row['scenario_million_su'] is None for row in result['workload_hours']))
                self.assertTrue(all(row['scaled_million_su'] is None for job in result['jobs'] for row in job['pieces']))
                self.assertIn('scale_blocked', {row['scenario_status'] for row in peak_row(result, 'LPAR', A)['windows']})

    def test_missing_unselected_lpar_and_unverified_products_do_not_block_scale(self):
        def no_other_online(row):
            item = parse_workload(row)[0] if row[5] == 72 else None
            if item and (item['sid'], item['class_type'], item['workload']) == ('DM02', 'service', 'ONLINE') and 'T11:' in item['interval_start_local']:
                return None
            return row

        with TemporaryDirectory() as temp:
            path = Path(temp)
            binary = filtered_capture(path/'missing.rdw', no_other_online)
            data = report(path/'scope.zip', capture=binary, plan=SCALE)
            self.assertEqual(data['selected_scenario_million_su'], '20')
            self.assertEqual(peak_row(data, 'LPAR', A)['scenario_peak']['msu'], '105')
            self.assertIsNone(peak_row(data, 'CPC', None)['scenario_peak'])
            row = next(r for r in data['workload_hours'] if r['lpar'] == B and r['workload'] == 'ONLINE' and 'T09:' in r['hour_utc'])
            self.assertEqual(row['evidence_status'], 'missing_service_period')
            self.assertIsNone(row['scenario_million_su'])
            with ZipFile(path/'scope.zip') as archive:
                rows = list(csv.DictReader(StringIO(archive.read(EXPORT+'.csv').decode('utf-8-sig'))))
                exported = next(r for r in rows if all(r[k] == row[k] for k in ('lpar', 'hour_utc', 'workload')))
                self.assertEqual(exported['scenario_million_su'], '')
                self.assertTrue(any(r['scenario_million_su'] == '0' for r in rows))
            plan = edited_plan(path/'unverified.json', product_membership='unverified')
            data = report(path/'withheld.zip', plan=plan, prices=True)
            self.assertEqual(peak_row(data, 'CPC', None)['scenario_peak']['msu'], '185')
            product = peak_row(data, 'Product', PRODUCT)
            self.assertEqual(product['baseline_peak']['msu'], '110')
            self.assertIsNone(product['scenario_peak'])
            self.assertIn('product_membership_not_asserted_fixed', {row['scenario_status'] for row in product['windows']})
