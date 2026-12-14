"""Dated family membership in the normal monthly report and related price scopes."""
import csv
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import model_commands
import mvm
import scenario_pricing
import single_version_charging as svc
from test_pricingplex_mvm import A, B, EXAMPLES, FAMILY, FIRST, SECOND, document, family, payload, report

MODEL = EXAMPLES / "mvm-version-history-model.json"
JAN, FEB = "2025-01", "2025-02"
THIRD = "DEMO-DECLARED"


def settings():
    return json.loads(MODEL.read_text())


class VersionHistoryTests(unittest.TestCase):
    def test_cli_bmc_months_roster_union_and_csv(self):
        with TemporaryDirectory() as tmp, report(Path(tmp), model_path=MODEL) as archive:
            evidence = json.loads(archive.read('mvm-monthly.json'))
            exported = list(csv.DictReader(StringIO(archive.read('mvm-monthly.csv').decode('utf-8-sig'))))
            plex = payload(archive)
            _, preview = document(archive)
        self.assertEqual(preview['pricing_plex'], plex)
        self.assertEqual(evidence['configuration']['version_months'], settings()['mvm']['version_months'])
        self.assertEqual(len(exported), 12)
        for i, (usage, roster) in enumerate(((JAN, [FIRST, SECOND]), (FEB, [FIRST, THIRD]))):
            month = evidence['months'][i]
            self.assertEqual(month['usage'], usage)
            self.assertEqual(month['families'][FAMILY], roster)
            self.assertEqual(family(plex['months'][i])['versions'], roster)
            for cpc in (A, B):
                rows = [r for r in month['rows'] if r['cpc'] == cpc]
                self.assertEqual([r['version'] for r in rows], [None, *roster])
                flags = [r['product'] for r in preview['monthly'][i]['rows'] if r['cpc'] == cpc and r.get('mvm_version')]
                self.assertCountEqual(flags, roster)
            for row in exported[i*6:i*6+6]:
                self.assertEqual(row['Usage month'], usage)
                self.assertEqual(json.loads(row['Configured family versions (JSON)']), roster)
        jan, feb = map(family, plex['months'])
        high = jan['hours'][2]
        self.assertEqual(high['contributors'][A]['lpars'], {'DEMOA1':'100', 'DEMOA2':'55'})
        self.assertEqual([high['contributors'][c]['msu'] for c in (A, B)], ['155', '100'])
        self.assertEqual(jan['levels'][0], ['255', ['2025-02-01T22:00:00']])
        self.assertEqual(feb['month_members'], [A])
        self.assertEqual([h['msu'] for h in feb['hours']], ['70','85','100','145'])
        self.assertEqual(feb['levels'][0], ['145', ['2025-02-02T03:00:00']])

    def test_calendar_selects_february_roster_before_plex_exit(self):
        def edit(model):
            model.update(settings(), usage_period='calendar')
        with TemporaryDirectory() as tmp, report(Path(tmp), edit=edit) as archive:
            [month] = payload(archive)['months']
        scope = family(month)
        self.assertEqual(scope['versions'], [FIRST, THIRD])
        self.assertEqual([h['msu'] for h in scope['hours']], ['200','200','100','145','70','85','100','145'])
        self.assertEqual(scope['hours'][2]['contributors'][B]['status'], 'inactive')
        self.assertEqual(scope['hours'][4]['contributors'][B]['status'], 'nonmember')

    def test_new_member_survives_exclusion_and_departed_version_cannot_rescue_hour(self):
        def edit(model):
            model.update(settings())
            model['exclude89'] = [
                dict(cpc=A, products=[FIRST], start='2025-02-02T00:00:00', resume='2025-02-02T01:00:00'),
                dict(cpc=A, products=[FIRST, THIRD], start='2025-02-02T02:00:00', resume='2025-02-02T03:00:00')]
        with TemporaryDirectory() as tmp, report(Path(tmp), edit=edit, missing_activity=[('DM01',5)],
                                                missing_capacity=[('DM02',7,0)]) as archive:
            hours = family(payload(archive)['months'][1])['hours']
        self.assertEqual([h['contributors'][A]['status'] for h in hours],
                         ['active','unknown_activity','excluded','missing_capacity'])
        self.assertEqual([h['msu'] for h in hours], ['70',None,None,None])

    def test_dated_and_unchanged_families_and_one_remaining_version(self):
        model = settings()
        model['products'].update(X={}, Y={})
        model['mvm']['families']['Static'] = ['X','Y']
        model['mvm']['version_months'][FAMILY][FEB] = [THIRD]
        hour = dict(hour='2025-02-02T00:00:00', cpc=A, complete=True, lpar_means={'DEMOA1':'70'},
                    product_means={THIRD:'70','X':'0','Y':'0'}, active_product_lpars={THIRD:['DEMOA1'],'X':[],'Y':[]})
        rows = mvm.build({'hours':[hour]}, model)['months'][0]['rows']
        self.assertEqual([r['version'] for r in rows], [None, THIRD, None, 'X', 'Y'])
        self.assertEqual([r['levels'][0][0] for r in rows], ['70','70','0','0','0'])

    def test_exact_product_cpc_month_price_and_svc_scope(self):
        model = settings()
        model['mvm']['cpc_months'][B] = [FEB]
        result = dict(hours=[dict(cpc=c, hour=h) for c in (A,B) for h in (model['start'],'2025-02-02T00:00:00')],
                      peaks=[dict(product=SECOND, cpc=c, estimated_period_peak_charge='10') for c in (A,B)],
                      group_peaks=[dict(product=SECOND, cpcs=cs, estimated_period_peak_charge='10') for cs in ([B],[A,B])])
        mvm.withhold_period_prices(result, model)
        self.assertEqual([r['estimated_period_peak_charge'] for r in result['peaks']+result['group_peaks']],
                         [None, '10', '10', None])
        model['planning_bounds_utc'] = dict(start='2025-02-01T18:00:00Z', end='2025-02-02T02:00:00Z')
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'activity.csv'
            path.write_text('cpc,lpar,hour,product,active\n')
            context = scenario_pricing.product_context(model, path)
        groups = {(g['cpc'],g['product']):g['mvm_months'] for g in context['groups']}
        self.assertEqual([groups[A, SECOND],groups[A, THIRD],groups[B, SECOND]], [[JAN],[FEB],[]])
        model['mvm']['version_months'][FAMILY][FEB] = [THIRD]
        terms = svc.pack(mvm.Scope(model).policy, [(SECOND,FIRST,JAN,'2025-03')])
        _, _, audit = svc.evaluate(model, svc.json_bytes(terms))
        rows = [r for r in audit['rows'] if r['in_model']]
        self.assertEqual([r['modeled_family'] for r in rows], [FAMILY, None])
        self.assertEqual([r['concurrent_modeled_mvm_cpcs'] for r in rows], [[A], []])

    def test_invalid_and_ambiguous_history(self):
        model = settings()
        model['products']['OTHER'] = {}
        for history in (None, {}, [], {'unknown':{}}, {FAMILY:{JAN:[FIRST]}}, {FAMILY:{JAN:[FIRST],'2025-2':[FIRST]}},
                        {FAMILY:{JAN:[FIRST],FEB:[FIRST],'2025-03':[FIRST]}},
                        *({FAMILY:{JAN:[FIRST],FEB:bad}} for bad in (None, [], FIRST, [[]], [SECOND,SECOND], ['OTHER']))):
            model['mvm']['version_months'] = history
            with self.subTest(history=history), self.assertRaisesRegex(ValueError, 'version_months'):
                mvm.Scope(model)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'ambiguous.json'
            path.write_text(MODEL.read_text().replace('"2025-01":', '"2025-01": ["DEMO-V2"], "2025-01":'))
            with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
                model_commands.load(path)
