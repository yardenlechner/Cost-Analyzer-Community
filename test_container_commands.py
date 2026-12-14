"""Normal task import, typed site identities, audit exports and unchanged finance."""
from copy import deepcopy
from hashlib import sha256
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

from container_commands import canonical_commands, classified_lines, command_audit, csv_bytes
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EX = ROOT / 'examples'
MODEL = EX / 'container-command-model.json'
CONTAINER = EX / 'container-commands.txt'
MIXED = EX / 'container-mixed-commands.txt'
NAMED = EX / 'container-names-commands.txt'
NO89 = EX / 'no89-commands.txt'
EXCLUDE = EX / 'container-exclude89-commands.txt'
ARTIFACTS = ('container-input.txt','container-commands.txt','container-declarations.csv',
             'container-declarations.json','container-declarations.html')


class ContainerCommandsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def file(self, name, data):
        path = self.directory / name
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode('utf-8'))
        return path

    def run_cli(self, name, *, model=MODEL, container=None, no89=None, exclude=None,
                reductions=None, prices=True, activity=None, fail=False):
        output = self.directory / (name + '.zip')
        command = [sys.executable, str(ROOT/'cost_analyzer.py'), str(EX/'synthetic70.rdw'), str(EX/'evidence89.rdw'),
                   '--model', str(model), '--map', str(EX/'synthetic70-map.csv'), '--out', str(output)]
        for field, path in (('--container-commands',container),('--no89-commands',no89),
                            ('--exclude89-commands',exclude),('--reductions',reductions),('--activity',activity)):
            if path is not None:
                command.extend([field,str(path)])
        result = subprocess.run(command+(['--show-prices'] if prices else []),capture_output=True)
        self.assertEqual(result.returncode,2 if fail else 0,result.stderr)
        return result.stderr.decode() if fail else output

    def test_real_mixed_import_normalized_and_exact_replay_keep_evidence_and_charges(self):
        raw_mix = b'\xef\xbb\xbf'+MIXED.read_bytes().replace(b'\n',b'\r\n')
        mix = self.file('mixed.txt',raw_mix)
        baseline = self.run_cli('baseline',no89=NO89,exclude=EXCLUDE)
        mixed = self.run_cli('mixed',container=mix)
        hidden = self.run_cli('hidden',container=mix,prices=False)
        with ZipFile(baseline) as before, ZipFile(mixed) as after, ZipFile(hidden) as masked:
            self.assertFalse(set(ARTIFACTS) & set(before.namelist()))
            for name in ('capacity.json','activity.csv','intervals.csv','product-audit.csv','hourly-msu.json','counts.json'):
                self.assertEqual(before.read(name),after.read(name),name)
            self.assertEqual(document(before)[1]['monthly'],document(after)[1]['monthly'])
            for name in ARTIFACTS:
                self.assertEqual(after.read(name),masked.read(name),name)
            self.assertNotIn('adjustments.json',after.namelist())
            audit = json.loads(after.read('container-declarations.json'))
            self.assertEqual(audit['declaration_kind'],'whole_lpar')
            for key in ('observed_activity','entitlement','calculated_reduction','charge'):
                self.assertIsNone(audit[key])
            self.assertEqual(audit['embedded_directives'],['exclude89','no89'])
            self.assertEqual(audit['model_scope'],dict(start='2025-01-10T08:00:00',end_exclusive='2025-01-10T12:00:00'))
            rows=audit['rows']
            self.assertEqual([(r['solution_id'],r['native_cpc'],r['native_image_id'],r['cpc'],r['lpar'],r['line'],r['end_line'])
                              for r in rows],
                [('Demo-Solution-A','2827-2AB37','LPAR1','CPC-A','DEMOA1',2,4),
                 ('Demo-Solution-A','2827-2AB37','LPAR2','CPC-A','DEMOA2',2,4),
                 ('Demo-Solution-B','2817-5CD17','LPARB','CPC-B','DEMOB1',9,9)])
            self.assertEqual(json.loads(after.read('no89-import.json'))['source_lines'][0]['line'],1)
            legacy=json.loads(after.read('exclude89-import.json'))['source_lines'][0]
            self.assertEqual((legacy['line'],legacy['end_line']),(5,8))
            evidence = json.loads(after.read('input-digests.json'))
            self.assertEqual(evidence['container_input_sha256'],audit['source_sha256'])
            self.assertEqual(evidence['container_commands_sha256'],audit['canonical_commands_sha256'])
            self.assertEqual(evidence['model_sha256'],audit['model_sha256'])
            self.assertEqual(after.read('container-input.txt'),raw_mix)
            self.assertEqual(after.read('container-commands.txt'),CONTAINER.read_bytes())
            for digest, name in ((audit['source_sha256'],'container-input.txt'),
                                 (audit['canonical_commands_sha256'],'container-commands.txt')):
                self.assertEqual(digest,sha256(after.read(name)).hexdigest())
            decoded = list(csv.DictReader(io.StringIO(after.read('container-declarations.csv').decode('utf-8-sig'))))
            self.assertEqual(decoded[1]['lpar'],'DEMOA2')
            self.assertIn('not observed',decoded[1]['basis'].lower())
            replay = self.file('replayed.txt',after.read('container-input.txt'))
            norm = self.file('normalized.txt',after.read('container-commands.txt'))
            with ZipFile(self.run_cli('replay',container=replay)) as repeated:
                for name in ARTIFACTS:
                    self.assertEqual(after.read(name),repeated.read(name),name)
            with ZipFile(self.run_cli('normalized',container=norm,no89=NO89,exclude=EXCLUDE)) as repeated:
                self.assertEqual(after.read('capacity.json'),repeated.read('capacity.json'))
                again = json.loads(repeated.read('container-declarations.json'))
                self.assertEqual(audit['solutions'],again['solutions'])
                self.assertEqual(again['embedded_directives'],[])
                self.assertEqual([r['line'] for r in again['rows']],[1,1,2])
            peaks = {(r['cpc'],r['product']):r for r in json.loads(after.read('capacity.json'))['peaks']}
            self.assertEqual(peaks[('CPC-A',None)]['peak_msu'],'155')
            self.assertEqual(peaks[('CPC-A','DEMO-REGISTERED')]['estimated_period_peak_charge'],'145')

    def test_an_independently_supplied_container_reduction_is_not_inferred_or_changed(self):
        model = json.loads(MODEL.read_bytes())
        policy=model['reduction_policy']
        policy['components'].append('Container')
        policy['cpc_components'].append('Container')
        policy['product_components']['DEMO-REGISTERED'].append('Container')
        config=self.file('reduce-model.json',model)
        credits=(EX/'reductions.csv').read_bytes()
        csv_rows=[]
        for cpc,lpars in model['cpcs'].items():
            for lpar in lpars:
                for hour in range(8,12):
                    amount=7 if (cpc,lpar,hour)==('CPC-A','DEMOA2',10) else 0
                    csv_rows.append(f'{cpc},{lpar},2025-01-10T{hour:02d}:00:00,Container,{amount}\r\n')
        reduced=self.file('credits.csv',credits+''.join(csv_rows).encode('ascii'))
        plain=self.run_cli('plain-credits',model=config,no89=NO89,exclude=EXCLUDE,reductions=reduced)
        updates = NAMED.read_bytes()[len(CONTAINER.read_bytes()):]
        declared=self.run_cli('declared-credits',model=config,container=self.file('named-mixed.txt', MIXED.read_bytes()+updates),
                              reductions=reduced)
        with ZipFile(plain) as baseline,ZipFile(declared) as after:
            for name in ('adjustments.json','capacity.json','intervals.csv'):
                self.assertEqual(baseline.read(name),after.read(name),name)
            self.assertEqual(document(baseline)[1]['monthly'],document(after)[1]['monthly'])
            self.assertIn(b'"Container": "7"',after.read('adjustments.json'))
            self.assertIsNone(json.loads(after.read('container-declarations.json'))['calculated_reduction'])

    def test_explicit_duplicate_names_are_not_keys_and_edit_replays_exact_solution_ids(self):
        named = NAMED.read_bytes()
        membership, u1, u2 = named[:len(CONTAINER.read_bytes())], *named[len(CONTAINER.read_bytes()):].splitlines(keepends=True)
        multiline = (u1.replace(b'UPDATE CONTAINER,', b'update container,\n ')+membership+
                     u2.replace(b'Online, Central', b'<Batch & Reports>'))
        raw = b'\xef\xbb\xbf'+multiline.replace(b'\n',b'\r\n')
        with ZipFile(self.run_cli('duplicate-names',container=NAMED,no89=NO89)) as initial, \
                ZipFile(self.run_cli('changed-name',container=self.file('renamed.txt',raw),no89=NO89)) as changed:
            before = json.loads(initial.read('container-declarations.json'))
            after = json.loads(changed.read('container-declarations.json'))
            self.assertEqual(before['solutions'],after['solutions'])
            self.assertEqual([r['solution_name'] for r in before['rows']], ['Online, Central'] * 3)
            self.assertEqual([(r['solution_id'],r['solution_name']) for r in after['rows']], [
                ('Demo-Solution-A','Online, Central'),('Demo-Solution-A','Online, Central'),('Demo-Solution-B','<Batch & Reports>')])
            self.assertEqual([(r['line'],r['end_line']) for r in after['name_updates']],[(1,2),(5,5)])
            self.assertEqual(changed.read('container-input.txt'),raw)
            canonical = changed.read('container-commands.txt')
            self.assertEqual(canonical,membership+u1+u2.replace(b'Online, Central',b'<Batch & Reports>'))
            self.assertEqual(after['canonical_commands_sha256'],sha256(canonical).hexdigest())
            self.assertIn(b'&lt;Batch &amp; Reports&gt;',changed.read('container-declarations.html'))
            for filename in ('capacity.json','intervals.csv','activity.csv','product-audit.csv','hourly-msu.json'):
                self.assertEqual(changed.read(filename),initial.read(filename),filename)
            with ZipFile(self.run_cli('renamed-replay',container=self.file('renamed-replay.txt',canonical),no89=NO89)) as replay:
                replay_audit = json.loads(replay.read('container-declarations.json'))
                self.assertEqual(before['solutions'],replay_audit['solutions'])
                self.assertEqual([r['solution_name'] for r in replay_audit['rows']],
                                 ['Online, Central','Online, Central','<Batch & Reports>'])
                self.assertEqual(replay.read('container-commands.txt'),canonical)

    def test_reject_bad_scope_and_unsupported_directives_without_replacing_prior_output(self):
        output = self.run_cli('keep',container=MIXED)
        accepted=output.read_bytes()
        one='CONTAINER CPC=2827-2AB37,IMAGE_ID=LPAR1,ID=Solution-A'
        samples = [
            (one+'\nUPDATE CONTAINER','expected UPDATE CONTAINER'),
            ('IGNORE CONTAINER', 'IGNORE CONTAINER directives are not supported'),
            (one+'\nUPDATE CONTAINER,ID=solution-a,SET_NAME="Name"','no matching whole-LPAR'),
            (one+'\nUPDATE CONTAINER,ID=Solution-A,SET_NAME=Name','expected UPDATE CONTAINER'),
            (one+'\nUPDATE CONTAINER,ID=Solution-A,SET_NAME=" "','nonempty name'),
            (one+'\nUPDATE CONTAINER,ID=Solution-A,SET_NAME="foo\nbar"','same physical line'),
            (one+'\nUPDATE CONTAINER,ID=Solution-A,SET_NAME="foo"\nUPDATE CONTAINER,ID=Solution-A,SET_NAME="bar"',
             'duplicate UPDATE CONTAINER'),
            ('NO89 5697-WSZ=LPAR1','must contain at least one'),
            ('CONTAINER CPC=2827-AB37,IMAGE_ID=LPAR1,ID=Solution-A','last five'),
            (one.replace('2AB37','5AB37'),'no explicit mapping'),
            (one.replace('LPAR1','DEMOA1'),'explicit native IMAGE_ID'),
            (one.replace('LPAR1','*ALL'),'explicit native image names'),
            (one.replace('LPAR1','()'),'explicit native image names'),
            (one.replace('LPAR1','(LPAR1,)'),'explicit native image names'),
            (one.replace('LPAR1','LPAR1,LPAR2'),'comma-separated'),
            (one.replace('Solution-A','"space name"'),'comma'),
            (one+',START=2025/01/10/08','unknown or duplicate'),
            (one+',ID=foo','unknown or duplicate'),
            (one+',','comma followed'),
            (one+'\n'+one,'duplicate CONTAINER declaration'),
            (one+'\n'+one.replace('Solution-A','solution-a'),'conflicting CONTAINER declaration'),
        ]
        for source,error in samples:
            with self.subTest(source=source):
                text=self.file('bad.txt',source.encode('ascii'))
                self.assertIn(error,self.run_cli('keep',container=text,no89=NO89,fail=True))
                self.assertEqual(output.read_bytes(),accepted)
        for args,error in ((dict(no89=NO89),'both the CONTAINER task text'),
                           (dict(exclude=EXCLUDE),'both the CONTAINER task text'),
                           (dict(activity=EX/'activity.csv'),'manual product activity cannot be combined')):
            with self.subTest(args=args):
                self.assertIn(error,self.run_cli('keep',container=MIXED,fail=True,**args))
                self.assertEqual(output.read_bytes(),accepted)
        missing = self.file('invalid.txt',b'UPDATE CONTAINER\n')
        self.run_cli('unpublished',container=missing,fail=True)
        self.assertFalse((self.directory/'unpublished.zip').exists())
        duplicate = self.file('duplicate-model.json',MODEL.read_bytes().replace(
            b'"LPAR1": "DEMOA1"', b'"LPAR1": "DEMOA2", "LPAR1": "DEMOA1"', 1))
        self.assertIn('CONTAINER model: duplicate JSON key',
                      self.run_cli('keep',model=duplicate,container=MIXED,fail=True))
        self.assertEqual(output.read_bytes(),accepted)

    def test_typed_suffix_collisions_mapping_conflicts_and_exact_solution_case(self):
        config = json.loads(MODEL.read_bytes())
        config['container_command_map']={'cpcs':{'2827-000002AB37':'CPC-A','2817-000002AB37':'CPC-B'},
            'lpars':{'CPC-A':{'JESA':'DEMOA1'},'CPC-B':{'JESA':'DEMOB1'}}}
        source=b'container cpc=2827-2ab37, image_id=(jesa), id=Solution-A\nCONTAINER CPC=2817-2AB37,IMAGE_ID=JESA,ID=solution-a\n'
        staged = classified_lines(source)['container']
        report = command_audit(staged,source,config,(),())
        self.assertEqual(list(report['solutions']),['Solution-A','solution-a'])
        self.assertEqual([r['lpar'] for r in report['rows']],['DEMOA1','DEMOB1'])
        self.assertEqual([r['mapped_serial'] for r in report['rows']],['2827-000002AB37','2817-000002AB37'])
        self.assertIn(b'IMAGE_ID=JESA,ID=Solution-A',canonical_commands(report['commands']))
        shadow=deepcopy(config)
        shadow['container_command_map']['lpars']['CPC-A']['DEMOA2']='DEMOA1'
        with self.assertRaisesRegex(ValueError,'shadows'):
            command_audit(staged,source,shadow,(),())
        collision=deepcopy(config)
        collision['container_command_map']['cpcs']['2827-111112AB37']='CPC-A'
        with self.assertRaisesRegex(ValueError,'ambiguous or conflicting'):
            command_audit(staged,source,collision,(),())
        compatible = deepcopy(config)
        compatible['container_command_map']['cpcs']['2817-000005CD17'] = compatible['container_command_map']['cpcs'].pop('2817-000002AB37')
        compatible['no89_command_map']['lpars'] = deepcopy(compatible['container_command_map']['lpars'])
        source=source.replace(b'2817-2AB37',b'2817-5CD17')
        staged=classified_lines(source)['container']
        agreement=command_audit(staged,source,compatible,('no89',),())
        self.assertEqual(agreement['rows'][0]['mapped_serial'],'2827-000002AB37')
        incompatible=deepcopy(compatible)
        # An active legacy image alias that differs from the dedicated alias for the same LPAR.
        incompatible['no89_command_map']['lpars']['CPC-A']['JESA']='DEMOA2'
        with self.assertRaisesRegex(ValueError,'conflicting image'):
            command_audit(staged,source,incompatible,('no89',),())
        # Even text labels that could become spreadsheet formulas are escaped in CSV.
        agreement['rows'][0]['cpc']='=formula()'
        self.assertIn(b"\"'=formula()\"",csv_bytes(agreement))

    def test_model_catalog_task_preserves_the_last_good_declaration_audit(self):
        catalog = [sys.executable, str(ROOT/'model_catalog.py'), '--db', str(self.directory/'reports.db')]
        scope = ['container-demo', '2025-01']
        inputs = [str(EX/'synthetic70.rdw'), str(EX/'evidence89.rdw'), '--model', str(MODEL),
                  '--map', str(EX/'synthetic70-map.csv'), '--container-commands']
        def call(command, *extra):
            return subprocess.run([*catalog, command, *scope, *extra], capture_output=True)
        built = call('build', *inputs, str(MIXED))
        self.assertEqual(built.returncode, 0, built.stderr)
        first = self.directory / 'catalog-first.zip'
        exported = call('export', str(first))
        self.assertEqual(exported.returncode, 0, exported.stderr)
        with ZipFile(first) as archive:
            self.assertEqual(archive.read('container-input.txt'), MIXED.read_bytes())
        invalid = self.file('invalid-task.txt', b'IGNORE CONTAINER\n')
        failed = call('build', *inputs, str(invalid))
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b'IGNORE CONTAINER directives are not supported', failed.stderr)
        retained = self.directory/'catalog-last.zip'
        exported = call('export', str(retained))
        self.assertEqual(exported.returncode, 0, exported.stderr)
        self.assertEqual(retained.read_bytes(), first.read_bytes())

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_capacity_opens_container_table_and_exposes_all_downloads(self):
        with ZipFile(self.run_cli('page',container=MIXED)) as report:
            summary=report.read('summary.html').decode()
            page=report.read('container-declarations.html').decode()
        follow = """<script>document.querySelector('a[href="container-declarations.html"]').click()</script>"""
        probe = """<script>
const scopes=[...document.querySelectorAll('tbody tr')].map(row=>[...row.cells].map(c=>c.textContent));
const files=[...document.querySelectorAll('a[download]')].map(a=>a.download);
fetch('/result',{method:'POST',body:JSON.stringify({scopes,files})});
</script>"""
        got=run_browser_page(summary+follow,os.environ['COST_ANALYZER_TEST_BROWSER'],{'/container-declarations.html':page+probe})
        self.assertEqual(got.get('files'),[ARTIFACTS[0],ARTIFACTS[1],ARTIFACTS[2],ARTIFACTS[3]],got)
        self.assertEqual([r[3:6] for r in got['scopes']],
                         [['LPAR1','CPC-A','DEMOA1'],['LPAR2','CPC-A','DEMOA2'],['LPARB','CPC-B','DEMOB1']])
