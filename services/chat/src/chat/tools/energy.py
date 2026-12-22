"""T1 energy_summary, T2 ranking, T3 idle_off_hours (D3, luki L3, L9; K0-D9).

Źródło: `energy_state_1m` (minuta × urządzenie: kWh, zł, pokrycie, stan, strefa, zmiana) – limit 92 dni. T1 dla pełnych dób
lokalnych bez podziału na godziny / zmiany / strefy czyta `energy_daily` (limit 366 dni) – te same liczby, policzone przez
analitykę z tych samych minut.
Zużycie i koszt zawsze razem (T1). Pokrycie = sekundy z próbką mocy / długość zakresu. Szacunek z uzupełnieniem
(energia / pokrycie) tylko przy pokryciu od 50 % do 100 % (D8: brak danych ≠ zero).
Bieg jałowy = minuty `idle_waste` (bieg jałowy w czasie pracy dłuższy niż próg z configu analityki) – ta sama miara co
„Strata biegu jałowego” na pulpicie „Koszty i stany”.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import base
from .base import ToolContext, ToolResult

MIN_ESTIMATE_COVERAGE = 0.5

MINUTE_KEYS = {
    "none": "NULL::text",
    "day": "local_day::text",
    "hour": "date_trunc('hour', bucket)",          # godzina UTC = godzina lokalna (przesunięcia PL są pełnogodzinne)
    "shift": "coalesce(shift, '')",                # '' = poza zmianą
    "state": "state",
    "zone": "zone",
}

MINUTE_SQL = """
SELECT device_id, {key} AS key, count(*) AS minutes, sum(coverage) AS cov_minutes,
       sum(energy_wh) AS energy_wh, sum(cost_zl) AS cost_zl,
       coalesce(bool_or(price_provisional) FILTER (WHERE energy_wh IS NOT NULL), false) AS provisional,
       max(bucket) AS last_bucket
FROM energy_state_1m
WHERE device_id = ANY(%(devices)s) AND bucket >= %(start)s AND bucket < %(end)s
GROUP BY 1, 2
"""

COMPONENT_SQL = """
SELECT m.device_id, c.key, sum(m.energy_wh / 1000.0 * c.value::float8) AS cost_zl
FROM energy_state_1m m, jsonb_each_text(m.price_components) c
WHERE m.device_id = ANY(%(devices)s) AND m.bucket >= %(start)s AND m.bucket < %(end)s AND m.energy_wh IS NOT NULL
GROUP BY 1, 2
"""

DAILY_SQL = """
SELECT device_id, local_day, day_seconds, coverage, energy_wh, cost_zl, state_minutes, energy_by_state_wh, cost_by_state_zl,
       cost_by_component_zl, price_provisional
FROM energy_daily
WHERE device_id = ANY(%(devices)s) AND local_day >= %(d0)s AND local_day < %(d1)s
"""


# --- T1 ------------------------------------------------------------------------------------------------------------------------

def _totals(energy_wh, cost_zl, coverage, provisional) -> dict:
    est = coverage is not None and MIN_ESTIMATE_COVERAGE <= coverage < 1.0 and energy_wh is not None
    return {"energy_kwh": base.kwh(energy_wh), "cost_zl": cost_zl, "coverage": coverage,
            "energy_estimate_kwh": base.kwh(energy_wh / coverage) if est else None,
            "cost_estimate_zl": cost_zl / coverage if est and cost_zl is not None else None,
            "price_provisional": bool(provisional)}


def _add(a, b):
    if a is None:
        return b
    return a if b is None else a + b


def _minute_path(ctx: ToolContext, ids: list[str], rng, group_by: str) -> dict:
    first, last, n = base.full_minutes(rng)
    params = {"devices": ids, "start": first, "end": last}
    rows = ctx.query(MINUTE_SQL.format(key=MINUTE_KEYS["none" if group_by == "component" else group_by]), params)
    per_dev: dict[str, dict] = {d: {"energy_wh": None, "cost_zl": None, "cov": 0.0, "prov": False} for d in ids}
    groups: dict = {}
    computed_until = None
    for r in rows:
        acc = per_dev[r["device_id"]]
        acc["energy_wh"] = _add(acc["energy_wh"], r["energy_wh"])
        acc["cost_zl"] = _add(acc["cost_zl"], r["cost_zl"])
        acc["cov"] += r["cov_minutes"] or 0.0
        acc["prov"] = acc["prov"] or r["provisional"]
        lb = r["last_bucket"] + base.MINUTE
        computed_until = lb if computed_until is None or lb > computed_until else computed_until
        if group_by not in ("none", "component"):
            g = groups.setdefault(r["key"], {"energy_wh": None, "cost_zl": None, "cov": 0.0, "prov": False, "n": 0})
            g["n"] += r["minutes"]
            g["energy_wh"] = _add(g["energy_wh"], r["energy_wh"])
            g["cost_zl"] = _add(g["cost_zl"], r["cost_zl"])
            g["cov"] += r["cov_minutes"] or 0.0
            g["prov"] = g["prov"] or r["provisional"]
    devices = {d: _totals(a["energy_wh"], a["cost_zl"], (a["cov"] / n) if n else None, a["prov"]) for d, a in per_dev.items()}
    group_rows = []
    if group_by == "component":
        comp: dict[str, float] = {}
        for r in ctx.query(COMPONENT_SQL, params):
            comp[r["key"]] = comp.get(r["key"], 0.0) + (r["cost_zl"] or 0.0)
        group_rows = [{"key": k, "cost_zl": v} for k, v in sorted(comp.items(), key=lambda kv: -kv[1])]
    elif group_by in ("day", "hour"):
        group_rows = _time_groups(ctx, rng, groups, group_by, len(ids), first, last)
    elif group_by != "none":
        group_rows = [{"key": k, "energy_kwh": base.kwh(g["energy_wh"]), "cost_zl": g["cost_zl"],
                       "price_provisional": g["prov"], "minutes": g["n"]}
                      for k, g in sorted(groups.items(), key=lambda kv: str(kv[0]))]
    return {"devices": devices, "rows": group_rows, "minutes": n, "computed_until": computed_until,
            "source_table": "energy_state_1m"}


def _time_groups(ctx, rng, groups, group_by, n_dev, first, last) -> list[dict]:
    out = []
    if group_by == "day":
        for d in base.local_days(rng, ctx.tz):
            d0, d1 = base.day_bounds(d, ctx.tz)
            expected = base.overlap_minutes(d0, d1, first, last) * n_dev
            g = groups.get(d.isoformat(), {"energy_wh": None, "cost_zl": None, "cov": 0.0, "prov": False})
            out.append({"key": d.isoformat(), "day_type": ctx.cfg.day_type(d), "energy_kwh": base.kwh(g["energy_wh"]),
                        "cost_zl": g["cost_zl"], "coverage": (g["cov"] / expected) if expected else None,
                        "complete": expected == (d1 - d0).total_seconds() // 60 * n_dev,
                        "price_provisional": g["prov"]})
        return out
    h = first.replace(minute=0)
    while h < last:
        h1 = h + timedelta(hours=1)
        expected = base.overlap_minutes(h, h1, first, last) * n_dev
        g = groups.get(h, {"energy_wh": None, "cost_zl": None, "cov": 0.0, "prov": False})
        out.append({"key": h.astimezone(ctx.tz).isoformat(), "energy_kwh": base.kwh(g["energy_wh"]), "cost_zl": g["cost_zl"],
                    "coverage": (g["cov"] / expected) if expected else None, "complete": expected == 60 * n_dev,
                    "price_provisional": g["prov"]})
        h = h1
    return out


def _daily_path(ctx: ToolContext, ids: list[str], rng, group_by: str) -> dict:
    d0 = rng.start.astimezone(ctx.tz).date()
    d1 = rng.end.astimezone(ctx.tz).date()
    rows = ctx.query(DAILY_SQL, {"devices": ids, "d0": d0, "d1": d1})
    seconds = rng.duration.total_seconds()
    per_dev = {d: {"energy_wh": None, "cost_zl": None, "cov_s": 0.0, "prov": False} for d in ids}
    by_day: dict = {}
    by_key: dict = {}
    for r in rows:
        acc = per_dev[r["device_id"]]
        acc["energy_wh"] = _add(acc["energy_wh"], r["energy_wh"])
        acc["cost_zl"] = _add(acc["cost_zl"], r["cost_zl"])
        acc["cov_s"] += r["coverage"] * r["day_seconds"]
        acc["prov"] = acc["prov"] or r["price_provisional"]
        day = by_day.setdefault(r["local_day"], {"energy_wh": None, "cost_zl": None, "cov_s": 0.0, "secs": r["day_seconds"],
                                                 "prov": False})
        day["energy_wh"] = _add(day["energy_wh"], r["energy_wh"])
        day["cost_zl"] = _add(day["cost_zl"], r["cost_zl"])
        day["cov_s"] += r["coverage"] * r["day_seconds"]
        day["prov"] = day["prov"] or r["price_provisional"]
        if group_by == "state":
            for st, minutes in (r["state_minutes"] or {}).items():
                g = by_key.setdefault(st, {"energy_wh": None, "cost_zl": None, "minutes": 0, "prov": False})
                g["minutes"] += minutes
                g["energy_wh"] = _add(g["energy_wh"], (r["energy_by_state_wh"] or {}).get(st))
                g["cost_zl"] = _add(g["cost_zl"], (r["cost_by_state_zl"] or {}).get(st))
                g["prov"] = g["prov"] or r["price_provisional"]
        if group_by == "component":
            for comp, cost in (r["cost_by_component_zl"] or {}).items():
                by_key[comp] = by_key.get(comp, 0.0) + (cost or 0.0)
    devices = {d: _totals(a["energy_wh"], a["cost_zl"], a["cov_s"] / seconds if seconds else None, a["prov"])
               for d, a in per_dev.items()}
    group_rows: list[dict] = []
    if group_by == "day":
        d = d0
        while d < d1:
            s0, s1 = base.day_bounds(d, ctx.tz)
            secs = (s1 - s0).total_seconds() * len(ids)
            g = by_day.get(d, {"energy_wh": None, "cost_zl": None, "cov_s": 0.0, "prov": False})
            group_rows.append({"key": d.isoformat(), "day_type": ctx.cfg.day_type(d), "energy_kwh": base.kwh(g["energy_wh"]),
                               "cost_zl": g["cost_zl"], "coverage": g["cov_s"] / secs, "complete": True,
                               "price_provisional": g["prov"]})
            d += timedelta(days=1)
    elif group_by == "state":
        group_rows = [{"key": k, "energy_kwh": base.kwh(g["energy_wh"]), "cost_zl": g["cost_zl"], "minutes": g["minutes"],
                       "price_provisional": g["prov"]} for k, g in sorted(by_key.items())]
    elif group_by == "component":
        group_rows = [{"key": k, "cost_zl": v} for k, v in sorted(by_key.items(), key=lambda kv: -kv[1])]
    return {"devices": devices, "rows": group_rows, "minutes": int(seconds // 60), "computed_until": None,
            "source_table": "energy_daily"}


def _compute(ctx: ToolContext, ids: list[str], rng, group_by: str) -> dict:
    if base.is_day_aligned(rng, ctx.tz) and group_by in ("none", "day", "state", "component"):
        base.periods.check_length(rng, ctx.limit("daily_data_days"), "danych dobowych")
        part = _daily_path(ctx, ids, rng, group_by)
    else:
        if group_by == "hour":
            base.periods.check_length(rng, ctx.limit("hourly_csv_days"), "podziału na godziny")
        base.periods.check_length(rng, ctx.limit("minute_data_days"), "danych minutowych")
        part = _minute_path(ctx, ids, rng, group_by)
    total_e = total_c = None
    cov = 0.0
    prov = False
    for t in part["devices"].values():
        total_e = _add(total_e, None if t["energy_kwh"] is None else t["energy_kwh"] * 1000)
        total_c = _add(total_c, t["cost_zl"])
        cov += t["coverage"] or 0.0
        prov = prov or t["price_provisional"]
    part["summary"] = _totals(total_e, total_c, cov / len(ids) if ids and part["minutes"] else None, prov)
    return part


def _full_days_only(ctx: ToolContext, rng, group_by: str):
    """Rok bieżący („w tym roku”, „w 2026”) kończy się na „teraz” i jest dłuższy niż limit danych minutowych: liczymy z danych
    dobowych do ostatniej północy – bez bieżącej, niepełnej doby (limit 366 zamiast 92 dni). Zakres w odpowiedzi pokazuje
    faktyczny koniec. Tak samo „ostatnie N dni” dłuższe niż limit minutowy („w ostatnim roku” = 365): N pełnych dób do
    ostatniej północy (decyzja 11.12, odp. 3). `range` zostaje bez zmian – dopytanie o krótszy okres (D3).
    Krótki rok bieżący (do 92 dni, także 1 stycznia) idzie ścieżką minutową do „teraz” – jak „dziś”."""
    if (rng.kind not in ("this_year", "year", "last_n_days") or group_by not in ("none", "day", "state", "component")
            or base.is_day_aligned(rng, ctx.tz) or rng.duration <= timedelta(days=ctx.limit("minute_data_days"), hours=1)):
        return rng, False
    s, e = rng.start.astimezone(ctx.tz), rng.end.astimezone(ctx.tz)
    end = datetime.combine(e.date(), datetime.min.time(), tzinfo=ctx.tz)
    if rng.kind == "last_n_days":
        return base.periods.Range(datetime.combine(s.date(), datetime.min.time(), tzinfo=ctx.tz), end, rng.kind), True
    if (s.hour, s.minute, s.second, s.microsecond) != (0, 0, 0, 0):
        return rng, False
    return base.periods.Range(rng.start, end, rng.kind), True


# first_day – najpóźniejszy z pierwszych dni urządzeń (przy „all”: od kiedy wszystkie urządzenia okresu mają dane; review
# e6-poprawki-1, 7); days – doby z danymi któregokolwiek urządzenia
DATA_DAYS_SQL = """
SELECT max(first_day) AS first_day, (SELECT count(DISTINCT local_day) FROM energy_daily
        WHERE device_id = ANY(%(devices)s) AND local_day >= %(d0)s AND local_day < %(d1)s) AS days
FROM (SELECT device_id, min(local_day) AS first_day FROM energy_daily
      WHERE device_id = ANY(%(devices)s) AND local_day >= %(d0)s AND local_day < %(d1)s GROUP BY device_id) AS per_device
"""


DATA_DAYS_MIN = 2                                     # pokrycie liczone dla okresów od 2 pełnych dób (E6 poprawki 1, pkt 2d)


def _full_day_bounds(rng, tz) -> tuple:
    """Pełne doby lokalne wewnątrz zakresu: (pierwsza, koniec wyłącznie). Niepełna doba na początku i na końcu odpada."""
    s, e = rng.start.astimezone(tz), rng.end.astimezone(tz)
    d0 = s.date() if (s.hour, s.minute, s.second, s.microsecond) == (0, 0, 0, 0) else s.date() + timedelta(days=1)
    return d0, e.date()


def _data_days(ctx: ToolContext, ids: list[str], rng) -> dict | None:
    """Pokrycie okresu danymi dobowymi: ile pełnych dób okresu ma wiersz w energy_daily i od kiedy (uwaga na karcie:
    „dane od …” – okres zaczyna się przed pierwszymi danymi). None – mniej niż DATA_DAYS_MIN pełnych dób."""
    d0, d1 = _full_day_bounds(rng, ctx.tz)
    if (d1 - d0).days < DATA_DAYS_MIN:
        return None
    row = ctx.one(DATA_DAYS_SQL, {"devices": ids, "d0": d0, "d1": d1}) or {}
    first = row.get("first_day")
    return {"first_day": first.isoformat() if first else None, "days": row.get("days") or 0, "expected": (d1 - d0).days,
            "from_day": d0.isoformat()}


def energy_summary(ctx: ToolContext, args: dict) -> ToolResult:
    device, group_by, compare = args["device"], args["group_by"], args["compare"]
    ids, skipped = base.energy_devices(ctx, device)
    if not ids:
        return base.no_energy("energy_summary", args, ctx, device)
    rng = base.periods.resolve(args["period"], ctx.now, ctx.tz)
    rng, full_days_only = _full_days_only(ctx, rng, group_by)
    result = ToolResult("energy_summary", args, period=base.period_info(rng, ctx.tz))
    if base.full_minutes(rng)[2] == 0:
        result.status = "empty_range"
        return result
    part = _compute(ctx, ids, rng, group_by)
    total_e = part["summary"]["energy_kwh"]
    total_c = part["summary"]["cost_zl"]
    result.summary = part["summary"]
    result.meta = {"devices": [{"device": d, "name": ctx.device(d).name, "source": ctx.device(d).source,
                                **part["devices"][d],
                                "share_energy_pct": base.ratio(part["devices"][d]["energy_kwh"], total_e) and
                                base.ratio(part["devices"][d]["energy_kwh"], total_e) * 100,
                                "share_cost_pct": base.ratio(part["devices"][d]["cost_zl"], total_c) and
                                base.ratio(part["devices"][d]["cost_zl"], total_c) * 100} for d in ids],
                   "skipped": skipped, "sources": base.sources(ctx, ids), "source_table": part["source_table"],
                   "computed_until": part["computed_until"] and part["computed_until"].astimezone(ctx.tz).isoformat(),
                   **base.day_types(ctx, rng)}
    if full_days_only:
        result.meta["full_days_only"] = True
    data_days = _data_days(ctx, ids, rng)
    if data_days is not None:
        result.meta["data_days"] = data_days
    result.rows = part["rows"]
    if compare == "previous":
        if full_days_only and rng.kind == "last_n_days":   # pełne doby: tyle samo dób kalendarzowych wcześniej (zmiana czasu)
            d0, d1 = rng.start.astimezone(ctx.tz).date(), rng.end.astimezone(ctx.tz).date()
            start = datetime.combine(d0 - (d1 - d0), datetime.min.time(), tzinfo=ctx.tz)
            prev = base.periods.Range(start, rng.start, rng.kind)
        else:
            prev = base.periods.previous(args["period"], rng, ctx.tz)
        prev_part = _compute(ctx, ids, prev, "none")
        result.meta["previous"] = {"period": base.period_info(prev, ctx.tz), "summary": prev_part["summary"],
                                   "source_table": prev_part["source_table"]}
        result.summary["diff_energy_pct"] = base.diff_pct(total_e, prev_part["summary"]["energy_kwh"])
        result.summary["diff_cost_pct"] = base.diff_pct(total_c, prev_part["summary"]["cost_zl"])
    if all(t["energy_kwh"] is None for t in part["devices"].values()):
        result.status = "no_data"
    return result


# --- T2 ------------------------------------------------------------------------------------------------------------------------

RANKING_SQL = """
SELECT device_id,
       sum(energy_wh) AS energy_wh, sum(cost_zl) AS cost_zl,
       count(*) FILTER (WHERE idle_waste) AS idle_minutes, sum(cost_zl) FILTER (WHERE idle_waste) AS idle_cost_zl,
       sum(energy_wh) FILTER (WHERE time_category = 'off_hours') AS off_hours_wh,
       sum(coverage) AS cov_minutes,
       coalesce(bool_or(price_provisional) FILTER (WHERE energy_wh IS NOT NULL), false) AS provisional
FROM energy_state_1m
WHERE device_id = ANY(%(devices)s) AND bucket >= %(start)s AND bucket < %(end)s
GROUP BY device_id
"""

MEASURES = {          # miara → (kolumna, przelicznik, jednostka)
    "energy": ("energy_wh", 1 / 1000, "kWh"),
    "cost": ("cost_zl", 1, "zł"),
    "idle_minutes": ("idle_minutes", 1, "min"),
    "idle_cost": ("idle_cost_zl", 1, "zł"),
    "off_hours_energy": ("off_hours_wh", 1 / 1000, "kWh"),
}


def ranking(ctx: ToolContext, args: dict) -> ToolResult:
    measure, top_n = args["measure"], args["top_n"]
    ids, skipped = base.energy_devices(ctx, "all")
    rng = base.resolve(ctx, args["period"], ctx.limit("minute_data_days"), "danych minutowych")
    result = ToolResult("ranking", args, period=base.period_info(rng, ctx.tz))
    first, last, n = base.full_minutes(rng)
    if n == 0:
        result.status = "empty_range"
        return result
    col, factor, unit = MEASURES[measure]
    rows = {r["device_id"]: r for r in ctx.query(RANKING_SQL, {"devices": ids, "start": first, "end": last})}
    items = []
    for d in ids:
        r = rows.get(d)
        raw = r[col] if r else None
        value = None if raw is None else raw * factor
        items.append({"device": d, "name": ctx.device(d).name, "source": ctx.device(d).source, "value": value,
                      "coverage": (r["cov_minutes"] / n) if r else 0.0, "price_provisional": bool(r and r["provisional"])})
    total = sum(i["value"] for i in items if i["value"] is not None) if any(i["value"] is not None for i in items) else None
    items.sort(key=lambda i: (i["value"] is None, -(i["value"] or 0), i["device"]))
    for pos, i in enumerate(items, 1):
        i["rank"] = pos
        i["share_pct"] = base.ratio(i["value"], total) * 100 if base.ratio(i["value"], total) is not None else None
    result.rows = items[:top_n]
    result.summary = {"measure": measure, "unit": unit, "total": total, "devices_ranked": len(items)}
    result.meta = {"skipped": skipped, "sources": base.sources(ctx, ids), "source_table": "energy_state_1m",
                   "price_provisional": any(i["price_provisional"] for i in items), **base.day_types(ctx, rng)}
    if total is None:
        result.status = "no_data"
    return result


# --- T3 ------------------------------------------------------------------------------------------------------------------------

IDLE_SQL = """
SELECT device_id, {key} AS key,
       count(*) FILTER (WHERE idle_waste) AS idle_waste_min,
       sum(energy_wh) FILTER (WHERE idle_waste) AS idle_waste_wh, sum(cost_zl) FILTER (WHERE idle_waste) AS idle_waste_zl,
       count(*) FILTER (WHERE state = 'idle' AND time_category = 'work') AS idle_work_min,
       sum(energy_wh) FILTER (WHERE time_category = 'off_hours' AND state = 'off') AS standby_wh,
       sum(cost_zl) FILTER (WHERE time_category = 'off_hours' AND state = 'off') AS standby_zl,
       count(*) FILTER (WHERE time_category = 'off_hours' AND state IN ('idle', 'run')) AS left_on_min,
       sum(energy_wh) FILTER (WHERE time_category = 'off_hours' AND state IN ('idle', 'run')) AS left_on_wh,
       sum(cost_zl) FILTER (WHERE time_category = 'off_hours' AND state IN ('idle', 'run')) AS left_on_zl,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY power_avg_w)
           FILTER (WHERE time_category = 'off_hours' AND state <> 'no_data') AS base_power_w,
       sum(coverage) AS cov_minutes,
       coalesce(bool_or(price_provisional) FILTER (WHERE energy_wh IS NOT NULL), false) AS provisional
FROM energy_state_1m
WHERE device_id = ANY(%(devices)s) AND bucket >= %(start)s AND bucket < %(end)s
GROUP BY 1, 2
"""

IDLE_FIELDS = ("idle_waste_min", "idle_waste_wh", "idle_waste_zl", "idle_work_min", "standby_wh", "standby_zl",
               "left_on_min", "left_on_wh", "left_on_zl")


def _idle_row(r: dict | None, expected_min: int) -> dict:
    if r is None:
        return {"idle_waste_min": 0, "idle_waste_kwh": None, "idle_waste_zl": None, "idle_work_min": 0,
                "standby_kwh": None, "standby_zl": None, "left_on_min": 0, "left_on_kwh": None, "left_on_zl": None,
                "base_power_w": None, "coverage": 0.0 if expected_min else None, "price_provisional": False}
    return {"idle_waste_min": r["idle_waste_min"], "idle_waste_kwh": base.kwh(r["idle_waste_wh"]),
            "idle_waste_zl": r["idle_waste_zl"], "idle_work_min": r["idle_work_min"],
            "standby_kwh": base.kwh(r["standby_wh"]), "standby_zl": r["standby_zl"],
            "left_on_min": r["left_on_min"], "left_on_kwh": base.kwh(r["left_on_wh"]), "left_on_zl": r["left_on_zl"],
            "base_power_w": r["base_power_w"], "coverage": (r["cov_minutes"] / expected_min) if expected_min else None,
            "price_provisional": bool(r["provisional"])}


def idle_off_hours(ctx: ToolContext, args: dict) -> ToolResult:
    device = args["device"]
    ids, skipped = base.energy_devices(ctx, device)
    if not ids:
        return base.no_energy("idle_off_hours", args, ctx, device)
    rng = base.resolve(ctx, args["period"], ctx.limit("minute_data_days"), "danych minutowych")
    result = ToolResult("idle_off_hours", args, period=base.period_info(rng, ctx.tz))
    first, last, n = base.full_minutes(rng)
    if n == 0:
        result.status = "empty_range"
        return result
    params = {"devices": ids, "start": first, "end": last}
    per_dev = {r["device_id"]: r for r in ctx.query(IDLE_SQL.format(key="NULL::text"), params)}
    devices = [{"device": d, "name": ctx.device(d).name, "source": ctx.device(d).source, **_idle_row(per_dev.get(d), n)}
               for d in ids]
    summary = {k: None for k in ("idle_waste_kwh", "idle_waste_zl", "standby_kwh", "standby_zl", "left_on_kwh", "left_on_zl")}
    summary.update({"idle_waste_min": 0, "idle_work_min": 0, "left_on_min": 0})
    for row in devices:
        for k in summary:
            summary[k] = _add(summary[k], row[k])
    summary["coverage"] = sum(r["coverage"] or 0 for r in devices) / len(devices)
    summary["price_provisional"] = any(r["price_provisional"] for r in devices)
    if len(ids) == 1:
        summary["base_power_w"] = devices[0]["base_power_w"]
    result.summary = summary
    days = base.local_days(rng, ctx.tz)
    if len(ids) == 1 and len(days) > 1:                       # tabela dobowa (moc bazowa na noc, strata na dobę)
        by_day = {r["key"]: r for r in ctx.query(IDLE_SQL.format(key="local_day::text"), params)}
        for d in days:
            d0, d1 = base.day_bounds(d, ctx.tz)
            result.rows.append({"key": d.isoformat(), "day_type": ctx.cfg.day_type(d),
                                **_idle_row(by_day.get(d.isoformat()), base.overlap_minutes(d0, d1, first, last))})
    else:
        result.rows = devices
    result.meta = {"devices": devices, "skipped": skipped, "sources": base.sources(ctx, ids), "source_table": "energy_state_1m",
                   **base.day_types(ctx, rng)}
    return result
