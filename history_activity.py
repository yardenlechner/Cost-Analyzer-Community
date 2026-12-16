"""Bounded hourly activity from one committed Studio History snapshot."""
from datetime import timedelta
from tempfile import TemporaryDirectory

import licensing
import site_store


MAX_GROUPS = 5000

# The archive preserves decoded counters as strings. Withhold incomplete sums
# so that a missing timer or unavailable period never looks like measured zero.
_SERVICE_UNITS = """
        CASE WHEN NOT bool_or(conflict) AND count(tcb_su) = count(*) THEN sum(tcb_su::DOUBLE) END AS tcb_su,
        CASE WHEN NOT bool_or(conflict) AND count(srb_su) = count(*) THEN sum(srb_su::DOUBLE) END AS srb_su,
        CASE WHEN NOT bool_or(conflict) AND count(gp_seconds) = count(*)
             THEN sum(gp_seconds::DOUBLE) END AS gp_seconds"""
_FIELDS = {
    "workloads": f"""
        sysplex, system, policy, workload, class_type, class_name,
        importance::INTEGER AS importance, {_SERVICE_UNITS}""",
    "jobs": """
        job, jes_id AS job_id,
        CASE WHEN NOT bool_or(conflict) AND count(step_cpu_seconds) = count(*) AND count(step_srb_seconds) = count(*)
             THEN sum(step_cpu_seconds::DECIMAL(18,2) + step_srb_seconds::DECIMAL(18,2))::DOUBLE
        END AS cpu_seconds""",
    "products": """
        system, owner, name, coalesce(product_id, name) AS product""",
}
_ORDER = {
    "workloads": "(class_type = 'service') DESC, tcb_su + srb_su DESC NULLS LAST, "
                 "hour, sid, sysplex, system, policy, "
                 "workload, class_type, class_name, importance",
    "jobs": "cpu_seconds DESC NULLS LAST, hour, sid, job, job_id",
    "products": '"rows" DESC, hour, sid, system, owner, name, product',
}


def _check_intervals(key, source):
    # Check both sides before grouping by hour. Running max catches nested
    # intervals, and lead marks the earlier row even across an hour boundary.
    if key == "jobs":
        identity = "sid, job, jes_id, reader_start_local, step, step_number"
        start, end = "interval_start_tod_hex", "interval_end_tod_hex"
    else:
        identity = "sid, sysplex, system, policy, workload, class_type, class_name, period"
        # RMF starts have whole-second precision. Ignore subsecond overhang
        # at different starts but always flag records sharing a start.
        start = "local_start"
        end = "local_start + greatest(1, duration_ms::BIGINT // 1000) * INTERVAL '1 second'"
    return f"""
        FROM (
            SELECT *,
                coalesce({start} < max({end}) OVER (
                    intervals ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), false)
                OR coalesce(lead({start}) OVER intervals < {end}, false) AS conflict
            {source}
            WINDOW intervals AS (PARTITION BY {identity} ORDER BY {start}, {end})
        ) AS checked WHERE true
    """


def _service_totals(engine, source, params):
    """Return complete service-class totals or withhold an oversized dimension."""
    totals = {}
    for key in ("workload", "class_name", "importance"):
        field = "importance::INTEGER AS importance" if key == "importance" else key
        cursor = engine.execute(f"""
            SELECT sysplex, policy, {field}, {_SERVICE_UNITS}, count(*) AS "rows"
            {source} AND class_type = 'service'
            GROUP BY ALL
            ORDER BY 1, 2, 3
            LIMIT {MAX_GROUPS + 1}
        """, params)
        columns = [col[0] for col in cursor.description]
        rows = cursor.fetchall()
        totals[key] = None if len(rows) > MAX_GROUPS else [dict(zip(columns, row)) for row in rows]
    return totals


def build(root, parts, start=None, end=None):
    """Group by local start hour in [start, end). Counts include empty SMF 89 observations."""
    root = site_store._root(root)
    lower = licensing.local_time(start) if start is not None else None
    upper = licensing.local_time(end) if end is not None else None
    if lower and upper and lower >= upper:
        raise ValueError("use increasing local boundaries")
    filters = " WHERE true"
    bounds = []
    if lower:
        filters += " AND local_start >= ?"
        bounds.append(lower)
    if upper:
        filters += " AND local_start < ?"
        bounds.append(upper)
    first = lower.isoformat()[:7] if lower else ""
    last = (upper - timedelta(microseconds=1)).isoformat()[:7] if upper else "9999-12"
    result = {"counts": dict.fromkeys(_FIELDS, 0), "groups": dict.fromkeys(_FIELDS, 0),
              "truncated": dict.fromkeys(_FIELDS, False), "overlaps": {"jobs": 0, "workloads": 0}}
    result["jobSelection"] = {"2": 0, "3": 0}
    result["jobDisplay"] = {"2": 0, "3": 0}
    # Keep spilled activity in the private store until DuckDB releases its handles.
    with TemporaryDirectory(dir=root, prefix=".activity-") as temp, site_store._engine() as engine:
        engine.execute("SET temp_directory = ?", [temp])
        for key, fields in _FIELDS.items():
            result[key] = []
            family = "registrations" if key == "products" else key
            paths = [str(root / path) for path, name, month in parts
                     if family == name and first <= month <= last]
            if not paths:
                continue
            params = [paths, *bounds]
            source = "FROM read_parquet(?, hive_partitioning=false)" + filters
            if key == "workloads":
                # Old parts lack GP seconds. The empty branch supplies the
                # nullable column even if every selected part predates it.
                source = """FROM (
                    SELECT * FROM read_parquet(?, hive_partitioning=false, union_by_name=true)
                    UNION ALL BY NAME SELECT NULL::DOUBLE AS gp_seconds WHERE false
                ) AS workloads""" + filters
            selected = source
            conflicts = "0"
            if key == "products":
                # No-registration observations count towards extract coverage,
                # but must never become a product in the activity table.
                result["counts"][key] = engine.execute("SELECT count(*) " + source, params).fetchone()[0]
                selected += " AND evidence = 'registered'"
            else:
                selected = _check_intervals(key, source)
                conflicts = "count(*) FILTER (WHERE conflict)"
            # One hourly job group can represent both interval subtypes.
            subtype_two = "count(*) FILTER (WHERE subtype = '2')" if key == "jobs" else "0"
            cursor = engine.execute(f"""
                WITH hourly AS (
                    SELECT sid, strftime(local_start, '%Y-%m-%dT%H:00:00') AS hour,
                           {fields}, count(*) AS "rows", {conflicts} AS affected, {subtype_two} AS twos
                    {selected}
                    GROUP BY ALL
                )
                SELECT * EXCLUDE (affected, twos), twos, sum(twos) OVER (), sum(affected) OVER (), count(*) OVER (), sum("rows") OVER ()
                FROM hourly
                ORDER BY {_ORDER[key]}
                LIMIT {MAX_GROUPS}
            """, params)
            columns = [col[0] for col in cursor.description[:-5]]
            rows = cursor.fetchall()
            if rows:
                affected, groups, count = rows[0][-3:]
                result["groups"][key] = groups
                result["truncated"][key] = groups > MAX_GROUPS
                if key != "products":
                    result["counts"][key] = count
                    result["overlaps"][key] = affected
                result[key] = [dict(zip(columns, row[:-5])) for row in rows]
                if key == "jobs":
                    selected_two = rows[0][-4]
                    shown_two = sum(row[-5] for row in rows)
                    shown = sum(row["rows"] for row in result[key])
                    result["jobSelection"] = {"2": selected_two, "3": count - selected_two}
                    result["jobDisplay"] = {"2": shown_two, "3": shown - shown_two}
                if key == "workloads" and groups > MAX_GROUPS:
                    result["serviceTotals"] = _service_totals(engine, selected, params)
    return result
