"""Inventory the evidence available for each modeled usage month."""
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
from struct import unpack_from
import json
import re

from contract import literal_cell
from historical_peak_reference import fields, label, unique
from hourly_msu import observation, scope_native_conflict
from licensing import full_hour, local_time
from native_scrt_hardware import SCOPE_FIELDS, span_json
from native_scrt_p5 import FORMAT, NAME, gaps, m5_coverage, native_hour, only, report_context, validate_machine_scope
from scenario import parse_hour
from smf89 import text_field
from usage_period import HOUR, Policy, site_hour

SCHEMA = 'workbench-monthly-evidence-readiness-v1'
M5_HEADER = ['', 'SYSID', 'Input Data Start', '', 'Input Data End']


def native_stamp(value, context):
    # M5 prints minutes when the observed first or last record is off the hour.
    minutes = value[-2:]
    if not re.fullmatch(r'[0-5][0-9]', minutes):
        raise ValueError(f'native SCRT {context}: expected a printed site hour and minute')
    return native_hour(value[:-2]+'00', context).replace(minute=int(minutes))


def read_native(data, scope_bytes, model):
    scope = fields(json.loads(scope_bytes, object_pairs_hook=unique), SCOPE_FIELDS, 'native SCRT coverage scope')
    for key, value in scope.items():
        label(value, key)
    validate_machine_scope(scope, model)
    window = Policy(model).window(scope['usage_month'])
    start, end = (site_hour(model[key]) for key in ('start', 'end'))
    if max(start, window.start) >= min(end, window.end):
        raise ValueError('native SCRT coverage scope month does not overlap the model')
    report, run, release, printed_period, period = report_context(data, scope, set())
    m5_cpc, m5_lpars = None, []
    if 'M5' in report:
        rows = report['M5'].rows
        header = only(rows, lambda row: row == M5_HEADER, 'M5 header')
        names = [row.fields[0] for row in rows[rows.index(header)+1:] if row.fields[0] != 'CPC']
        if len(set(names)) != len(names) or any(re.fullmatch(NAME, name) is None for name in names):
            raise ValueError('native SCRT M5 writer names must be unambiguous')
        spans, sids = m5_coverage(rows, names, parse_stamp=native_stamp)
        cpc_span = spans['CPC']
        if not period[0] <= cpc_span[0] < cpc_span[1] <= period[1]:
            raise ValueError('native SCRT M5 CPC span is outside C5')
        if any(not cpc_span[0] <= span[0] < span[1] <= cpc_span[1] for span in spans.values() if span):
            raise ValueError('native SCRT M5 LPAR span is outside the M5 CPC span')
        printed_sids = [sid for sid in sids.values() if sid is not None]
        if len(set(printed_sids)) != len(printed_sids):
            raise ValueError('native SCRT M5 SYSIDs must be unambiguous')
        m5_cpc = span_json(cpc_span)
        for name in names:
            m5_lpars.append(dict(lpar=name, sysid=sids[name], **span_json(spans[name]),
                                status='reported_input' if spans[name] else 'reported_no_input',
                                in_model=name in model['cpcs'][scope['cpc']]))
    machine_type = scope['machine_type_model'].split('-')[0]
    plant, serial = scope['machine_serial'].split('-')
    return dict(**scope, format=FORMAT, release=release, run_date_time=run,
                sha256=sha256(data).hexdigest(), scope_sha256=sha256(scope_bytes).hexdigest(),
                reporting_period_printed=printed_period, c5_period=span_json(period), m5_section_present='M5' in report,
                m5_cpc=m5_cpc, m5_lpars=m5_lpars, physical_machine=[machine_type, plant, serial.lstrip('0')],
                h4=gaps(report.get('H4'), 'H4', period, f'{machine_type}-{serial}', include_unmatched=True),
                h6=gaps(report.get('H6'), 'H6', period, f'{machine_type}-{serial}'))


def clock_bounds(model, start, end):
    config = model.get('planning_bounds_utc')
    if config is None:
        return None, None, False
    try:
        first, stop = (parse_hour(config[k]) for k in ('start','end'))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None, None, True
    offset = start - first.replace(tzinfo=None)
    invalid = offset != end - stop.replace(tzinfo=None) or abs(offset) >= timedelta(days=1)
    return (first, stop), offset, invalid


def utc(hour, offset):
    return (hour - offset).replace(tzinfo=timezone.utc).isoformat() if offset is not None else None


def iso_span(start, end, offset=None):
    return dict(start_local=start.isoformat(), end_local_exclusive=end.isoformat(),
                start_utc=utc(start, offset), end_utc_exclusive=utc(end, offset))


def union(spans):
    merged = []
    for start, stop in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(stop, merged[-1][1])
        else:
            merged.append((start, stop))
    return merged


def registration_identity(record):
    # SMF89-1 system-identification section, when the extended fields are present.
    offset, size, _ = unpack_from('>IHH', record, 36)
    system = record[offset:offset+size]
    partition = text_field(system[170:178]) if size >= 178 else ''
    machine = [text_field(system[start:end]) for start,end in ((92,96),(128,132),(112,128))]
    if not all(re.fullmatch(r'[A-Z0-9]+', part) for part in machine):
        return None, partition or None
    return (machine[0],machine[1],machine[2].lstrip('0')), partition or None


class Capture:
    def __init__(self, model, native=None):
        self.model = model
        self.native = native
        self.policy = Policy(model)
        self.start, self.end = (site_hour(model[key]) for key in ('start', 'end'))
        self.clock_window, self.declared_offset, self.invalid_clock = clock_bounds(model, self.start, self.end)
        self.members = {(cpc,lpar) for cpc, roster in model['cpcs'].items() for lpar in roster}
        self.registrations = {}
        self.destinations = {}
        for entry in model.get('registration_systems', []):
            writer = entry['sid'], entry['system']
            member = entry['cpc'], entry['lpar']
            if not all(writer) or member not in self.members or writer in self.registrations or member in self.destinations:
                raise ValueError('coverage requires unique SMF 89 SID/system pairs and modeled targets')
            self.registrations[writer] = member
            self.destinations[member] = writer
        self.records = defaultdict(list)
        self.reg89 = defaultdict(list)
        self.counts89 = Counter()
        self.input_subtypes89 = Counter()
        self.boundary_conflicts = set()

    def add70(self, record, sample, item):
        member = sample.cpc, sample.lpar
        if member not in self.members:
            return
        local = sample.start
        if self.start <= local < self.end:
            self.records[(*member, local.replace(minute=0, second=0, microsecond=0))].append((sample.sid,local,item))
            return
        if self.clock_window is not None and self.start-HOUR*24 <= local < self.end+HOUR*24:
            # A neighbor can fall into the declared UTC window through a conflicting offset.
            item = observation(record, sample)
            if item.utc is not None:
                offset = local-item.utc.replace(tzinfo=None)
                overlaps = item.utc < self.clock_window[1] and item.utc + sample.duration > self.clock_window[0]
                if offset != self.declared_offset and overlaps:
                    self.boundary_conflicts.add(sample.cpc)

    def add89(self, record, rows):
        subtype = int.from_bytes(record[22:24], 'big')
        self.input_subtypes89[subtype] += 1
        if not rows:
            return
        first = rows[0]
        sid, system = first[:2]
        bucket, end, recorded, stop = (local_time(value) for value in first[2:6])
        if not self.start <= bucket < self.end:
            return
        usage = self.policy.key(bucket.replace(minute=0, second=0, microsecond=0).isoformat())
        self.counts89[usage,'records'] += 1
        entries = sum(row[6] == 'registered' for row in rows)
        self.counts89[usage,'entries'] += entries
        member = self.registrations.get((sid, system))
        if member is None:
            self.counts89[usage,'unmapped'] += 1
            return
        if any((bucket.minute,bucket.second,bucket.microsecond)) or end != bucket+HOUR or recorded >= stop:
            self.counts89[usage,'invalid'] += 1
            self.counts89[usage,member[0],'invalid'] += 1
            return
        begin, finish = max(bucket,recorded), min(end,stop)
        self.reg89[(*member,bucket)].append((entries,(begin,finish) if begin < finish else None,registration_identity(record)))

    def declarations(self, cpc, lpar):
        declarations = []
        for product, spec in self.model.get('products',{}).items():
            rule = spec.get('activity',{})
            if rule.get('type') != 'no89':
                continue
            members = rule['members']
            active = members == 'ALL' or (isinstance(members,list) and {'cpc':cpc,'lpar':lpar} in members)
            declarations.append(dict(product=product, declared_active=active))
        return declarations

    def build(self, result, native_identities, clock_conflicts, *, manual_activity=False):
        missing = dict(((row['cpc'],row['lpar'],row['timestamps'][0][:13]),len(row['timestamps']))
                       for row in result['missing'])
        rows = []
        for window, month_hours in self.policy.grouped(result['hours']):
            month_hours = list(month_hours)
            instants = sorted({hour['hour'] for hour in month_hours})
            start, end = site_hour(instants[0]), site_hour(instants[-1])+HOUR
            context = dict(usage_month=window.usage, expected_usage_hours=window.expected, modeled_hours=len(instants),
                           usage_period=span_json((window.start,window.end)),
                           smf89_records_in_modeled_window=self.counts89[window.usage,'records'],
                           smf89_registration_entries_in_modeled_window=self.counts89[window.usage,'entries'],
                           unmapped_smf89_records=self.counts89[window.usage,'unmapped'],
                           invalid_smf89_windows=self.counts89[window.usage,'invalid'])
            by_cpc = defaultdict(list)
            for row in month_hours:
                by_cpc[row['cpc']].append(row)
            cpcs = [self.cpc(window,cpc,hours,start,end,missing,native_identities,clock_conflicts)
                    for cpc,hours in sorted(by_cpc.items())]
            rows.append(dict(**context,cpcs=cpcs))
        return dict(schema=SCHEMA, usage_basis=self.policy.mode, interval_minutes=self.model['interval_minutes'],
                    input_smf89_records=sum(self.input_subtypes89.values()),
                    input_smf89_by_subtype=dict(sorted(self.input_subtypes89.items())),
                    registration_extract_complete=self.model.get('registration_extract_complete'),
                    manual_activity_supplied=manual_activity, native=self.native, months=rows)

    def cpc(self, window, cpc, rows, start, end, missing, native_identities, clock_conflicts):
        roster = self.model['cpcs'][cpc]
        hour_labels = [site_hour(row['hour']) for row in rows]
        offsets, writer_offsets = set(), defaultdict(set)
        unknown_clock = 0
        member_rows = []
        for lpar in roster:
            hours, writers, physical, partitions = [], set(), set(), set()
            physical_unknown = 0
            registration_identities = set()
            observed_starts, observed_ends = [], []
            for row, local in zip(rows,hour_labels):
                records = self.records[cpc,lpar,local]
                for sid, at, obs in records:
                    observed_starts.append(at)
                    observed_ends.append(at+obs.duration)
                    if obs.utc is None:
                        unknown_clock += 1
                    else:
                        offset = at-obs.utc.replace(tzinfo=None)
                        offsets.add(offset)
                        writer_offsets[lpar].add(offset)
                    if obs.writer is not None:
                        writers.add((sid,obs.writer[1]))
                    machine, number, names = obs.native_identity
                    names = tuple(name for name in names if name and name != 'PHYSICAL')
                    if machine and len(names)==1:
                        physical.add((machine,names[0],sid))
                        partitions.add((machine,names[0],number))
                    else:
                        physical_unknown += 1
                found = self.reg89[cpc,lpar,local]
                identities = {identity for _,_,identity in found if any(identity)}
                registration_identities.update(identities)
                spans = union([span for _,span,_ in found if span])
                raw = row['lpar_means'].get(lpar)
                hours.append(dict(hour_local=local.isoformat(), smf70_records=len(records),
                                  missing_smf70_slots=missing.get((cpc,lpar,row['hour'][:13]),0),
                                  raw_lac_msu_per_hour=str(raw) if raw is not None else None,
                                  smf70_status='missing' if raw is None else 'measured_zero' if raw==0 else 'observed',
                                  smf89_records=len(found), smf89_registration_entries=sum(count for count,_,_ in found),
                                  smf89_status='full' if full_hour(spans,local) else 'partial' if spans else 'absent',
                                  smf89_windows=[span_json(span) for span in spans]))
            registration = self.destinations.get((cpc,lpar))
            native_binding_conflict = any(
                (native_lpar and physical and any(native_lpar != rmf_lpar for _,rmf_lpar,_ in physical))
                or (machine and physical and any(list(machine) != machine_key(rmf_machine) for rmf_machine,_,_ in physical))
                for machine,native_lpar in registration_identities)
            registration_binding = ('unmapped' if registration is None else
                                    'conflict' if writers-{registration} or native_binding_conflict else
                                    'corroborated' if writers else 'unverified')
            member_rows.append(dict(lpar=lpar,hours=hours,rmf_writers=[dict(sid=sid,system=system) for sid,system in sorted(writers)],
                                    observed_smf70_period=span_json((min(observed_starts),max(observed_ends)))
                                    if observed_starts else span_json(None),
                                    physical_writers=[dict(machine=m, lpar=n, sid=sid) for m,n,sid in sorted(physical)],
                                    physical_partitions=[dict(machine=m, lpar=n, number=number)
                                                         for m,n,number in sorted(partitions)],
                                    unverified_native_records=physical_unknown,
                                    registration_writer=dict(sid=registration[0],system=registration[1]) if registration else None,
                                    registration_binding=registration_binding,
                                    physical_smf89_writers=[dict(machine=machine,lpar=name)
                                                           for machine,name in sorted(registration_identities,key=repr)],
                                    no89_declarations=self.declarations(cpc,lpar)))
        conflicting = (self.invalid_clock or cpc in self.boundary_conflicts or len(offsets)>1
                       or any((cpc,hour) in clock_conflicts for hour in hour_labels)
                       or (self.declared_offset is not None and any(offset != self.declared_offset for offset in offsets)))
        identity_conflict = (scope_native_conflict(native_identities,cpc,roster,{window.usage})
                             or any(m['registration_binding']=='conflict' for m in member_rows))
        clock = 'conflict' if conflicting else 'corroborated' if offsets and not unknown_clock else 'unverified'
        offset = next(iter(offsets)) if clock=='corroborated' else None
        for member in member_rows:
            member['model_period'] = iso_span(start,end,offset if writer_offsets[member['lpar']] else None)
            for hour in member['hours']:
                hour['hour_utc'] = utc(site_hour(hour['hour_local']),offset) if hour['smf70_records'] else None
            member['summary'] = summarize(member['hours'], self.model['interval_minutes'])
        native_check = native_assessment(self.native,window,cpc,start,end,member_rows,clock,identity_conflict)
        combined = summarize([h for member in member_rows for h in member['hours']],self.model['interval_minutes'])
        blockers = []
        if identity_conflict:
            blockers.append('writer_identity_conflict')
        if clock != 'corroborated':
            blockers.append('writer_clock_'+clock)
        if (start,end) != (window.start,window.end):
            blockers.append('model_covers_part_of_usage_month')
        if combined['smf70_hours_missing']:
            blockers.append('smf70_hours_missing')
        if combined['smf89_hours_full'] != combined['writer_hours'] or self.counts89[window.usage,cpc,'invalid']:
            blockers.append('smf89_windows_incomplete')
        if any(m['registration_binding']!='corroborated' for m in member_rows):
            blockers.append('smf89_writer_binding_incomplete')
        if self.model.get('registration_extract_complete') is not True:
            blockers.append('smf89_extract_completeness_unconfirmed')
        if native_check['status'] == 'blocked':
            blockers.append('native_comparison_blocked')
        return dict(cpc=cpc, model_period=iso_span(start,end,offset), clock_status=clock, identity_conflict=identity_conflict,
                    summary=combined, blockers=blockers, coverage_status='requires_review' if blockers else 'covered_usage_window',
                    native_assessment=native_check,lpars=member_rows)


def summarize(hours, step):
    return dict(
        writer_hours=len(hours),
        smf70_records=sum(h['smf70_records'] for h in hours),
        smf70_expected_slots=len(hours)*(60//step),
        smf70_missing_slots=sum(h['missing_smf70_slots'] for h in hours),
        smf70_hours_complete=sum(h['smf70_status']!='missing' for h in hours),
        smf70_hours_zero=sum(h['smf70_status']=='measured_zero' for h in hours),
        smf70_hours_missing=sum(h['smf70_status']=='missing' for h in hours),
        smf89_records=sum(h['smf89_records'] for h in hours),
        smf89_writer_hour_buckets=sum(h['smf89_records']>0 for h in hours),
        smf89_registration_entries=sum(h['smf89_registration_entries'] for h in hours),
        smf89_hours_full=sum(h['smf89_status']=='full' for h in hours),
        smf89_hours_partial=sum(h['smf89_status']=='partial' for h in hours),
        smf89_hours_absent=sum(h['smf89_status']=='absent' for h in hours))


def machine_key(machine):
    machine_type, plant, serial = machine.split('-')
    return [machine_type,plant,serial.lstrip('0')]


def native_assessment(native, window, cpc, start, end, members, clock, identity_conflict):
    if native is None:
        return dict(status='not_supplied',issues=[])
    if (cpc,window.usage) != (native['cpc'],native['usage_month']):
        return dict(status='other_scope',issues=[])
    issues = []
    if native['c5_period'] != span_json((window.start,window.end)):
        issues.append('native_c5_and_model_usage_windows_differ')
    if clock != 'corroborated':
        issues.append('native_comparison_requires_corroborated_clock')
    if identity_conflict:
        issues.append('local_writer_identity_conflict')
    if not native['m5_section_present']:
        issues.append('native_m5_absent')
    if any(not native[section]['section_present'] for section in ('h4','h6')):
        issues.append('native_gap_section_absent')
    printed = {row['lpar']:row for row in native['m5_lpars']}
    if any(r['status']=='reported_input' and not r['in_model'] for r in printed.values()):
        issues.append('native_m5_has_input_outside_modeled_roster')
    for member in members:
        lpar = member['lpar']
        row = printed.get(lpar)
        if not row or row['status']!='reported_input':
            issues.append('native_m5_lpar_input_unavailable:'+lpar)
            continue
        if not datetime.fromisoformat(row['start_local']) <= start < end <= datetime.fromisoformat(row['end_local_exclusive']):
            issues.append('native_m5_lpar_span_differs:'+lpar)
        writers = member['physical_writers']
        if not writers or member['unverified_native_records']:
            issues.append('native_writer_unverified:'+lpar)
        if any(machine_key(w['machine'])!=native['physical_machine'] or w['lpar']!=lpar or w['sid']!=row['sysid']
               for w in writers):
            issues.append('native_m5_writer_mismatch:'+lpar)
    for section in ('h4','h6'):
        for gap in native[section]['gaps']:
            unmatched = gap.get('category') == 'unmatched_70_89'
            if any(gap['start_local'] <= hour['hour_local'] < gap['end_local_exclusive']
                   and hour['smf70_records']
                   and (not unmatched or (hour['smf70_status'] != 'missing' and hour['smf89_status'] == 'full'
                                            and member['registration_binding'] == 'corroborated'))
                   for member in members if section == 'h6' or member['lpar'] == gap['member']
                   for hour in member['hours']):
                source = 'matched_smf70_and_smf89' if unmatched else 'observed_smf70'
                issues.append(f"native_{section}_gap_overlaps_{source}:{gap['member']}:{gap['start_local']}")
    return dict(status='blocked' if issues else 'scope_corroborated',issues=issues)


CSV_SCOPE = ('usage_month','usage_basis','cpc','lpar','model_start_local','model_end_local_exclusive',
             'model_start_utc','model_end_utc_exclusive','clock_status','coverage_status','registration_binding',
             'native_assessment','native_h4_lpar_hours','native_h6_cpc_hours')


def json_bytes(report):
    return (json.dumps(report,indent=2,ensure_ascii=False)+'\n').encode()


def csv_bytes(report):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    sample = report['months'][0]['cpcs'][0]['summary']
    writer.writerow((*CSV_SCOPE,*sample))
    for month in report['months']:
        for cpc in month['cpcs']:
            native = report['native']
            check = cpc['native_assessment']['status']
            selected_reference = native and check not in ('not_supplied','other_scope')
            for member in [None,*cpc['lpars']]:
                period = (member or cpc)['model_period']
                # Native totals are CPC report context. Leave the LPAR rows scalar and use the JSON for gap details.
                h4 = native['h4']['reported_total'] if selected_reference and member is None else None
                h6 = native['h6']['reported_total'] if selected_reference and member is None else None
                writer.writerow((month['usage_month'],report['usage_basis'],literal_cell(cpc['cpc']),
                                 literal_cell(member['lpar']) if member else None,*period.values(),cpc['clock_status'],
                                 cpc['coverage_status'],member['registration_binding'] if member else None,check,h4,h6,
                                 *((member or cpc)['summary'][key] for key in sample)))
    return stream.getvalue().encode('utf-8-sig')
