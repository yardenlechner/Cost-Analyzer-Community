"""Observed tenant class service in an explicitly scoped product window."""
from collections import defaultdict
from datetime import datetime, timedelta
from fractions import Fraction

from attribution import class_period_seconds, interval_id, section_bytes
from exclude89 import eligible_members, for_product
from gp_control import _display
import smf72

BASIS = ("Observed SMF 72-3 tenant report-class GP time and million software service units at the exact matching "
         "RMF 70-1 rate. These are overlapping LPAR observations in product context, not product CPU or R4HA. "
         "Never add these rows to ordinary report-class or service-class work. No container identity, eligibility, "
         "discount or charge is inferred.")


class Capture:
    def __init__(self, *, retain_local_hours=False):
        self.intervals = defaultdict(dict)
        self.issues = defaultdict(set)
        self.service_definitions = defaultdict(set)
        self.hours = {}
        self.local_hours = defaultdict(list) if retain_local_hours else None

    def service_definition(self, key, definition):
        if definition:
            self.service_definitions[key].add(definition)

    def add(self, record, rows):
        first = rows[0]
        local = datetime.fromisoformat(first["interval_start_local"])
        try:
            key = interval_id(record,first["sid"],local,timedelta(milliseconds=first["duration_ms"]),check_samples=False)
        except ValueError:
            return  # An unplaceable record cannot supply an observation for a known writer interval.
        if not first["policy_available"] or not first["policy"] or not first["class_name"]:
            self.issues[key].add("tenant_policy_or_class_identity_unavailable")
            return
        label = (first["policy"],first["class_name"])
        observed = self.intervals[key]
        if label in observed:
            observed[label] = (local,"",None,"duplicate_tenant_class_interval")
            return
        definition = smf72.name(section_bytes(record,1,128)[176:184])  # R723MIDN when present
        seconds = None
        issue = None
        if (smf72.name(record[18:22]) != "RMF" or section_bytes(record,0,104)[30] & 0x40
                or not first["activity_available"]):
            issue = "tenant_activity_unavailable"
        else:
            try:
                control = section_bytes(record,1,248)
                if not 1 <= len(rows) <= 8 or {row["period"] for row in rows} != set(range(1,len(rows)+1)):
                    raise ValueError("invalid tenant class period roster")
                seconds = sum(seconds for _,seconds in class_period_seconds(record,rows,control,require_measured=True))
            except ValueError:
                issue = "unavailable_tenant_period_or_gp_fields"
        observed[label] = (local,definition,seconds,issue)

    def bind(self, capacities, classes, local_starts, selected_hours):
        """Use only intervals admitted by the independent service and capacity profile validator."""
        buckets = defaultdict(list)
        for key, (member,_) in capacities.items():
            utc_hour = key[-2].replace(minute=0,second=0,microsecond=0).isoformat()
            idx = (*member,utc_hour)
            if idx in selected_hours:
                buckets[idx].append(key)
        for idx, keys in buckets.items():
            keys.sort(key=lambda key:key[-2])
            if self.local_hours is not None:
                first_local = local_starts[keys[0]]
                offset = first_local - keys[0][-2].replace(tzinfo=None)
                coverage = all(local_starts[key] - key[-2].replace(tzinfo=None) == offset for key in keys)
                labels = {local_starts[key].replace(minute=0, second=0, microsecond=0) for key in keys}
                clean = coverage and len(labels) == 1 and first_local in labels
                for label in labels:
                    self.local_hours[(*idx[:2],label.isoformat())].append((idx,clean))
            writers = {key[:4] for key in keys}
            policies = {label[0] for key in keys for label in classes[key]}
            definitions = {name for key in keys for name in self.service_definitions.get(key,())}
            if len(writers) != 1 or len(policies) != 1:
                self.hours[idx] = dict(status="ambiguous_writer_or_policy")
                continue
            if len(definitions) > 1:
                self.hours[idx] = dict(status="ambiguous_service_definition")
                continue
            writer, policy = next(iter(writers)), next(iter(policies))
            definition = next(iter(definitions),None)
            observed = []
            issues = set()
            for key in keys:
                utc, duration = key[-2:]
                matched = {}
                if key in self.issues:
                    issues.update(self.issues[key])
                for (record_policy,name), (local,record_definition,seconds,issue) in self.intervals.get(key, {}).items():
                    if record_policy != policy:
                        issues.add("tenant_policy_does_not_match_service_policy")
                        continue
                    if local != local_starts[key]:
                        seconds, issue = None,"tenant_local_clock_does_not_match_writer"
                    elif definition and record_definition and definition != record_definition:
                        seconds, issue = None,"tenant_service_definition_does_not_match"
                    matched[name] = (seconds,issue)
                observed.append(dict(utc=utc,duration_ms=duration//timedelta(milliseconds=1),
                                     rate=capacities[key][1],classes=matched))
            self.hours[idx] = dict(status="matched",writer=writer,policy=policy,service_definition=definition,
                                   intervals=observed,issues=sorted(issues))
        self.intervals.clear()
        self.issues.clear()
        self.service_definitions.clear()

    def at_local_hour(self, cpc, lpar, local, policy, name):
        """Return only the explicitly named class on a uniquely matched complete local hour."""
        candidates = self.local_hours.get((cpc, lpar, local), ())
        if not candidates:
            return blank("missing_local_hour")
        if len(candidates) != 1 or not candidates[0][1]:
            return blank("ambiguous_local_hour")
        idx, _ = candidates[0]
        observed = self.hours[idx]
        if observed["status"] != "matched":
            return blank(observed["status"])
        context = dict(hour_utc=idx[-1], **dict(zip(WRITER_FIELDS, observed["writer"])),
                       service_definition=observed["service_definition"])
        if observed["policy"] != policy:
            return dict(context, **blank("tenant_policy_does_not_match_writer"))
        return dict(context, **class_hour(observed, name))

    def window(self, report, coverage, hours):
        """Anchor to the ordinary product endpoint, then independently qualify each preceding hour."""
        cpc, product = report["cpc"],report["product"]
        if report["status"] != "available":
            return dict(status="unavailable_product_window", basis=BASIS, rows=[])
        accounting = report["accounting"]
        scoped = []
        by_local = defaultdict(list)
        for row in coverage["rows"]:
            local, lpar = row["hour_local"], row["lpar"]
            utc = row["hour_utc"]
            status = product_status(hours.get(local),product,lpar)
            # Test clocks on all eligible LPARs, including those with absent tenant evidence.
            if status == "eligible" and utc is not None:
                by_local[local].append(utc)
            if status == "eligible" and utc is None:
                status = row["status"]
            observed = self.hours.get((cpc,lpar,utc)) if status == "eligible" else None
            if status == "eligible" and observed is None:
                status = "missing_local_hour"
            elif observed is not None and observed["status"] != "matched":
                status = observed["status"]
            item = dict(hour_local=local,hour_utc=utc if status == "eligible" else None,lpar=lpar,scope_status=status)
            scoped.append((item,observed))
        expected = defaultdict(set)
        for item, observed in scoped:
            if len(set(by_local[item["hour_local"]])) > 1 and item["scope_status"] == "eligible":
                item.update(scope_status="conflicting_product_writer_clocks",hour_utc=None)
            if item["scope_status"] == "eligible":
                for interval in observed["intervals"]:
                    expected[item["lpar"],observed["writer"],observed["policy"],observed["service_definition"]].update(interval["classes"])
        rows = []
        for item, observed in scoped:
            row = dict(cpc=cpc,product=product,selected_hour_local=report["selected_hour"],
                       window_start_local=accounting["window_start"],window_end_exclusive_local=accounting["window_end_exclusive"],
                       **item)
            if item["scope_status"] != "eligible":
                rows.append(dict(row,**blank("outside_scope")))
                continue
            writer = observed["writer"]
            row.update(dict(zip(WRITER_FIELDS,writer)),policy=observed["policy"],service_definition=observed["service_definition"])
            labels = expected[item["lpar"],writer,observed["policy"],observed["service_definition"]]
            if not labels:
                rows.append(dict(row,**blank("no_tenant_observations", observed["issues"],len(observed["intervals"]))))
                continue
            for name in sorted(labels):
                rows.append(dict(row,**class_hour(observed,name)))
        return dict(status="available",basis=BASIS,rows=rows)


def product_status(hour, product, lpar):
    if hour is None:
        return "outside_local_period"
    if not hour["complete"] or product not in hour["active_product_lpars"]:
        return "incomplete_product_hour"
    decision = for_product(hour,product)
    if decision and (decision["status"] == "excluded" or lpar in decision["withheld_active_lpars"]):
        return "excluded_product_lpar"
    if product not in hour["product_means"]:
        return "incomplete_product_hour"
    return "eligible" if lpar in eligible_members(hour,product) else "inactive_product_lpar"


WRITER_FIELDS = ("sysplex", "system", "sid", "writer_partition")
COUNT_FIELDS = ("expected_intervals", "measured_intervals", "missing_intervals", "unusable_intervals")
VALUE_FIELDS = ("gp_seconds", "million_su", "known_gp_seconds", "known_million_su")
CSV_FIELDS = ("product", "cpc", "selected_hour_local", "window_start_local", "window_end_exclusive_local", "lpar",
              "hour_local", "hour_utc", "scope_status", *WRITER_FIELDS, "policy", "service_definition", "tenant_class", "observation_status",
              *COUNT_FIELDS, *VALUE_FIELDS, "issues")


def blank(status, issues=(), expected=None):
    return dict(tenant_class=None,observation_status=status,expected_intervals=expected,
                **dict.fromkeys((*COUNT_FIELDS[1:],*VALUE_FIELDS)),issues=list(issues),intervals=[])


def class_hour(hour, name):
    measured = missing = unusable = 0
    known_seconds = known_su = Fraction()
    issues = set(hour["issues"])
    intervals = []
    for interval in hour["intervals"]:
        seen = interval["classes"].get(name)
        seconds, su, issue = None, None, None
        if seen is None:
            missing += 1
            status = "missing"
        else:
            seconds,issue = seen
            if issue is None:
                su = seconds*interval["rate"]
                measured += 1
                known_seconds += seconds
                known_su += su
                status = "measured"
            else:
                unusable += 1
                issues.add(issue)
                status = "unusable"
        intervals.append(dict(start_utc=interval["utc"].isoformat(),duration_ms=interval["duration_ms"],status=status,
                              gp_seconds=_display(seconds),million_su=_display(su),issue=issue))
    complete = not (missing or unusable)
    status = "measured" if complete else "partial" if measured else "unavailable" if unusable else "missing"
    return dict(tenant_class=name,observation_status=status,expected_intervals=len(intervals),measured_intervals=measured,
                missing_intervals=missing,unusable_intervals=unusable,gp_seconds=_display(known_seconds) if complete else None,
                million_su=_display(known_su) if complete else None,known_gp_seconds=_display(known_seconds) if measured else None,
                known_million_su=_display(known_su) if measured else None,issues=sorted(issues),intervals=intervals)


def csv_bytes(evidence):
    """Match the browser's filtered export format, retaining null as a blank field."""
    def literal(value, field):
        if value is None:
            return ""
        text = "|".join(value) if field == "issues" else str(value)
        if field not in (*COUNT_FIELDS,*VALUE_FIELDS) and (text.startswith(("\t","\r","\n"))
                or text.lstrip().startswith(("=","+","-","@"))):
            text = "'" + text
        return '"'+text.replace('"','""')+'"'
    lines = [','.join(literal(field,'heading') for field in CSV_FIELDS)]
    lines.extend(','.join(literal(row.get(field),field) for field in CSV_FIELDS) for row in evidence["rows"])
    return ('\n'.join(lines)+'\n').encode('utf-8-sig')
