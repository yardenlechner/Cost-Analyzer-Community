"""Normal CLI acceptance for recorded SMF 72-3 Importance buckets."""
import csv
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_wlm_importance import write
from smf70 import iter_records
from smf72 import COLUMNS, parse_record
from test_workload_breakdowns import GP, MODEL, IDENTITY

ROOT = Path(__file__).resolve().parent


def cli(source, target):
    return subprocess.run([sys.executable, str(ROOT/'cost_analyzer.py'), str(source), '--model', str(MODEL),
                           '--map', str(IDENTITY), '--derive-profiles', '--out', str(target)],
                          text=True, capture_output=True)


class WlmImportanceTests(unittest.TestCase):
    def test_normal_cli_all_buckets_match_service_basis_and_csv(self):
        with TemporaryDirectory() as scratch:
            temp = Path(scratch)
            capture, output = temp/'importance.rdw', temp/'report.zip'
            write(capture)
            run = cli(capture, output)
            self.assertEqual(run.returncode, 0, run.stderr)
            with ZipFile(output) as z:
                payload = json.loads(z.read('gp-control.json'))
                csv_rows = list(csv.DictReader(StringIO(z.read('gp-importance.csv').decode('utf-8-sig'))))
                html = z.read('gp-control.html').decode()
                workloads = list(csv.DictReader(StringIO(z.read('workloads.csv').decode())))
                planning = list(csv.DictReader(StringIO(z.read('hourly-workloads.csv').decode())))
            self.assertEqual(tuple(workloads[0]), COLUMNS)
            self.assertEqual(len(payload['hours']), 8)
            self.assertEqual(len(csv_rows), 8*5)
            self.assertEqual(payload['breakdown_scope']['additive_within_view'], ['workload_name', 'service_class', 'importance'])
            reasons = {'ambiguous_goal_type', 'importance_conflicts_with_goal_type',
                       'importance_outside_documented_range', 'missing_goal_metadata'}
            expected = [(0, '60', '9', 4), (1, '9', '1.2', 3), (4, '31', '4.8', 5), (5, '0', '0', 4), (None, '20', '3', 4)]
            for hour in payload['hours']:
                with self.subTest(hour=hour['hour_utc']):
                    buckets = hour['breakdowns']['importance']
                    self.assertEqual([(r['importance'], r['gp_seconds'], r['million_su'], r['period_observations'])
                                      for r in buckets], expected)
                    self.assertEqual(set(buckets[-1]['issues']), reasons)
                    self.assertEqual(buckets[-1]['raw_importance_values'], [0, 4, 5, 65535])
                    self.assertEqual(buckets[0]['evidence_status'], 'recorded')
                    self.assertEqual(buckets[-1]['evidence_status'], 'unknown')
                    self.assertEqual(buckets[3]['captured_percent'], '0')
                    self.assertEqual(buckets[0]['captured_percent'], '50')
                    out_rows = [r for r in csv_rows if r['hour_utc'] == hour['hour_utc']]
                    for normalized, exported in zip(buckets, out_rows, strict=True):
                        for key in ('policy', 'importance', 'evidence_status', 'gp_seconds', 'million_su',
                                    'captured_percent', 'total_dispatch_percent', 'period_observations'):
                            value = normalized[key]
                            self.assertEqual(exported[key], '' if value is None else str(value))
                        self.assertEqual(exported['raw_importance_values'], '|'.join(map(str, normalized['raw_importance_values'])))
                        self.assertEqual(exported['issues'], '|'.join(normalized['issues']))
                        self.assertEqual(exported['lpar'], hour['lpar'])
                        self.assertEqual(exported['hour_local'], hour['hour_local'])
                    for key in ('gp_seconds', 'million_su'):
                        self.assertEqual(sum(Decimal(r[key]) for r in buckets), Decimal(hour['captured_'+key]))
                        self.assertEqual(sum(Decimal(r[key]) for r in buckets),
                                         sum(Decimal(r[key]) for r in hour['breakdowns']['service_class']))
                    self.assertEqual(hour['breakdowns']['report_class'], [
                        dict(name='AUX', policy='CLASSIFY', gp_seconds='100', million_su='15', observed_intervals=4)])
            first, last = payload['hours'][0], payload['hours'][-1]
            self.assertEqual((first['hour_utc'], first['hour_local'], first['lpar']),
                             ('2025-01-10T06:00:00+00:00', '2025-01-10T08:00:00', 'DEMOA1'))
            self.assertEqual((first['captured_gp_seconds'], first['total_dispatch_gp_seconds'], first['total_difference_seconds']),
                             ('120', '508', '388'))
            self.assertIsNone(last['total_difference_seconds'])
            self.assertTrue(all(row['total_dispatch_percent'] is None for row in last['breakdowns']['importance']))
            self.assertEqual([(row['workload'], row['msu']) for row in planning if row['hour'] == first['hour_utc']],
                             [('SEPARATE', '3.000000000'), ('SHARED', '15.000000000')])
            self.assertIn('data-view="importance"', html)
            self.assertIn('Unknown is captured service-class work', html)
            self.assertIn('Download this hour’s importance CSV', html)

    def test_legacy_raw_zero_without_goal_metadata_stays_unknown(self):
        with TemporaryDirectory() as scratch:
            output = Path(scratch)/'report.zip'
            run = cli(GP, output)
            self.assertEqual(run.returncode, 0, run.stderr)
            with ZipFile(output) as z:
                first = json.loads(z.read('gp-control.json'))['hours'][0]
                exported = next(csv.DictReader(StringIO(z.read('gp-importance.csv').decode('utf-8-sig'))))
            bucket, = first['breakdowns']['importance']
            self.assertIsNone(bucket['importance'])
            self.assertEqual(bucket['raw_importance_values'], [0])
            self.assertEqual(bucket['issues'], ['missing_goal_metadata'])
            self.assertEqual(bucket['gp_seconds'], first['captured_gp_seconds'])
            self.assertEqual(exported['importance'], '')
            self.assertEqual(exported['raw_importance_values'], '0')

    def test_missing_class_policy_still_blocks_invalid_baseline(self):
        with TemporaryDirectory() as scratch:
            tmp = Path(scratch)
            good, bad, output = tmp/'good.rdw', tmp/'bad.rdw', tmp/'report.zip'
            write(good)
            edited = False
            with good.open('rb') as source, bad.open('wb') as target:
                for record in iter_records(source):
                    if record[5] == 72 and not edited and parse_record(record)[0]['class_type'] == 'service':
                        record = bytearray(record)
                        control = struct.unpack_from('>I', record, 36)[0]
                        record[control] |= 0x20
                        edited = True
                    target.write(record)
            self.assertTrue(edited)
            run = cli(bad, output)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('unavailable 72-3 policy or activity', run.stderr)
            self.assertFalse(output.exists())
