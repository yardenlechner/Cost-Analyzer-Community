"""Operator import for the sectioned native SCRT 28.2.3 P5 layout in this project."""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
import re

from historical_peak_reference import MONTHS, fields, label, unique
from scrt_native_csv import sections
from usage_period import BMC, HOUR, Policy, site_hour
import smf70
from scrt_reference import known_cases

FORMAT = "IBM SCRT 28.2.3 native CP037 CSV, 0x15 record separators"
SCOPE_FIELDS = "cpc product product_id machine_serial machine_type_model usage_month clock_basis"
PRODUCT_ID = r"[0-9]{4}-[A-Z0-9]{3}"
NAME = r"[A-Z0-9@$#]{1,8}"
HOUR_PATTERN = r"([0-9]{2}) ([A-Z][a-z]{2}) ([0-9]{4}) - ([0-9]{2}):00"
PERIOD_PATTERN = (r"([0-9]{1,2}) ([A-Z][a-z]{2}), ([0-9]{4}) - "
                  r"([0-9]{1,2}) ([A-Z][a-z]{2}), ([0-9]{4}) inclusive \(([0-9]+) days\)")
P5_HEADER = ["Product Name", "Product ID", "Highest", "Date/Time", ""]
MLC_HEADER = ["MLC Product Name", "MLC Product ID", "Tool MSUs", "Customer MSUs", "Customer Comments (255 chars max)"]


def only(rows, predicate, context, *, optional=False):
    matches = [row for row in rows if predicate(row.fields)]
    if not matches and optional:
        return None
    if len(matches) != 1:
        raise ValueError(f"native SCRT {context}: expected exactly one row, found {len(matches)}")
    return matches[0]


def heading(rows, title, context):
    row = only(rows, lambda cells: cells[0] == title, context)
    if row.fields != [title]:
        raise ValueError(f"malformed native SCRT {context} heading at record {row.number}")


def scalar(rows, key, context):
    row = only(rows, lambda cells: cells[0] == key, context)
    if len(row.fields) != 2 or not row.fields[1]:
        raise ValueError(f"malformed native SCRT {context} at record {row.number}")
    return row.fields[1]


def integer(value, context, *, optional=False):
    if optional and not value:
        return None
    if re.fullmatch(r"[0-9]{1,12}", value) is None:
        raise ValueError(f"native SCRT {context}: expected a nonnegative printed integer")
    return int(value)


def native_date(day, month, year, hour="00"):
    if month not in MONTHS:
        raise ValueError("unsupported native SCRT month label")
    try:
        return datetime(int(year), MONTHS.index(month)+1, int(day), int(hour))
    except ValueError as exc:
        raise ValueError(f"invalid native SCRT calendar label: {exc}") from exc


def native_hour(value, context):
    match = re.fullmatch(HOUR_PATTERN,value)
    if match is None:
        raise ValueError(f"native SCRT {context}: expected a whole printed site hour")
    return native_date(*match.groups())


def selector(raw, model):
    scope = fields(json.loads(raw,object_pairs_hook=unique), SCOPE_FIELDS, "native SCRT scope")
    for key,value in scope.items():
        label(value,key)
    if scope["product"] not in model.get("products",{}):
        raise ValueError("native SCRT scope CPC and product must match the model")
    if not re.fullmatch(PRODUCT_ID,scope["product_id"]):
        raise ValueError("native SCRT scope needs one IBM product ID")
    binding = model["products"][scope["product"]].get("activity") or {}
    if binding.get("type") != "registration89" or binding.get("product_ids") != [scope["product_id"]]:
        raise ValueError("native SCRT scope requires the same single registration89 product ID in the model")
    validate_machine_scope(scope, model)
    return scope


def validate_machine_scope(scope, model):
    if scope["clock_basis"] != "site_local":
        raise ValueError("native SCRT scope requires clock_basis site_local; the report has no UTC offset")
    if scope["cpc"] not in model["cpcs"]:
        raise ValueError("native SCRT scope CPC must match the model")
    if re.fullmatch(r"[A-Z0-9]{2}-[A-Z0-9]{1,16}", scope["machine_serial"]) is None:
        raise ValueError("native SCRT scope needs the B5 machine serial (plant-sequence)")
    if re.fullmatch(r"[0-9A-F]{4}-[A-Z0-9]{3}", scope["machine_type_model"]) is None:
        raise ValueError("native SCRT scope needs the B5 machine type and model")


def reporting_period(printed, usage):
    match = re.fullmatch(PERIOD_PATTERN,printed)
    if match is None:
        raise ValueError("unsupported native SCRT C5 reporting period")
    parts = match.groups()
    start = native_date(*parts[:3])
    end = native_date(*parts[3:6]) + 24*HOUR
    if start >= end or int(parts[6]) != (end-start).days:
        raise ValueError("native SCRT C5 reporting period and printed day count disagree")
    expected = Policy({"usage_period":BMC}).window(usage)
    if (start,end) != (expected.start,expected.end):
        raise ValueError("native SCRT C5 reporting period differs from the selected usage month")
    return start,end


def p5_fields(rows, product_id):
    heading(rows,"PRODUCT MAX CONTRIBUTORS","P5")
    header = only(rows,lambda r:r[:5]==P5_HEADER,"P5 contributor header")
    pos = rows.index(header)
    if pos != 2 or rows[0].fields != ["PRODUCT MAX CONTRIBUTORS"] or len(header.fields) <= 5:
        raise ValueError("unsupported native SCRT P5 contributor layout")
    qualifier = rows[pos-1].fields
    kinds = qualifier[5:]
    names = header.fields[5:]
    if (len(qualifier)!=len(header.fields) or qualifier[:5]!=[""]*5 or "LPAR" not in kinds
            or any(kind not in ("LPAR","GROUP") for kind in kinds)
            or any(re.fullmatch(NAME,name) is None for name in names)
            or len(set(zip(kinds,names))) != len(names)):
        raise ValueError("unsupported or duplicate native SCRT P5 contributor columns")
    observed = {}
    for row in rows[pos+1:]:
        cells=row.fields
        if (len(cells)!=len(header.fields) or not cells[0] or re.fullmatch(PRODUCT_ID,cells[1]) is None
                or cells[4]):
            raise ValueError(f"malformed native SCRT P5 product row at record {row.number}")
        if cells[1] in observed:
            raise ValueError(f"duplicate native SCRT P5 product ID {cells[1]}")
        observed[cells[1]]=row
    if product_id not in observed:
        raise ValueError(f"native SCRT P5 product {product_id} is absent")
    row=observed[product_id]
    name, _, value, stamp = row.fields[:4]
    highest=integer(value,"P5 Highest")
    lpars,groups={},{}
    for kind, key, cell in zip(kinds,names,row.fields[5:]):
        target=lpars if kind=="LPAR" else groups
        target[key]=integer(cell,f"P5 {kind} {key}",optional=True)
    values=[*lpars.values(),*groups.values()]
    subtotal=sum(v for v in values if v is not None)
    if subtotal > highest or (None not in values and subtotal != highest):
        raise ValueError("native SCRT P5 Highest disagrees with the printed contributor columns")
    return row.number,name,highest,stamp,lpars,groups


def check_e5(rows, product_id, product_name, value):
    heading(rows,"PRODUCT SUMMARY INFORMATION","E5")
    header = only(rows,lambda r:r==MLC_HEADER,"E5 MLC product header")
    pos = rows.index(header)
    if pos != 1 or rows[0].fields != ["PRODUCT SUMMARY INFORMATION"]:
        raise ValueError("unsupported native SCRT E5 MLC header order")
    relevant=[]
    for row in rows[pos+1:]:
        if row.fields[0] == "IPLA Product Name":
            break
        relevant.append(row)
    chosen = only(relevant,lambda r:len(r)>1 and r[1]==product_id,"E5 MLC product")
    if len(chosen.fields)<3 or chosen.fields[0]!=product_name or integer(chosen.fields[2],"E5 Tool MSUs")!=value:
        raise ValueError("native SCRT E5 MLC row disagrees with selected P5 product")


def m5_coverage(rows, lpars, *, parse_stamp=native_hour):
    heading(rows,"SMF / SCRT89 INPUT DATA STATISTICS","M5")
    only(rows,lambda r:r==["","SYSID","Input Data Start","","Input Data End"],"M5 input statistics header")
    coverage, sids = {}, {}
    for name in ["CPC",*lpars]:
        row=only(rows,lambda r:r[0]==name,f"M5 {name} input coverage")
        if len(row.fields)!=5 or row.fields[3] or (name=="CPC" and row.fields[1]):
            raise ValueError(f"unsupported native SCRT M5 coverage row for {name}")
        if row.fields[1:]==["-","-","","-"] and name!="CPC":
            coverage[name]=None
            sids[name]=None
            continue
        if name!="CPC":
            if re.fullmatch(NAME,row.fields[1]) is None:
                raise ValueError(f"unsupported native SCRT M5 SYSID for {name}")
            sids[name]=row.fields[1]
        start=parse_stamp(row.fields[2],f"M5 {name} start")
        end=parse_stamp(row.fields[4],f"M5 {name} end")
        if start>=end:
            raise ValueError(f"invalid native SCRT M5 input span for {name}")
        coverage[name]=(start,end)
    return coverage,sids


def input_coverage(rows, lpars, reported_hour):
    coverage,sids=m5_coverage(rows,lpars)
    span=coverage["CPC"]
    if span is None or not span[0] <= reported_hour < span[1]:
        raise ValueError("native SCRT P5 hour is not inside the M5 CPC input span")
    for name,value in lpars.items():
        lpar_span=coverage[name]
        if value and (lpar_span is None or not lpar_span[0] <= reported_hour < lpar_span[1]):
            raise ValueError(f"native SCRT positive P5 LPAR {name} is outside its M5 input span")
    return coverage,sids


def group_membership(section, groups):
    if not groups:
        return {}
    if section is None:
        raise ValueError("native SCRT P5 GROUP columns require the U5 group membership section")
    rows=section.rows
    heading(rows,"GROUP CAPACITY LPARs","U5")
    only(rows,lambda r:r==["Group Name","LPARs"],"U5 group membership header")
    result={}
    for name in groups:
        row=only(rows,lambda r:r[0]==name,f"U5 group {name}")
        members=[member for field in row.fields[1:] for member in re.split(r"[,\s]+",field.strip()) if member]
        if not members or len(members)!=len(set(members)) or any(re.fullmatch(NAME,member) is None for member in members):
            raise ValueError(f"unsupported native SCRT U5 group membership for {name}")
        result[name]=sorted(members)
    return result


def gaps(table, section, period, machine_tag, *, include_unmatched=False):
    if table is None:
        return dict(section_present=False, reported_total=None, gaps=[])
    rows=table.rows
    is_lpar=section=="H4"
    heading(rows,"MISSING LPAR DATA DETAILS" if is_lpar else "MISSING CPC DATA DETAILS",section)
    total=only(rows,lambda r:r[0]=="Total Missing Hours",section+" total",optional=True)
    if total is not None and (len(total.fields)!=4 or total.fields[1:3]!=["",""]):
        raise ValueError(f"malformed native SCRT {section} total")
    reported=integer(total.fields[3],section+" total",optional=True) if total else None
    category_names = {
        "Active LPARs with no SMF/SCRT89 records" if is_lpar else "CPC with no SMF/SCRT89 data from any LPAR":
        "no_lpar_input" if is_lpar else "no_cpc_input"}
    if include_unmatched and is_lpar:
        category_names["LPARs with unmatched SMF70 and SMF89 records"] = "unmatched_70_89"
    headers = {}
    for name, category in category_names.items():
        header = only(rows, lambda r:r[:4]==[name,"Detected","","Resolved (missing hours)"],
                      section+" "+category+" gap header",optional=True)
        if header is not None:
            headers[rows.index(header)] = category
    evidence=[]
    spans=defaultdict(list)
    for position, category in sorted(headers.items()):
        for row in rows[position+1:]:
            cells=row.fields
            if cells[0] in ("Total Missing Hours","OS Product Name",*category_names):
                break
            if len(cells)<4 or cells[2] or (re.fullmatch(NAME,cells[0]) is None if is_lpar else cells[0]!=machine_tag):
                raise ValueError(f"unsupported native SCRT {section} gap at record {row.number}")
            start=native_hour(cells[1],section+" gap start")
            resolved=re.fullmatch(r"(.+) \(([0-9]+) hours?\)",cells[3])
            if resolved is None:
                raise ValueError(f"unsupported native SCRT {section} resolved gap at record {row.number}")
            end=native_hour(resolved[1],section+" gap end")
            hours=integer(resolved[2],section+" gap hours")
            if not period[0] <= start < end <= period[1] or end-start!=hours*HOUR:
                raise ValueError(f"native SCRT {section} gap duration or reporting-period mismatch")
            spans[cells[0]].append((start,end))
            details = dict(member=cells[0],start_local=start.isoformat(),end_local_exclusive=end.isoformat(),
                           missing_hours=hours,record=row.number)
            if include_unmatched:
                details["category"] = category
            evidence.append(details)
    for history in spans.values():
        ordered=sorted(history)
        if any(left[1]>right[0] for left,right in zip(ordered,ordered[1:])):
            raise ValueError(f"duplicate or overlapping native SCRT {section} gap")
    if headers and reported is not None and sum(r["missing_hours"] for r in evidence)!=reported:
        raise ValueError(f"native SCRT {section} total disagrees with reported gap details")
    return dict(section_present=True,reported_total=reported,gaps=evidence)


def report_context(data, scope, required):
    report=sections(data)
    required={"B5","C5",*required}
    if not required <= report.keys():
        raise ValueError("unsupported native SCRT format: missing sections "+", ".join(sorted(required-report.keys())))
    if re.fullmatch(r"==B5=+ SCRT SUB-CAPACITY MVM REPORT - IBM Corp =+",report["B5"].marker.fields[0]) is None:
        raise ValueError("unsupported native SCRT report type: expected the native Sub-Capacity MVM layout")
    b5,c5=report["B5"].rows,report["C5"].rows
    headings=[("Machine Serial Number","machine_serial"),("Machine Type and Model","machine_type_model")]
    for heading_name,key in headings:
        if scalar(b5,heading_name,"B5 "+heading_name)!=scope[key]:
            raise ValueError(f"native SCRT B5 {heading_name} differs from the selected machine")
    run=scalar(b5,"Run Date/Time","B5 Run Date/Time")
    if re.fullmatch(r"[0-9]{2} [A-Z][a-z]{2} [0-9]{4} - [0-9]{2}:[0-9]{2}",run) is None:
        raise ValueError("unsupported native SCRT B5 run clock label")
    release=scalar(c5,"Tool Release","C5 Tool Release")
    if release!="28.2.3":
        raise ValueError("unsupported native SCRT Tool Release: this import supports 28.2.3")
    printed_period=scalar(c5,"Reporting Period","C5 Reporting Period")
    period=reporting_period(printed_period,scope["usage_month"])
    return report,run,release,printed_period,period


def read_reference(data, scope_bytes, model, *, unified=False):
    scope=selector(scope_bytes,model)
    report,run,release,printed_period,period=report_context(data,scope,{"E5","M5","P5"})
    number,name,value,stamp,lpars,groups=p5_fields(report["P5"].rows,scope["product_id"])
    hour=native_hour(stamp,"P5 Date/Time")
    if not period[0] <= hour < period[1]:
        raise ValueError("native SCRT P5 hour is outside the C5 reporting period")
    if set(model["cpcs"][scope["cpc"]])!=lpars.keys():
        raise ValueError("native SCRT P5 LPAR contributor columns must exactly match the selected CPC roster")
    check_e5(report["E5"].rows,scope["product_id"],name,value)
    covered,sids=input_coverage(report["M5"].rows,lpars,hour)
    u5=group_membership(report.get("U5"),groups)
    m5_start,m5_end=covered["CPC"]
    start,end=(site_hour(model[key]) for key in ("start","end"))
    if not max(period[0],m5_start) <= start <= hour < end <= min(period[1],m5_end):
        raise ValueError("modeled period must contain the P5 hour and stay inside both the C5 reporting period and M5 input span")
    _, serial=scope["machine_serial"].split("-")
    machine_type=scope["machine_type_model"].split("-")[0]
    missing={section:gaps(report.get(section),section,period,f"{machine_type}-{serial}") for section in ("H4","H6")}
    # The individual hardware comparisons only account for no-input gaps.
    # A second H4 category cannot be reconciled by comparing totals alone.
    if unified and "H4" in report and any(row.fields[0] == "LPARs with unmatched SMF70 and SMF89 records"
                                          for row in report["H4"].rows):
        missing["H4"]["unmatched_header"] = True
    for section, coverage in missing.items():
        for gap in coverage["gaps"]:
            if gap["start_local"] <= hour.isoformat() < gap["end_local_exclusive"] and (
                    section=="H6" or lpars.get(gap["member"])):
                raise ValueError(f"native SCRT P5 hour or positive LPAR contributor conflicts with printed {section} gaps")
    return dict(cpc=scope["cpc"],product=scope["product"],hour_local=hour.isoformat(),active_lpars=None,
                peak_msu=value,lpars_msu=lpars,groups_msu=groups,
                source=dict(kind="supplied_native",title="Operator-supplied native IBM SCRT P5",
                            format=FORMAT, locator=f"Native CSV P5 record {number}",
                            sha256=sha256(data).hexdigest(), scope_sha256=sha256(scope_bytes).hexdigest(),
                            run_date_time=run, release=release, product_id=scope["product_id"], product_name=name,
                            machine_serial=scope["machine_serial"], machine_type_model=scope["machine_type_model"],
                            report_period=printed_period, usage_month=scope["usage_month"],
                            usage_start_local=period[0].isoformat(),usage_end_local_exclusive=period[1].isoformat(),
                            m5_start_local=m5_start.isoformat(),m5_end_local_exclusive=m5_end.isoformat(),
                            model_start_local=start.isoformat(),model_end_local_exclusive=end.isoformat(),
                            alignment="Operator declares the reported site clock. Match local writer hours using RMF; "
                                      "the P5 label does not assert a UTC offset or provenance of the uploaded data.",
                            printed_hour=stamp, coverage=missing,
                            m5_lpars={lpar:dict(sysid=sid,
                                start_local=covered[lpar][0].isoformat() if covered[lpar] else None,
                                end_local_exclusive=covered[lpar][1].isoformat() if covered[lpar] else None)
                                for lpar,sid in sids.items()}, u5_groups=u5,
                            missing_lpar_hours=missing["H4"]["reported_total"],missing_cpc_hours=missing["H6"]["reported_total"]))


def verify_pair(reference, logical_sha256, model_sha256):
    """Check configured pairs without authenticating arbitrary new inputs."""
    cases = known_cases()
    observed_sha = reference["source"]["sha256"]
    reported = [case for case in cases if case["report_sha256"] == observed_sha]
    captured = [case for case in cases if case["logical_rdw_sha256"] == logical_sha256]
    if ((reported and not any(case["logical_rdw_sha256"] == logical_sha256 for case in reported)) or
            (captured and not any(case["report_sha256"] == observed_sha for case in captured))):
        raise ValueError("supplied native SCRT report and logical SMF do not match the configured pairing")
    reference["source"].update(logical_rdw_sha256=logical_sha256, model_sha256=model_sha256)


class WriterScope:
    """Corroborate selected site alias against physical type/plant/serial and native LPAR names."""
    def __init__(self, reference):
        self.reference=reference
        source=reference["source"]
        self.start=site_hour(source["model_start_local"])
        self.end=site_hour(source["model_end_local_exclusive"])
        self.hour=site_hour(reference["hour_local"])
        self.m5=source["m5_lpars"]
        self.seen=set()
        plant, serial=source["machine_serial"].split("-")
        self.expected=(source["machine_type_model"].split("-")[0],plant,serial.lstrip("0"))
        self.identities=set()
        self.unavailable=set()

    def add(self, record, sample):
        if sample.cpc!=self.reference["cpc"] or not self.start <= sample.start < self.end:
            return
        try:
            physical=smf70.parse_record(record)
        except smf70.RecordError:
            self.unavailable.add(sample.lpar)
            return
        parts=physical.cpc.split("-")
        identity=(*parts[:2],parts[2].lstrip("0"))
        self.identities.add(physical.cpc)
        if identity!=self.expected:
            raise ValueError("native SCRT B5 machine differs from the physical RMF writer machine")
        if physical.lpar!=sample.lpar:
            raise ValueError("native SCRT import does not permit remapping printed LPAR contributor identities")
        if self.hour <= sample.start < self.hour+HOUR:
            entry=self.m5.get(sample.lpar)
            self.seen.add(sample.lpar)
            if entry is None or entry["sysid"] is None:
                self.unavailable.add(sample.lpar)
            elif physical.sid != entry["sysid"]:
                raise ValueError("native SCRT M5 SYSID differs from the observed RMF writer at the reported hour")
            elif not site_hour(entry["start_local"]) <= self.hour < site_hour(entry["end_local_exclusive"]):
                self.unavailable.add(sample.lpar)

    def finish(self):
        source=self.reference["source"]
        source["rmf_writer_machines"]=sorted(self.identities)
        if not self.identities or self.unavailable or self.m5.keys()-self.seen:
            self.reference["scope_blockers"]=["Physical RMF machine, native LPAR or M5 writer identity could not be "
                "corroborated for every selected LPAR at the reported hour."]
