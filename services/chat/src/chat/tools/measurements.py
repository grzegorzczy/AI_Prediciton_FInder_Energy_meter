"""T8 measurement_stats – min / średnia / maks. wielkości mierzonej, wartość teraz, tabela godzinowa / dobowa (D3, L1, L2, L5–L7).

Źródła jak na pulpitach: liczniki – `energy_1m` / `energy_1h` (moc czynna, bierna, pozorna, napięcie, prąd, cos φ, f),
`energy_ext_1m` / `energy_ext_1h` (THD, kąt, temperatura i czas pracy licznika, całka Q); pompa – `pump_1m`.
Zasada pulpitów: zakres > 6 h z agregatów godzinnych (pompa ma tylko minutowy – do 92 dni). Średnia = Σ wartości / Σ próbek
(ważona liczbą próbek, nie średnia średnich). Min / maks. tam, gdzie agregat je trzyma; dla wielkości bez min / maks. w agregacie
(moc bierna i pozorna, cos φ, f) – min / maks. ze średnich minutowych (godzinowych), oznaczone `extremes_from: "bucket_avg"`.
L1: czas wystąpienia min / maks. – minuta (przy agregacie godzinnym dociągana z minutowego w tej godzinie).
L6: energia bierna = całka mocy biernej (varh), osobno Q > 0 i Q < 0. L7: `outside_band` – minuty poza pasmem z config/chat.yaml
(napięcie: min albo maks. minuty poza pasmem – jak panel „Poza pasmem U [min]”; częstotliwość: średnia minuty) i minuty z danymi;
`reactive_ratio` = Σ Q / Σ P.
„Teraz” = ostatni odczyt z `measurements` (do 10 min wstecz).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from .. import catalog
from . import base
from .base import ToolContext, ToolError, ToolResult

HOURLY_AFTER = timedelta(hours=6)
NOW_LOOKBACK = timedelta(minutes=10)


@dataclass(frozen=True)
class Src:
    t1m: str
    t1h: str | None
    n: str | None
    sum: str | None
    min: str | None
    max: str | None


def _e(prefix, minmax=True):
    return Src("energy_1m", "energy_1h", f"{prefix}_n", f"{prefix}_sum", f"{prefix}_min" if minmax else None,
               f"{prefix}_max" if minmax else None)


def _x(prefix):
    return Src("energy_ext_1m", "energy_ext_1h", f"{prefix}_n", f"{prefix}_sum", f"{prefix}_min", f"{prefix}_max")


def _p(prefix):
    return Src("pump_1m", None, f"{prefix}_n", f"{prefix}_sum", f"{prefix}_min", f"{prefix}_max")


SOURCES = {
    "active_power": _e("active_power"), "voltage": _e("voltage"), "current": _e("current"),
    "reactive_power": _e("reactive_power", False), "apparent_power": _e("apparent_power", False),
    "power_factor": _e("power_factor", False), "frequency": _e("frequency", False),
    "thd_voltage": _x("thd_voltage"), "thd_current": _x("thd_current"), "phase_angle": _x("phase_angle"),
    "meter_temperature": _x("temperature"),
    "run_time": Src("energy_ext_1m", "energy_ext_1h", None, None, "run_time_min", "run_time_max"),
    "vibration": _p("vibration"), "bearing_temperature": _p("bearing_temperature"), "motor_current": _p("motor_current"),
    "flow": _p("flow"), "speed": _p("speed"),
}


def _from(cols: list[str], t1m: str, t1h: str | None, rng, device: str, force_hourly: bool = False) -> tuple[str, dict, str]:
    """Źródło wierszy dla zakresu: do 6 h – agregat minutowy; dłużej – pełne godziny z godzinowego i niepełne godziny na brzegach
    z minutowego (zasada pulpitów bez gubienia brzegów zakresu „ostatnie N godzin”)."""
    first, last, _ = base.full_minutes(rng)
    params = {"device": device, "start": first, "end": last}
    select = ", ".join(["bucket", *cols])
    minute_only = (f"SELECT {select} FROM {t1m} WHERE device_id = %(device)s AND bucket >= %(start)s AND bucket < %(end)s")
    if t1h is None or (rng.duration <= HOURLY_AFTER and not force_hourly):
        return f"({minute_only}) x", params, "minute"
    hs = first.replace(minute=0)
    hs = hs if hs == first else hs + timedelta(hours=1)
    he = last.replace(minute=0)
    if he <= hs:
        return f"({minute_only}) x", params, "minute"
    params.update({"hs": hs, "he": he})
    sql = (f"(SELECT {select} FROM {t1h} WHERE device_id = %(device)s AND bucket >= %(hs)s AND bucket < %(he)s "
           f"UNION ALL SELECT {select} FROM {t1m} WHERE device_id = %(device)s AND ((bucket >= %(start)s AND bucket < %(hs)s) "
           f"OR (bucket >= %(he)s AND bucket < %(end)s))) x")
    return sql, params, "hour"


def _cols(src: Src) -> list[str]:
    return [c for c in (src.n, src.sum, src.min, src.max) if c]


def _stats_sql(src: Src, from_sql: str, key: str) -> str:
    n = f"sum({src.n})" if src.n else "NULL::numeric"
    s = f"sum({src.sum})" if src.sum else "NULL::float8"
    if src.min:
        mn, mx = f"min({src.min})", f"max({src.max})"
        at_min = f"(array_agg(bucket ORDER BY {src.min} ASC, bucket) FILTER (WHERE {src.min} IS NOT NULL))[1]"
        at_max = f"(array_agg(bucket ORDER BY {src.max} DESC, bucket) FILTER (WHERE {src.max} IS NOT NULL))[1]"
    else:                                   # min / maks. ze średnich wiaderek
        avg = f"({src.sum} / nullif({src.n}, 0))"
        mn, mx = f"min({avg})", f"max({avg})"
        at_min = f"(array_agg(bucket ORDER BY {avg} ASC, bucket) FILTER (WHERE {avg} IS NOT NULL))[1]"
        at_max = f"(array_agg(bucket ORDER BY {avg} DESC, bucket) FILTER (WHERE {avg} IS NOT NULL))[1]"
    return (f"SELECT {key} AS key, {n} AS samples, {s} AS total, {mn} AS min, {mx} AS max, {at_min} AS at_min, "
            f"{at_max} AS at_max FROM {from_sql} GROUP BY 1 ORDER BY 1")


def _minute_at(ctx: ToolContext, src: Src, params: dict, hour, column: str, best: str):
    """L1 przy agregacie godzinnym: minuta wystąpienia ekstremum w tej godzinie (w granicach zakresu)."""
    expr = column if column in (src.min, src.max) else f"{src.sum} / nullif({src.n}, 0)"
    row = ctx.one(f"SELECT bucket FROM {src.t1m} WHERE device_id = %(device)s AND bucket >= greatest(%(h)s, %(start)s) "
                  f"AND bucket < least(%(h)s + INTERVAL '1 hour', %(end)s) AND {expr} IS NOT NULL "
                  f"ORDER BY {expr} {best}, bucket LIMIT 1", {**params, "h": hour})
    return row["bucket"] if row else hour


def _stats(ctx: ToolContext, metric: str, device: str, rng, group_by: str) -> dict:
    src = SOURCES[metric]
    from_sql, params, res = _from(_cols(src), src.t1m, src.t1h, rng, device, force_hourly=group_by in ("hour", "day"))
    total = ctx.one(_stats_sql(src, from_sql, "NULL::text"), params) or {}
    out = {"samples": int(total["samples"]) if total.get("samples") is not None else None,
           "avg": (total["total"] / float(total["samples"])) if total.get("samples") else None,
           "min": total.get("min"), "max": total.get("max"), "resolution": res,
           "extremes_from": "samples" if src.min else "bucket_avg"}
    for key, column, best in (("at_min", src.min or "avg", "ASC"), ("at_max", src.max or "avg", "DESC")):
        at = total.get(key)
        if at is not None and res == "hour" and at.minute == 0:
            at = _minute_at(ctx, src, params, at, column, best)
        out[key] = at.astimezone(ctx.tz).isoformat() if at is not None else None
    if metric == "run_time":                 # licznik czasu pracy: ostatni stan, średnia bez sensu
        out["avg"] = None
    rows = []
    if group_by in ("hour", "day"):
        key = "date_trunc('hour', bucket)" if group_by == "hour" else f"(bucket AT TIME ZONE '{ctx.tz_name}')::date::text"
        for r in ctx.query(_stats_sql(src, from_sql, key), params):
            k = r["key"].astimezone(ctx.tz).isoformat() if group_by == "hour" else r["key"]
            rows.append({"key": k, "min": r["min"], "max": r["max"], "samples": int(r["samples"] or 0) if src.n else None,
                         "avg": (r["total"] / float(r["samples"])) if r["samples"] else None})
    out["rows"] = rows
    out["source_table"] = src.t1m if res == "minute" else f"{src.t1h} + {src.t1m}"
    return out


def _now_value(ctx: ToolContext, metric: str, device: str) -> dict:
    db_metric = catalog.METRICS[metric].db_metric
    row = ctx.one("SELECT time, value FROM measurements WHERE device_id = %(device)s AND metric = %(metric)s "
                  "AND time <= %(now)s AND time > %(now)s - %(lookback)s ORDER BY time DESC LIMIT 1",
                  {"device": device, "metric": db_metric, "now": ctx.now, "lookback": NOW_LOOKBACK})
    if row is None:
        return {"value": None, "at": None, "age_s": None}
    return {"value": row["value"], "at": row["time"].astimezone(ctx.tz).isoformat(),
            "age_s": (ctx.now - row["time"]).total_seconds()}


def _outside_band(ctx: ToolContext, metric: str, device: str, rng) -> dict:
    base.periods.check_length(rng, ctx.limit("minute_data_days"), "danych minutowych")
    first, last, n = base.full_minutes(rng)
    q = ctx.cfg.quality[metric]
    if metric == "voltage":
        lo, hi = q["nominal"] * (1 - q["band_pct"] / 100.0), q["nominal"] * (1 + q["band_pct"] / 100.0)
        cond = "voltage_min < %(lo)s OR voltage_max > %(hi)s"
    else:
        lo, hi = q["nominal"] - q["band_abs"], q["nominal"] + q["band_abs"]
        cond = "frequency_sum / nullif(frequency_n, 0) NOT BETWEEN %(lo)s AND %(hi)s"
    row = ctx.one(f"SELECT count(*) FILTER (WHERE {metric}_n > 0 AND ({cond})) AS outside, "
                  f"count(*) FILTER (WHERE {metric}_n > 0) AS with_data FROM energy_1m "
                  "WHERE device_id = %(device)s AND bucket >= %(start)s AND bucket < %(end)s",
                  {"device": device, "start": first, "end": last, "lo": lo, "hi": hi})
    return {"outside_minutes": row["outside"], "data_minutes": row["with_data"], "minutes_in_range": n,
            "band": {"low": lo, "high": hi, "nominal": q["nominal"]}, "source_table": "energy_1m"}


def _reactive_energy(ctx: ToolContext, device: str, rng) -> dict:
    from_sql, params, res = _from(["reactive_pos_sum", "reactive_neg_sum", "reactive_power_n"], "energy_ext_1m",
                                  "energy_ext_1h", rng, device)
    row = ctx.one(f"SELECT sum(reactive_pos_sum) AS pos, sum(reactive_neg_sum) AS neg, sum(reactive_power_n) AS n "
                  f"FROM {from_sql}", params)
    poll = ctx.one("SELECT (meta ->> 'poll_interval_s')::float8 AS p FROM devices WHERE device_id = %(d)s", {"d": device})
    p = poll["p"] if poll else None
    if p is None:
        raise ToolError("brak okresu próbkowania urządzenia – nie da się policzyć energii biernej")
    return {"sum_pos_varh": None if row["pos"] is None else row["pos"] * p / 3600.0,
            "sum_neg_varh": None if row["neg"] is None else abs(row["neg"]) * p / 3600.0,
            "samples": int(row["n"] or 0), "resolution": res,
            "source_table": "energy_ext_1m" if res == "minute" else "energy_ext_1h + energy_ext_1m"}


def _reactive_ratio(ctx: ToolContext, device: str, rng) -> dict:
    from_sql, params, res = _from(["reactive_power_sum", "active_power_sum", "active_power_n"], "energy_1m", "energy_1h",
                                  rng, device)
    row = ctx.one(f"SELECT sum(reactive_power_sum) AS q, sum(active_power_sum) AS p, sum(active_power_n) AS n "
                  f"FROM {from_sql}", params)
    return {"avg": (row["q"] / row["p"]) if row["p"] else None, "samples": int(row["n"] or 0), "resolution": res,
            "source_table": "energy_1m" if res == "minute" else "energy_1h + energy_1m"}


def _one_device(ctx: ToolContext, args: dict, device: str, rng) -> dict:
    metric, agg = args["metric"], args["agg"]
    if metric == "reactive_energy":
        return _reactive_energy(ctx, device, rng)
    if metric == "reactive_ratio":
        return _reactive_ratio(ctx, device, rng)
    if agg == "outside_band":
        return _outside_band(ctx, metric, device, rng)
    return _stats(ctx, metric, device, rng, args["group_by"])


def _empty(s: dict) -> bool:
    if "data_minutes" in s:
        return s["data_minutes"] == 0
    if s.get("samples") is not None:
        return s["samples"] == 0
    return s.get("min") is None and s.get("max") is None


def measurement_stats(ctx: ToolContext, args: dict) -> ToolResult:
    device, metric, group_by = args["device"], args["metric"], args["group_by"]
    ids = sorted(d for d, dev in ctx.cfg.devices.items() if metric in dev.metrics) if device == "all" else [device]
    if device == "all" and group_by != "none":
        raise ToolError("tabela godzinowa lub dobowa tylko dla jednego urządzenia")
    if not ids:
        raise ToolError(f"żadne urządzenie nie mierzy {metric}")
    m = catalog.METRICS[metric]
    result = ToolResult("measurement_stats", args)
    result.meta = {"metric": metric, "label": m.label, "unit": m.unit, "sources": base.sources(ctx, ids)}
    if args["period"]["kind"] == "now":
        result.period = {"kind": "now", "from": ctx.now.astimezone(ctx.tz).isoformat(), "to": ctx.now.astimezone(ctx.tz).isoformat()}
        result.rows = [{"device": d, "name": ctx.device(d).name, **_now_value(ctx, metric, d)} for d in ids]
        result.summary = result.rows[0] if len(ids) == 1 else {"devices": len(ids)}
        result.meta["source_table"] = "measurements"
        if all(r["value"] is None for r in result.rows):
            result.status = "no_data"
        return result
    limit = "hourly_csv_days" if group_by == "hour" else "minute_data_days"
    rng = base.resolve(ctx, args["period"], ctx.limit(limit), "podziału na godziny" if group_by == "hour" else "danych minutowych")
    result.period = base.period_info(rng, ctx.tz)
    if base.full_minutes(rng)[2] == 0:
        result.status = "empty_range"
        return result
    per = {d: _one_device(ctx, args, d, rng) for d in ids}
    if len(ids) == 1:
        one = per[device]
        result.rows = one.pop("rows", [])
        result.summary = one
    else:
        result.rows = [{"device": d, "name": ctx.device(d).name, **{k: v for k, v in s.items() if k != "rows"}}
                       for d, s in per.items()]
        result.summary = {"devices": len(ids)}
    result.meta["source_table"] = ", ".join(sorted({s["source_table"] for s in per.values()}))
    if args["compare"] == "previous":
        prev = base.periods.previous(args["period"], rng, ctx.tz)
        prev_stats = {d: _one_device(ctx, {**args, "group_by": "none"}, d, prev) for d in ids}
        result.meta["previous"] = {"period": base.period_info(prev, ctx.tz),
                                   "summary": {d: {k: v for k, v in s.items() if k != "rows"} for d, s in prev_stats.items()}}
        if len(ids) == 1:
            p = prev_stats[device]
            result.summary["diff_avg_pct"] = base.diff_pct(result.summary.get("avg"), p.get("avg"))
    if all(_empty(s) for s in per.values()):
        result.status = "no_data"
    return result
