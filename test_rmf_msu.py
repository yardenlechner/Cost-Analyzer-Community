"""Synthetic RMF rows compared with the public demo RDW generator."""
import csv
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from make_demo import rdw_record, START, SYSTEMS
import rmf_msu


HEADER = 'sid,cpc,lpar,timestamp,duration_seconds,msu_act\n'
ROW = 'DM01,CPC-A,DEMOA1,2025-01-10T08:00:00,900,82.5\n'


class PartitionComparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.capture = self.folder / 'sample.rdw'
        self.capture.write_bytes(rdw_record(SYSTEMS[0], START, 67))
        self.mapping = self.folder / 'map.csv'
        self.mapping.write_text('sid,cpc,lpar\nDM01,CPC-A,DEMOA1\n', encoding='utf8')

    def run_cli(self, rows, expected=0, mapped=True):
        report = self.folder / 'rmf.csv'
        report.write_text(HEADER + rows, encoding='utf8')
        args = [sys.executable, rmf_msu.__file__, report, self.capture]
        if mapped:
            args.extend(['--map', self.mapping])
        proc = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        if expected == 2:
            self.assertEqual(proc.stdout, '')
            self.assertTrue(proc.stderr)
        return list(csv.DictReader(io.StringIO(proc.stdout)))

    def test_two_distinct_measures(self):
        before = self.capture.read_bytes()
        row, = self.run_cli(ROW)
        self.assertEqual((row['msu_act'], row['smf70lac_r4ha'], row['act_minus_lac'],
                          row['coverage']), ('82.5', '67', '15.5', 'paired'))
        self.assertEqual(before, self.capture.read_bytes())

    def test_native_identity_and_zero(self):
        self.capture.write_bytes(rdw_record(SYSTEMS[0], START, 0))
        row, = self.run_cli(ROW.replace('CPC-A', '3931-02-0000000000000001')
                            .replace('82.5', '0'), mapped=False)
        self.assertEqual((row['msu_act'], row['smf70lac_r4ha'], row['act_minus_lac']),
                         ('0', '0', '0'))

    def test_missing_act(self):
        row, = self.run_cli(ROW.replace('82.5', ''), 1)
        self.assertEqual((row['coverage'], row['act_minus_lac'], row['smf70lac_r4ha']),
                         ('missing_act', '', '67'))

    def test_only_exact_keys_pair(self):
        for old, new in [('DM01', 'DM02'), ('CPC-A', 'CPC-B'), ('DEMOA1', 'DEMOA2'),
                         ('01-10', '01-11'), ('08:00', '08:01'), ('900', '900.001')]:
            with self.subTest(field=old):
                rows = self.run_cli(ROW.replace(old, new), 1)
                self.assertCountEqual([r['coverage'] for r in rows], ['missing_rmf', 'missing_smf'])
                self.assertTrue(all(r['act_minus_lac'] == '' for r in rows))

    def test_bad_or_ambiguous_rows(self):
        for rows in ['', ROW + ROW.replace('900', '900.0'), ROW.replace('DM01', ''),
                     ROW.replace('82.5', 'NaN'), ROW.replace('900', '0'),
                     ROW.replace('01-10', '02-30'), ROW.replace('82.5', '-1')]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                rmf_msu.read_act(io.StringIO(HEADER + rows))

    def test_duplicate_or_truncated_smf_stops_before_output(self):
        record = self.capture.read_bytes()
        for bad in [record * 2, record + record[:-1]]:
            self.capture.write_bytes(bad)
            self.run_cli(ROW, 2)


if __name__ == '__main__':
    unittest.main()
