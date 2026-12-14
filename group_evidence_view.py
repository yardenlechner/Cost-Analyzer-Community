"""Offline drill-down from a group observation to the writer intervals behind it."""
from collections import defaultdict
from html import escape


def table(headers, rows):
    def cells(values, tag):
        return "<tr>" + "".join(
            f"<{tag}>{escape(str(value)) if value is not None else '—'}</{tag}>"
            for value in values) + "</tr>"
    return ('<div class="scroll"><table><thead>' + cells(headers, "th") + '</thead><tbody>' +
            "".join(cells(row, "td") for row in rows) + '</tbody></table></div>')


def render(report, historical):
    writers = defaultdict(list)
    for writer in historical["rows"]:
        writers[writer["cpc"], writer["hour_utc"]].append(writer)
    sections = []
    for group in report["groups"]:
        contributors = ", ".join(group["members"])
        title = f'{group["hour_utc"]} · {group["cpc"]} · {group["group"]}'
        rows = []
        for writer in writers[group["cpc"], group["hour_utc"]]:
            if not writer["intervals"]:
                rows.append((writer["lpar"], None, None, "Missing writer", None, None, None))
            for sample in writer["intervals"]:
                rows.append((writer["lpar"], sample["start_utc"], sample["end_utc"],
                             sample["capacity_group_state"], sample["capacity_group_name"], sample["capacity_group_limit"],
                             sample.get("group_join_leave_stck")))
        reasons = ", ".join(group["issues"])
        sections.append('<details><summary>'+escape(title)+" · "+escape(group["status"].replace("_"," "))+"</summary>"+
                        table(["Observed members","Reported limits (MSU)","Agreed limit (MSU)","Issues"],
                              [(contributors,", ".join(map(str,group["observed_limits"])),group["limit_msu"],reasons)])+
                        '<h3>Writer observations on this CPC</h3>'+
                        table(["LPAR","Interval start (UTC)","Interval end (UTC)","Membership","Group","Observed limit (MSU)","Last join/leave or IPL (raw STCK)"],rows)+
                        '</details>')
    writer_rows = [(r["hour_utc"], r["cpc"], r["lpar"], r["status"], r["group"], r["limit_msu"], ", ".join(r["issues"]))
                   for r in report["rows"]]
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Capacity group history</title><style>body{font:16px system-ui;color:#18323c;max-width:1160px;margin:2rem auto;padding:0 1rem}'
            'summary{cursor:pointer;padding:1rem 0;font-weight:650}details{border-bottom:1px solid #bbb}.scroll{overflow:auto}'
            'table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.55rem;border-bottom:1px solid #ddd}th{background:#eef4f4}</style>'
            '<a href="summary.html">Capacity overview</a><h1>Capacity group history</h1><p>'+escape(report["scope"])+
            '</p><h2>Groups by hour</h2>'+(''.join(sections) or '<p>No named group observed.</p>')+
            '<h2>Writer coverage</h2>'+table(["UTC hour","CPC","LPAR","Evidence status","Group","Limit (MSU)","Issues"],writer_rows)+'</html>')
