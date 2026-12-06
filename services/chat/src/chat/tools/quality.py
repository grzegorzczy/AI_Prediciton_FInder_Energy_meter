"""T9 data_quality – przerwy w danych, błędy licznika, PLC offline, okna danych (D3, L8, U2).

Do 31 dni (limits.raw_measurements_days): minuty `energy_state_1m` (sekundy błędu licznika `meter_error_s`, sekundy bez próbki
`gap_s`, pokrycie) i – dla licznika prawdziwego – rozbicie z surowych `measurements`: sekundy wg kodu `meter_error_code`,
przyrost licznika błędów `meter_error_count`, największy wiek danych licznika `meter_data_age_ms`, sekundy `link_status` ≠ 0
(PLC), dobowa odchyłka całki mocy od licznika wzorcowego (`energy_daily_check`).
Dłużej (do 366 dni): dobowe sumy z `energy_daily` całych dób przecinających zakres, bez rozbicia na kody (U2 – surowe dane co 1 s
w skompresowanych chunkach nie zmieszczą się w 5 s). Pompa (bez energii): minuty z danymi w `pump_1m` / minuty zakresu.
Zawsze: zdarzenia diagnostyki danych (`events`, category data) i okna `data_windows` przecinające zakres.
Brak próbki ≠ błąd licznika: przy PLC offline licznik nie publikuje statusu – to `gap_s`, nie `meter_error_s` (data-model.md).
"""
from __future__ import annotations

from . import base
from .base import ToolContext, ToolResult

PLC_DEVICE = "plc-01"           # urządzenie z metryką link_status (devices.yaml: link_metric); czat go nie wymienia jako maszyny

MINUTES_SQL = """
SELECT device_id, count(*) AS minutes, sum(coverage) AS cov_minutes, sum(meter_error_s) AS meter_error_s, sum(gap_s) AS gap_s,
       count(*) FILTER (WHERE state = 'no_data') AS no_data_minutes
FROM energy_state_1m
WHERE device_id = ANY(%(devices)s) AND bucket >= %(start)s AND bucket < %(end)s
GROUP BY device_id
"""

DAILY_SQL = """
SELECT device_id, count(*) AS days, sum(day_seconds) AS day_seconds, sum(coverage * day_seconds) AS cov_seconds,
       sum(meter_error_s) AS meter_error_s, sum(gap_s) AS gap_s
FROM energy_daily
WHERE device_id = ANY(%(devices)s) AND local_day >= %(d0)s AND local_day <= %(d1)s
GROUP BY device_id
"""

PUMP_SQL = """
SELECT count(*) AS minutes FROM pump_1m WHERE device_id = %(device)s AND bucket >= %(start)s AND bucket < %(end)s
"""

CODES_SQL = """
SELECT value::int AS code, count(*) AS samples FROM measurements
WHERE device_id = %(device)s AND metric = 'meter_error_code' AND value <> 0 AND time >= %(start)s AND time < %(end)s
GROUP BY 1 ORDER BY 2 DESC
"""

RAW_SQL = """
SELECT max(value) FILTER (WHERE metric = 'meter_error_count') - min(value) FILTER (WHERE metric = 'meter_error_count')
           AS error_count_increase,
       max(value) FILTER (WHERE metric = 'meter_data_age_ms') AS max_data_age_ms
FROM measurements
WHERE device_id = %(device)s AND metric IN ('meter_error_count', 'meter_data_age_ms') AND time >= %(start)s AND time < %(end)s
"""

LINK_SQL = """
SELECT count(*) FILTER (WHERE value <> 0) AS bad_samples, count(*) AS samples FROM measurements
WHERE device_id = %(plc)s AND metric = 'link_status' AND time >= %(start)s AND time < %(end)s
"""

CHECK_SQL = """
SELECT day AS local_day, integral_wh, counter_delta_wh, diff_wh, within_resolution, deviation_pct, day_complete
FROM energy_daily_check
WHERE device_id = %(device)s AND day >= %(d0)s AND day <= %(d1)s
ORDER BY day
"""

EVENTS_SQL = """
SELECT id, device_id, kind, severity, opened_at, closed_at, message FROM events
WHERE category = 'data' AND (%(devices)s::text[] IS NULL OR device_id = ANY(%(devices)s))
  AND opened_at < %(end)s AND opened_at <= %(now)s AND (closed_at IS NULL OR closed_at > %(start)s)
ORDER BY opened_at
"""

WINDOWS_SQL = """
SELECT id, kind, description, start_time, end_time, exclude_from_analytics FROM data_windows
WHERE start_time < %(end)s AND end_time > %(start)s ORDER BY start_time
"""


def _iso(ctx: ToolContext, value):
    return value.astimezone(ctx.tz).isoformat() if value is not None else None


def data_quality(ctx: ToolContext, args: dict) -> ToolResult:
    device = args["device"]
    rng = base.resolve(ctx, args["period"], ctx.limit("daily_data_days"), "danych dobowych")
    result = ToolResult("data_quality", args, period=base.period_info(rng, ctx.tz))
    first, last, n = base.full_minutes(rng)
    if n == 0:
        result.status = "empty_range"
        return result
    ids = sorted(ctx.cfg.devices) if device in (None, "all") else [device]
    meters = [d for d in ids if ctx.device(d).has_energy]
    raw = rng.duration.total_seconds() <= ctx.limit("raw_measurements_days") * 86400 + 3600
    seconds = rng.duration.total_seconds()
    rows: list[dict] = []
    if raw:
        per = {r["device_id"]: r for r in ctx.query(MINUTES_SQL, {"devices": meters, "start": first, "end": last})}
        for d in meters:
            r = per.get(d)
            rows.append({"device": d, "name": ctx.device(d).name, "source": ctx.device(d).source,
                         "coverage": (r["cov_minutes"] / n) if r else 0.0,
                         "meter_error_s": r["meter_error_s"] if r else 0.0, "gap_s": r["gap_s"] if r else 0.0,
                         "no_data_minutes": r["no_data_minutes"] if r else 0,
                         "missing_minutes": n - (r["minutes"] if r else 0)})
    else:
        days = base.local_days(rng, ctx.tz)
        per = {r["device_id"]: r for r in ctx.query(DAILY_SQL, {"devices": meters, "d0": days[0], "d1": days[-1]})}
        for d in meters:
            r = per.get(d)
            rows.append({"device": d, "name": ctx.device(d).name, "source": ctx.device(d).source,
                         "coverage": (r["cov_seconds"] / r["day_seconds"]) if r else 0.0,
                         "meter_error_s": r["meter_error_s"] if r else 0.0, "gap_s": r["gap_s"] if r else 0.0,
                         "days": r["days"] if r else 0, "whole_days": True})
    for d in ids:
        if not ctx.device(d).has_energy:
            m = ctx.one(PUMP_SQL, {"device": d, "start": first, "end": last})["minutes"]
            rows.append({"device": d, "name": ctx.device(d).name, "source": ctx.device(d).source,
                         "coverage": m / n, "missing_minutes": n - m, "meter_error_s": None, "gap_s": None})
    details: dict = {}
    if raw:
        for d in meters:
            if ctx.device(d).source != "real":
                continue
            p = {"device": d, "start": first, "end": last}
            extra = ctx.one(RAW_SQL, p) or {}
            details[d] = {"error_codes": [{"code": c["code"], "samples": c["samples"]} for c in ctx.query(CODES_SQL, p)],
                          "error_count_increase": extra.get("error_count_increase"),
                          "max_data_age_ms": extra.get("max_data_age_ms")}
            days = base.local_days(rng, ctx.tz)
            details[d]["integral_check"] = [
                {**c, "local_day": c["local_day"].isoformat()}
                for c in ctx.query(CHECK_SQL, {"device": d, "d0": days[0], "d1": days[-1]})]
        link = ctx.one(LINK_SQL, {"plc": PLC_DEVICE, "start": first, "end": last}) or {}
        details["plc_link"] = {"bad_samples": link.get("bad_samples", 0), "samples": link.get("samples", 0)}
    ev = ctx.query(EVENTS_SQL, {"devices": None if device in (None, "all") else [device], "start": first, "end": last,
                                "now": ctx.now})
    win = ctx.query(WINDOWS_SQL, {"start": first, "end": last})
    result.rows = rows
    result.summary = {
        "meter_error_s": sum(r["meter_error_s"] or 0 for r in rows), "gap_s": sum(r["gap_s"] or 0 for r in rows),
        "min_coverage": min((r["coverage"] for r in rows), default=None),
        "data_events": [{"id": e["id"], "device": e["device_id"], "kind": e["kind"], "severity": e["severity"],
                         "opened_at": _iso(ctx, e["opened_at"]), "closed_at": _iso(ctx, e["closed_at"]),
                         "message": e["message"]} for e in ev],
        "data_windows": [{"id": w["id"], "kind": w["kind"], "description": w["description"],
                          "start": _iso(ctx, w["start_time"]), "end": _iso(ctx, w["end_time"]),
                          "exclude_from_analytics": w["exclude_from_analytics"]} for w in win],
        "breakdown": details if raw else None,
    }
    result.meta = {"sources": base.sources(ctx, ids), "range_seconds": seconds, "minutes_in_range": n,
                   "source_table": "energy_state_1m, measurements" if raw else "energy_daily",
                   "codes_limit_days": ctx.limit("raw_measurements_days")}
    return result
