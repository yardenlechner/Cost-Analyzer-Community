"""Synthetic JES PRINT examples. No site data."""
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import rmf_msu
import rmf_partition_csv as parser


PAGE = """1    P A R T I T I O N   D A T A   R E P O R T
          PAGE   2
  z/OS V2R5    SYSTEM ID DM01      DATE 01/10/2025     INTERVAL 14.59.999
   DOWN-CONVERTED TO V2R5 LEVEL 142   TIME 08.00.00    CYCLE 1.000 SECONDS
-
 MVS PARTITION NAME    DEMOA1    PHYS PROC NUM    2
 IMAGE CAPACITY      20       CP  2
 ---- PARTITION DATA ----  LOGICAL PARTITION PROCESSOR DATA ----
0 ----MSU---- --CAPPING--- --PROCESSOR ----DISPATCH TIME DATA---- LOGICAL PROCESSORS ---
 NAME   S BT WGT    DEF    ACT    DEF    WLM%   NUM    TYPE    EFFECTIVE  TOTAL
0DEMOA1     A  N 300    17   8  Y N N   0.0   2 CP  00.10.19.910 00.11.52.537 34.00 36.00
 *PHYSICAL*    00.00.03.000
 TOTAL        300
"""


class JesPrintTests(unittest.TestCase):
    def run_cli(self, text, code):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / 'report.txt'
            report.write_bytes(text.replace('\n', '\r\n').encode('utf-8-sig'))
            proc = subprocess.run([sys.executable, parser.__file__, report, '--cpc', 'CPC-A'],
                                  text=True, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc

    def test_two_pages_round_trip_and_zero(self):
        second = PAGE.replace('08.00.00', '08.15.00').replace('17   8', '17   0')
        second = second.replace('REPORT\n', 'REPORT ').replace('T\n          PAGE', 'T PAGE')
        run = self.run_cli('1  CPU ACTIVITY\n' + PAGE + '1 OTHER REPORT\n' + second, 0)
        self.assertEqual(run.stdout.splitlines(), [
            'sid,cpc,lpar,timestamp,duration_seconds,msu_act',
            'DM01,CPC-A,DEMOA1,2025-01-10T08:00:00,899.999,8',
            'DM01,CPC-A,DEMOA1,2025-01-10T08:15:00,899.999,0'])
        self.assertEqual(list(rmf_msu.read_act(StringIO(run.stdout)).values()), [8, 0])

    def test_bad_second_page_prints_nothing(self):
        run = self.run_cli(PAGE + PAGE.replace('17   8', '17    '), 2)
        self.assertEqual(run.stdout, '')
        self.assertIn('CP row', run.stderr)

    def test_ambiguous_or_missing_pages(self):
        for bad in ['', PAGE * 2, PAGE + PAGE.replace('DM01', 'DM02'),
                    PAGE + PAGE.replace('DEMOA1', 'DEMOA2'),
                    PAGE.replace('DEMOA1', 'PHYSICAL'),
                    PAGE + next(line for line in PAGE.splitlines() if '0DEMOA1' in line),
                    PAGE.replace('01/10', '02/30'), PAGE.replace('14.59.999', '00.00.000'),
                    PAGE.replace('TIME 08', 'TIME 25'), PAGE.replace('0DEMOA1', '0OTHER'),
                    PAGE.replace('2 CP ', '2 IIP '), PAGE.replace('DEF    ACT', 'ACT    DEF'),
                    PAGE.replace('MSU', 'ABC'), PAGE.replace('PAGE   2', ''),
                    PAGE.replace('17   8', '    8'), PAGE.replace('17   8', '17  N/A'),
                    PAGE + '\n'.join(PAGE.splitlines()[1:])]:
            with self.subTest(text=bad), self.assertRaises(ValueError):
                parser.extract(StringIO(bad), 'CPC-A')


if __name__ == '__main__':
    unittest.main()
