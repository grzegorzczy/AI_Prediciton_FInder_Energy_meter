"""T11 energy_forecast – szacowane zużycie i koszt do końca bieżącego albo na następny miesiąc (D15, L9).

Metoda objaśnialna, liczona przy pytaniu, bez zapisu do bazy i bez zmian w `analytics`:
  * historia = ostatnie 28 dób lokalnych przed dzisiejszą; doba „pełna” = zamknięta, z szacunkiem z uzupełnieniem w `energy_daily`
    (pokrycie ≥ 50 %) dla każdego urządzenia; wartość doby = suma urządzeń;
  * < 14 pełnych dób → status `too_few_days` („za mało danych”), bez liczb;
  * średnia doby osobno dla typu dnia (roboczy / sobota / niedziela i święto – kalendarz z site.yaml) × liczba takich dób w okresie;
    dziś: zmierzone od północy + reszta doby (część średniej typu dnia);
  * bieżący miesiąc: + zużycie już zmierzone od 1. dnia (T1, minuty);
  * przedział = suma 10. i 90. percentyla dób danego typu (rozrzut dób), domknięty do średniej, gdy odstająca doba przesuwa
    średnią poza percentyle (`interval_clamped_types`); typ bez historii – średnia wszystkich dób (dopisek);
  * koszt = kWh × średnia cena z tych samych dób (Σ koszt / Σ energia), stawki tymczasowe oznaczone.
W odpowiedzi zawsze „szacunek” (szablon k4).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import base
from .base import ToolContext, ToolResult
from .energy import _compute

HISTORY_DAYS = 28
MIN_DAYS = 14

HISTORY_SQL = """
SELECT local_day, count(*) AS devices, sum(energy_estimate_wh) AS wh, sum(cost_estimate_zl) AS zl,
       bool_or(price_provisional) AS provisional
FROM energy_daily
WHERE device_id = ANY(%(devices)s) AND local_day >= %(d0)s AND local_day < %(d1)s AND energy_estimate_wh IS NOT NULL
GROUP BY local_day
"""


def _percentile(values: list[float], q: float) -> float:
    """Percentyl liniowy (jak numpy / percentile_cont)."""
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _month_bounds(d: date, months: int) -> tuple[date, date]:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    first = date(y, m + 1, 1)
    y2, m2 = divmod(first.year * 12 + first.month, 12)
    return first, date(y2, m2 + 1, 1)


def energy_forecast(ctx: ToolContext, args: dict) -> ToolResult:
    device, month = args["device"], args["month"]
    ids, skipped = base.energy_devices(ctx, device)
    if not ids:
        return base.no_energy("energy_forecast", args, ctx, device)
    local_now = ctx.now.astimezone(ctx.tz)
    today = local_now.date()
    first, end = _month_bounds(today, 0 if month == "current" else 1)
    result = ToolResult("energy_forecast", args,
                        period={"kind": "month", "from": datetime.combine(first, datetime.min.time(), ctx.tz).isoformat(),
                                "to": datetime.combine(end, datetime.min.time(), ctx.tz).isoformat()})
    h0 = today - timedelta(days=HISTORY_DAYS)
    rows = ctx.query(HISTORY_SQL, {"devices": ids, "d0": h0, "d1": today})
    days = [r for r in rows if r["devices"] == len(ids)]                 # pełna doba = szacunek dla każdego urządzenia
    result.meta = {"history": {"from": h0.isoformat(), "to": today.isoformat(), "full_days": len(days)},
                   "skipped": skipped, "sources": base.sources(ctx, ids), "source_table": "energy_daily, energy_state_1m"}
    if len(days) < MIN_DAYS:
        result.status = "too_few_days"
        return result
    by_type: dict[str, list[float]] = {}
    for r in days:
        by_type.setdefault(ctx.cfg.day_type(r["local_day"]), []).append(r["wh"] / 1000.0)
    all_kwh = [r["wh"] / 1000.0 for r in days]
    price = sum(r["zl"] for r in days) / sum(r["wh"] / 1000.0 for r in days)
    provisional = any(r["provisional"] for r in days)

    def stats(t: str) -> tuple[float, float, float, bool]:
        vals = by_type.get(t)
        fallback = not vals
        vals = vals or all_kwh
        mean, p10, p90 = sum(vals) / len(vals), _percentile(vals, 0.1), _percentile(vals, 0.9)
        if not p10 <= mean <= p90:                 # odstająca doba przesuwa średnią poza percentyle – przedział domknięty
            clamped.add(t)
        return mean, min(p10, mean), max(p90, mean), fallback

    clamped: set[str] = set()
    est = low = high = 0.0
    counts: dict[str, int] = {}
    fallback_types: set[str] = set()
    d = max(first, today)
    while d < end:
        t = ctx.cfg.day_type(d)
        mean, p10, p90, fb = stats(t)
        if fb:
            fallback_types.add(t)
        share = 1.0
        if d == today:                                         # reszta dzisiejszej doby
            day_start = datetime.combine(d, datetime.min.time(), ctx.tz)
            day_len = (datetime.combine(d + timedelta(days=1), datetime.min.time(), ctx.tz).astimezone(base.UTC)
                       - day_start.astimezone(base.UTC)).total_seconds()
            share = 1.0 - (ctx.now - day_start).total_seconds() / day_len
        else:
            counts[t] = counts.get(t, 0) + 1
        est += mean * share
        low += p10 * share
        high += p90 * share
        d += timedelta(days=1)
    measured_kwh = measured_zl = 0.0
    if month == "current":
        rng = base.periods.resolve({"kind": "this_month"}, ctx.now, ctx.tz)
        if base.full_minutes(rng)[2] > 0:
            part = _compute(ctx, ids, rng, "none")
            measured_kwh = part["summary"]["energy_estimate_kwh"] or part["summary"]["energy_kwh"] or 0.0
            measured_zl = part["summary"]["cost_estimate_zl"] or part["summary"]["cost_zl"] or 0.0
            provisional = provisional or part["summary"]["price_provisional"]
    result.summary = {
        "energy_kwh": measured_kwh + est, "energy_low_kwh": measured_kwh + low, "energy_high_kwh": measured_kwh + high,
        "cost_zl": measured_zl + est * price, "cost_low_zl": measured_zl + low * price, "cost_high_zl": measured_zl + high * price,
        "measured_kwh": measured_kwh, "measured_zl": measured_zl, "remaining_kwh": est,
        "remaining_days_by_type": counts, "price_zl_kwh": price, "price_provisional": provisional,
        "day_type_means_kwh": {t: sum(v) / len(v) for t, v in sorted(by_type.items())},
        "day_type_counts_history": {t: len(v) for t, v in sorted(by_type.items())},
        "types_without_history": sorted(fallback_types),
        "interval_clamped_types": sorted(clamped),
    }
    return result
