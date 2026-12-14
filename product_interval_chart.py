"""Offline hourly raw product LAC chart for the Job/STC interval chooser."""
from datetime import datetime, timedelta
from decimal import Decimal
from html import escape

from exclude89 import for_product


def render(hours, product, windows, selected_hour, peak_hour, *, modeled_exclusions=False):
    """Plot the validated capacity series, linking prepared reports for this product."""
    if not hours:
        return ""
    routes = {row["hour"]: row["html"] for row in windows}
    left, top, width, height = 58, 16, 760, 140
    baseline = top + height
    spacing = width / len(hours)
    values = [row["product_means"].get(product) for row in hours]
    maximum = max((Decimal(value) for value in values if value is not None), default=Decimal(0))
    scale = maximum or Decimal(1)
    selected = datetime.fromisoformat(selected_hour) if selected_hour else None
    selected_start = selected - timedelta(hours=3) if selected else None
    bands = []
    markers = []
    paths = []
    hits = []
    connected = False

    for index, (row, value) in enumerate(zip(hours, values)):
        hour = row["hour"]
        instant = datetime.fromisoformat(hour)
        x = left + (index + 0.5) * spacing
        edge = left + index * spacing
        if selected and selected_start <= instant <= selected:
            bands.append(f'<rect x="{edge:.3f}" y="{top}" width="{spacing:.3f}" height="{height}" fill="#ffe4d9"/>')
        if value is None:
            connected = False
            markers.append(f'<path d="M {x:.3f} {baseline + 4} v 5" stroke="#626971"/>')
            label = "excluded by modeled EXCLUDE89" if (for_product(row, product) or {}).get("status") == "excluded" else "unavailable"
        else:
            y = baseline - height * float(Decimal(value) / scale)
            paths.append(f'{"L" if connected else "M"} {x:.3f} {y:.3f}')
            connected = True
            markers.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="2.2" fill="#125b75"/>')
            if hour == peak_hour:
                markers.append(f'<path d="M {x-4:.3f} {y-4:.3f} l 8 8 m -8 0 l 8 -8" stroke="#702240" stroke-width="2.4"/>')
            label = f"{value} eligible MSU" if modeled_exclusions else f"{value} raw MSU"
        tooltip = escape(f"{hour} · {label}")
        target = (f'<rect x="{edge:.3f}" y="{top-5}" width="{spacing:.3f}" height="{height+15}" '
                  f'fill="transparent"><title>{tooltip}</title></rect>')
        href = routes.get(hour)
        if href:
            target = f'<a href="{escape(href, quote=True)}" aria-label="{tooltip}" tabindex="-1">{target}</a>'
        hits.append(target)

    axis = (f'<path d="M {left} {top} v {height} h {width}" fill="none" stroke="#747983"/>'
            f'<text x="{left-5}" y="{top+4}" text-anchor="end">{escape(str(scale))}</text>'
            f'<text x="{left-5}" y="{baseline+3}" text-anchor="end">0</text>')
    dates = []
    for index in sorted({0, len(hours) - 1}):
        date = datetime.fromisoformat(hours[index]["hour"]).isoformat(" ", timespec="minutes")
        end = index != 0
        dates.append(f'<text x="{left + (width if end else 0)}" y="{baseline+26}" '
                     f'text-anchor="{"end" if end else "start"}">{date}</text>')
    basis = "EXCLUDE89-scoped" if modeled_exclusions else "raw"
    tick_note = "an excluded or unavailable hour" if modeled_exclusions else "an unavailable hour"
    description = (f"The line follows hourly {basis} product MSU on the CPC. "
                   "A cross marks the first verified period maximum. Shading covers the displayed four-hour "
                   f"window within the reporting period. A tick below the axis marks {tick_note}.")
    return (f'<figure class="job-interval-chart"><figcaption><strong>Hourly {basis} product capacity (MSU)</strong></figcaption>'
            f'<svg viewBox="0 0 840 192" width="100%" style="max-width:920px" role="img" '
            f'aria-label="{description}" xmlns="http://www.w3.org/2000/svg"><g font-size="12" '
            f'font-family="system-ui, sans-serif">{"".join(bands)}{axis}<path d="{" ".join(paths)}" '
            f'fill="none" stroke="#125b75" stroke-width="1.6"/>{"".join(markers)}{"".join(dates)}{"".join(hits)}</g></svg>'
            f'<p>{description} Choose a prepared hour in the chart or the interval list.</p></figure>')
