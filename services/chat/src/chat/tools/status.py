"""T4 device_status, T5 state_periods (D3, L10).

T4 – stan „teraz” (chwila z kontekstu): liczniki z ostatniej policzonej minuty `energy_state_1m`, pompa z `pump_1m_calc`;
wiek ostatniego odczytu z `measurements` (jak panel „Wiek ostatniego odczytu” na pulpicie „Przegląd”); otwarte zdarzenia.
Minuta starsza niż STALE_AFTER = dane nieaktualne: stan „brak danych”, nigdy „postój” (brak danych ≠ postój).
T5 – przedziały stanów z `machine_states()` (liczniki) albo z `pump_1m_calc.running` (pompa, L10: praca / postój).
"""
from __future__ import annotations

from datetime import timedelta

from . import base
from .base import ToolContext, ToolResult

STALE_AFTER = timedelta(minutes=5)          # jak próg „od 5 min bez danych z PLC” w diagnostyce danych (D10 etapu 5)
LOOKBACK = timedelta(days=1)                # ile wstecz szukać ostatniego odczytu (ogranicza skan skompresowanych chunków)

METER_SQL = """
SELECT bucket, state, power_avg_w, coverage
FROM energy_state_1m
WHERE device_id = %(device)s AND bucket <= %(now)s - INTERVAL '1 minute' AND bucket > %(now)s - %(lookback)s
ORDER BY bucket DESC LIMIT 1
"""

PUMP_SQL = """
SELECT bucket, running, speed_n, vibration_avg, speed_avg, bearing_temperature_avg, flow_avg, motor_current_avg
FROM pump_1m_calc
WHERE device_id = %(device)s AND bucket <= %(now)s - INTERVAL '1 minute' AND bucket > %(now)s - %(lookback)s
ORDER BY bucket DESC LIMIT 1
"""

LAST_READING_SQL = """
SELECT max(time) AS time FROM measurements
WHERE device_id = %(device)s AND metric = %(metric)s AND time <= %(now)s AND time > %(now)s - %(lookback)s
"""

LAST_VALUE_SQL = """
SELECT time, value FROM measurements
WHERE device_id = %(device)s AND metric = %(metric)s AND time <= %(now)s AND time > %(now)s - %(lookback)s
ORDER BY time DESC LIMIT 1
"""

OPEN_EVENTS_SQL = """
SELECT device_id, count(*) AS n, max(CASE severity WHEN 'critical' THEN 4 WHEN 'alarm' THEN 3 WHEN 'warning' THEN 2 ELSE 1 END) AS worst
FROM events
WHERE device_id = ANY(%(devices)s) AND opened_at <= %(now)s AND (closed_at IS NULL OR closed_at > %(now)s)
GROUP BY device_id
"""

SEVERITY_NAMES = {1: "info", 2: "warning", 3: "alarm", 4: "critical"}


def _device_status(ctx: ToolContext, device: str, open_events: dict) -> dict:
    dev = ctx.device(device)
    p = {"device": device, "now": ctx.now, "lookback": LOOKBACK}
    out: dict = {"device": device, "name": dev.name, "kind": dev.kind, "source": dev.source}
    if dev.kind == "pump":
        row = ctx.one(PUMP_SQL, p)
        reading = ctx.one(LAST_READING_SQL, {**p, "metric": "vibration_rms"})
        if row is not None:
            out.update({"minute": row["bucket"], "state": "run" if row["running"] else "off",
                        "vibration_mm_s": row["vibration_avg"], "speed_rpm": row["speed_avg"],
                        "bearing_temperature_c": row["bearing_temperature_avg"], "flow_m3_h": row["flow_avg"],
                        "motor_current_a": row["motor_current_avg"]})
    else:
        row = ctx.one(METER_SQL, p)
        reading = ctx.one(LAST_READING_SQL, {**p, "metric": "active_power"})
        if row is not None:
            out.update({"minute": row["bucket"], "state": row["state"], "power_w": row["power_avg_w"],
                        "coverage": row["coverage"]})
        if dev.source == "real":
            status = ctx.one(LAST_VALUE_SQL, {**p, "metric": "meter_status"})
            out["meter_status"] = None if status is None else status["value"]
    last = reading["time"] if reading else None
    out["last_reading"] = last.astimezone(ctx.tz).isoformat() if last else None
    out["reading_age_s"] = (ctx.now - last).total_seconds() if last else None
    minute = out.get("minute")
    if minute is None or ctx.now - (minute + base.MINUTE) > STALE_AFTER:
        out["stale"] = True
        out["state"] = "no_data"
    else:
        out["stale"] = False
    if minute is not None:
        out["minute"] = minute.astimezone(ctx.tz).isoformat()
    ev = open_events.get(device)
    out["open_events"] = ev["n"] if ev else 0
    out["worst_open_severity"] = SEVERITY_NAMES[ev["worst"]] if ev else None
    return out


def device_status(ctx: ToolContext, args: dict) -> ToolResult:
    device = args["device"]
    ids = sorted(ctx.cfg.devices) if device == "all" else [device]
    open_events = {r["device_id"]: r for r in ctx.query(OPEN_EVENTS_SQL, {"devices": ids, "now": ctx.now})}
    rows = [_device_status(ctx, d, open_events) for d in ids]
    result = ToolResult("device_status", args, period={"kind": "now", "from": ctx.now.astimezone(ctx.tz).isoformat(),
                                                       "to": ctx.now.astimezone(ctx.tz).isoformat()})
    result.rows = rows
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    result.summary = {"states": counts, "open_events": sum(r["open_events"] for r in rows)}
    result.meta = {"sources": base.sources(ctx, ids), "source_table": "energy_state_1m, pump_1m_calc, measurements, events",
                   "stale_after_s": STALE_AFTER.total_seconds()}
    return result


# --- T5 ------------------------------------------------------------------------------------------------------------------------

METER_STATES_SQL = """
SELECT device_id, state, start_time, end_time, minutes FROM machine_states(%(start)s, %(end)s, %(device)s)
ORDER BY start_time
"""

PUMP_STATES_SQL = """
WITH m AS (
    SELECT bucket, CASE WHEN running THEN 'run' ELSE 'off' END AS state
    FROM pump_1m_calc
    WHERE device_id = %(device)s AND bucket >= %(start)s AND bucket < %(end)s
), g AS (
    SELECT state, bucket,
           bucket - (row_number() OVER (PARTITION BY state ORDER BY bucket)) * INTERVAL '1 minute' AS grp
    FROM m
)
SELECT %(device)s AS device_id, state, min(bucket) AS start_time, max(bucket) + INTERVAL '1 minute' AS end_time,
       count(*)::int AS minutes
FROM g GROUP BY state, grp ORDER BY start_time
"""


def _intervals(ctx: ToolContext, device: str, first, last) -> list[dict]:
    sql = PUMP_STATES_SQL if ctx.device(device).kind == "pump" else METER_STATES_SQL
    return ctx.query(sql, {"device": device, "start": first, "end": last})


def _summary(intervals: list[dict], n: int) -> dict:
    minutes: dict[str, int] = {}
    for i in intervals:
        minutes[i["state"]] = minutes.get(i["state"], 0) + i["minutes"]
    runs = [i for i in intervals if i["state"] == "run"]
    stops = [i for i in intervals if i["state"] == "off"]
    longest_stop = max(stops, key=lambda i: (i["minutes"], -i["start_time"].timestamp()), default=None)
    covered = sum(minutes.values())
    return {"minutes": minutes, "missing_minutes": max(0, n - covered),
            "first_run_start": runs[0]["start_time"] if runs else None,
            "last_run_end": runs[-1]["end_time"] if runs else None,
            "run_intervals": len(runs),
            "longest_stop": None if longest_stop is None else
            {"start": longest_stop["start_time"], "end": longest_stop["end_time"], "minutes": longest_stop["minutes"]}}


def _local(ctx: ToolContext, value):
    if isinstance(value, dict):
        return {k: _local(ctx, v) for k, v in value.items()}
    if hasattr(value, "astimezone"):
        return value.astimezone(ctx.tz).isoformat()
    return value


def state_periods(ctx: ToolContext, args: dict) -> ToolResult:
    device, state = args["device"], args["state"]
    rng = base.resolve(ctx, args["period"], ctx.limit("minute_data_days"), "danych minutowych")
    result = ToolResult("state_periods", args, period=base.period_info(rng, ctx.tz))
    first, last, n = base.full_minutes(rng)
    if n == 0:
        result.status = "empty_range"
        return result
    ids = sorted(ctx.cfg.devices) if device == "all" else [device]
    per_dev = []
    for d in ids:
        intervals = _intervals(ctx, d, first, last)
        per_dev.append({"device": d, "name": ctx.device(d).name, "kind": ctx.device(d).kind, "source": ctx.device(d).source,
                        "intervals": intervals, **_summary(intervals, n)})
    if len(ids) == 1:
        one = per_dev[0]
        shown = [i for i in one["intervals"] if state is None or i["state"] == state]
        result.rows = [{"state": i["state"], "start": _local(ctx, i["start_time"]), "end": _local(ctx, i["end_time"]),
                        "minutes": i["minutes"]} for i in shown]
        result.summary = _local(ctx, {k: v for k, v in one.items() if k not in ("intervals",)})
        if state is not None:
            result.summary["state_minutes"] = one["minutes"].get(state, 0)
            result.summary["state_intervals"] = len(shown)
    else:
        result.rows = [_local(ctx, {k: v for k, v in d.items() if k != "intervals"}) for d in per_dev]
        result.summary = {"devices": len(per_dev)}
    result.meta = {"sources": base.sources(ctx, ids), "minutes_in_range": n,
                   "source_table": "pump_1m_calc" if all(ctx.device(d).kind == "pump" for d in ids) else "machine_states()",
                   **base.day_types(ctx, rng)}
    if all(not d["intervals"] for d in per_dev):
        result.status = "no_data"
    return result
