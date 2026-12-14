"""Exercise the ordinary CLI Job/STC path with raw binary two-month day-2 fixtures."""
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_monthly_job_peak_demo import write_inputs
from monthly_job_peak_comparison import COUNTERS, REPORT

ROOT = Path(__file__).resolve().parent
SELECTION = ROOT / 'examples/monthly-job-peak-selection.json'


def build(directory, files, name='report', *, choices=None, options=('--peak-jobs',)):
    binary, model, mapping, activity = files
    output = directory / (name + '.zip')
    selection = directory / (name + '.json')
    selection.write_bytes(SELECTION.read_bytes() if choices is None else json.dumps(choices).encode())
    checked = subprocess.run([sys.executable, str(ROOT / 'cost_analyzer.py'), str(binary),
                             '--model', str(model), '--map', str(mapping), '--activity', str(activity),
                             '--monthly-job-peak-comparison', str(selection), '--out', str(output), *options],
                             capture_output=True, text=True)
    return checked, output, selection


def read(directory, files, *args, **kwargs):
    checked, output, selection = build(directory, files, *args, **kwargs)
    if checked.returncode:
        raise AssertionError(checked.stderr)
    report = ZipFile(output)
    return report, json.loads(report.read(REPORT + '.json')), selection


def values(item):
    return [item[k] for k in COUNTERS]


class MonthlyJobPeakComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.files = write_inputs(cls.root)
        cls.selection = json.loads(SELECTION.read_bytes())

    def test_cli_deltas_zero_and_unavailable_with_exact_run_identity_and_hours(self):
        archive, report, selection = read(self.root, self.files, 'selected', options=('--peak-jobs', '--show-prices'))
        with archive:
            self.assertIn(REPORT + '.html', archive.read('summary.html').decode())
            self.assertIn(REPORT + '.html', archive.read('peak-jobs.html').decode())
            product_reports = json.loads(archive.read('product-job-windows.json'))
            matching = [r['html'] for r in product_reports if r['cpc']=='CPC-A' and r['product']=='DEMO-PRODUCT']
            self.assertEqual(len(matching), 1)
            self.assertIn(REPORT + '.html', archive.read(matching[0]).decode())
            self.assertTrue(all(REPORT + '.html' not in archive.read(r['html']).decode()
                                for r in product_reports if r['html'] not in matching))
            self.assertEqual(json.loads(archive.read('input-digests.json'))['monthly_job_peak_selection_input_sha256'],
                             sha256(selection.read_bytes()).hexdigest())
            self.assertEqual(json.loads(archive.read('monthly-job-peak-selection.json')), self.selection)
            before, after = report['windows']
            self.assertEqual(report['reasons'], [])
            self.assertEqual([(side['usage_month'], side['billing_month'], side['peak_msu'], side['month_coverage']['observed'])
                              for side in (before, after)], [('2024-01', '2024-04', '100.0', 744), ('2024-02', '2024-05', '120', 696)])
            self.assertEqual(before['tied_peak_hours'], ['2024-02-01T22:00:00', '2024-02-01T23:00:00'])
            self.assertEqual(after['tied_peak_hours'], ['2024-02-02T00:00:00', '2024-03-01T23:00:00'])
            self.assertEqual(before['window_start_local'], '2024-02-01T20:00:00')
            self.assertEqual(before['window_end_exclusive_local'], '2024-02-02T00:00:00')
            self.assertEqual(before['exact_duplicate_rows'], 1)
            self.assertEqual(before['prorated_rows'], 3)
            self.assertEqual(len(before['cells']), 12)
            alpha = [row for row in before['cells'] if row['lpar'] == 'ALPHA']
            self.assertEqual([values(row) for row in alpha], [['16','4','20'], ['0','0','0'], ['30','6','36'], ['90','18','108']])
            self.assertEqual([row['hour_utc'] for row in alpha], [f'2024-02-01T{i}:00:00+00:00' for i in range(18, 22)])
            pairs = {row['lpar']: row for row in report['partitions']}
            self.assertEqual(set(pairs), {'ALPHA', 'BETA', 'SPARE'})
            self.assertEqual([values(pairs['ALPHA'][scope]) for scope in ('reference','compared','change')],
                             [['136','28','164'], ['68','10','78'], ['-68','-18','-86']])
            self.assertEqual(values(pairs['BETA']['compared']), ['27','6',None])
            self.assertEqual(values(pairs['BETA']['change']), [None]*3)
            self.assertEqual(values(pairs['SPARE']['change']), ['0']*3)
            beta = [row for row in after['cells'] if row['lpar'] == 'BETA']
            self.assertEqual(beta[1]['issues'], ['no_smf30_intervals'])
            self.assertEqual(values(beta[1]), [None]*3)
            self.assertEqual(beta[2]['issues'], ['missing_smf30_timer'])
            self.assertEqual(values(beta[2]), ['11','2',None])
            self.assertEqual([beta[2][key] for key in ('interval_fragments','cpt_observations','cps_observations')], [2,2,1])
            run_ids = [{(r['job'],r['jes_id'],r['reader_start_local']) for r in side['run_hours'] if r['lpar']=='ALPHA'}
                       for side in (before,after)]
            self.assertEqual(run_ids, [{('SAMENAME','JOB00001','2024-02-01T17:00:00'),('SAMENAME','JOB00001','2024-02-01T23:00:00')},
                                       {('SAMENAME','JOB00001','2024-03-01T17:00:00'),('SAMENAME','JOB00001','2024-03-01T22:00:00')}])
            exported = list(csv.DictReader(StringIO(archive.read(REPORT + '.csv').decode('utf-8-sig'))))
            self.assertFalse(any(term in key for key in exported[0] for term in ('charge','cost','currency')))
            rows = {r['lpar']:r for r in exported if r['record']=='partition_comparison'}
            self.assertEqual([rows[key]['change_cpt_plus_cps_seconds'] for key in ('ALPHA','BETA','SPARE')], ['-86','','0'])
            self.assertEqual(sum(r['record'] == 'run_hour' for r in exported), len(before['run_hours'])+len(after['run_hours']))

    def test_tie_selection_recalculates_and_rejects_non_peak_or_equal_usage_month(self):
        default = {k: v for k, v in self.selection.items() if not k.endswith('_peak_hour')}
        archive, actual, _ = read(self.root, self.files, 'earliest', choices=default)
        with archive:
            self.assertEqual(actual['selection']['reference_peak_hour'], '2024-02-01T22:00:00')
            self.assertEqual(actual['selection']['compared_peak_hour'], '2024-02-02T00:00:00')
            self.assertIn('The selected local Job/STC windows overlap', actual['reasons'])
            self.assertEqual(values(actual['partitions'][0]['reference']), ['52','12','64'])
            self.assertTrue(all(values(row['change']) == [None]*3 for row in actual['partitions']))
        for name, choices, message in (
            ('not-peak', dict(self.selection, reference_peak_hour='2024-02-01T21:00:00'), 'actual tied maximum'),
            ('same-month', dict(self.selection, compared_usage_month='2024-01'), 'two distinct usage months'),
        ):
            with self.subTest(name=name):
                outcome, path, _ = build(self.root, self.files, name, choices=choices)
                self.assertEqual(outcome.returncode, 2)
                self.assertIn(message, outcome.stderr)
                self.assertFalse(path.exists())
        outcome, _, _ = build(self.root, self.files, 'without-jobs', options=())
        self.assertIn('requires --peak-jobs and an explicit SID map', outcome.stderr)

    def test_changed_scope_partial_peak_and_affirmative_tod_conflict(self):
        archive, changed, _ = read(self.root,self.files,'changed-scope', choices=dict(self.selection, product='DEMO-CHANGED-SCOPE'))
        with archive:
            self.assertIn('Different eligible LPARs at the selected endpoints', changed['reasons'])
            self.assertEqual(changed['windows'][0]['eligible_lpars'], ['ALPHA','BETA'])
            self.assertTrue(all(values(row['change']) == [None]*3 for row in changed['partitions']))
        for variant, expected in [('gap', 'Incomplete ordinary usage-month evidence'),
                                  ('machine', 'Conflicting recorded native CPC/LPAR identity'), ('job-clock', None)]:
            with self.subTest(variant=variant):
                variant_dir = self.root / variant
                files = write_inputs(variant_dir, variant=variant)
                archive, altered, _ = read(variant_dir,files)
                with archive:
                    self.assertEqual(values(altered['partitions'][0]['change']), [None]*3)
                    if expected:
                        self.assertIn(expected, altered['reasons'])
                    else:
                        self.assertIn('tod_clock_mismatch', altered['windows'][0]['cells'][0]['issues'])
                        self.assertEqual(values(altered['partitions'][2]['change']), ['0']*3)
