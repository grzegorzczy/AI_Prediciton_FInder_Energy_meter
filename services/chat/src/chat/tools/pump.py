"""T7 pump_condition – stan techniczny pompy (D3, D8, zasada 8).

Te same źródła i wzory co pulpit „Pompa” w chwili „teraz” z kontekstu:
  * poziom oceny = najwyższe otwarte zdarzenie `machine` pompy (panel „Stan oceny”); brak – „bez zdarzeń”;
  * drgania = średnia z ostatnich 60 minut pracy w ciągu 7 dni (panel „Drgania (ost. godz. pracy)”), obok mediana 15 ostatnich
    minut pracy (D3);
  * temperatura łożyska = ostatnia minuta z ostatnich 10 min (panel „Temperatura łożyska teraz”), obok mediana 15 minut pracy;
  * szacowana liczba dni (kalendarzowych) do przekroczenia progu z przedziałem = ostatni wiersz `trend_daily` do dziś; przy braku
    liczby – status i powód (`target_reached`, `no_trend`: `slope` / `too_few_days` / `weak_fit`) – szablon po polsku w k4;
  * odchylenie od stanu zdrowego = ostatni wynik `anomaly_scores` i udział minut poza progiem wśród 60 ostatnich ocenionych.
Narzędzie niczego nie prognozuje samo – tylko czyta wynik analityki (k7c: bez zmian w modelu i configu oceny).

Stany po powrocie (E6 krok 1a, review 11.12):
  * próg przekroczony: otwarte zdarzenie `vibration` o poziomie `critical` → `threshold_exceeded` (od kiedy = chwila przejścia
    w ten poziom z `details.transitions`, najwyższa wartość, próg). `trend_daily` liczy się na koniec doby, więc jego ostatni
    wiersz może jeszcze mówić „ok, 0,4 dnia” – wtedy liczby dni nie podajemy (szablon);
  * uczenie modelu po wymianie łożyska: otwarte zdarzenie `model_unavailable` (kategoria `data`) z `reason: window_open` →
    `model_learning` (okno nauki). Oceny IF i wiersze trendu sprzed pierwszej doby okna dotyczą starego łożyska: ocen nie
    zwracamy (w oknie nauki model nie ocenia, a analityka nie zamyka zdarzenia `anomaly` starego modelu – review 11.12), trend
    dostaje `before_replacement`;
  * przy przekroczonym progu otwarte zdarzenie `trend` (zamyka je dopiero obliczenie dobowe) nie trafia do odpowiedzi – jego
    komunikat podaje liczbę dni, która straciła sens.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import base
from .base import ToolContext, ToolResult

LEVEL_SQL = """
SELECT severity, kind, opened_at, value_worst, threshold, unit, message, details
FROM events
WHERE device_id = %(device)s AND category = 'machine' AND opened_at <= %(now)s AND (closed_at IS NULL OR closed_at > %(now)s)
ORDER BY CASE severity WHEN 'critical' THEN 4 WHEN 'alarm' THEN 3 WHEN 'warning' THEN 2 ELSE 1 END DESC, opened_at DESC
"""

RUNNING_SQL = """
SELECT avg(vibration_avg) FILTER (WHERE rn <= 60) AS vibration_last_hour,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY vibration_avg) FILTER (WHERE rn <= 15) AS vibration_median_15,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY bearing_temperature_avg) FILTER (WHERE rn <= 15) AS temperature_median_15,
       count(*) FILTER (WHERE rn <= 60) AS running_minutes, max(bucket) AS last_running
FROM (SELECT bucket, vibration_avg, bearing_temperature_avg, row_number() OVER (ORDER BY bucket DESC) AS rn
      FROM pump_1m_calc
      WHERE device_id = %(device)s AND running AND bucket <= %(now)s - INTERVAL '1 minute'
        AND bucket > %(now)s - INTERVAL '7 days'
      ORDER BY bucket DESC LIMIT 60) r
"""

NOW_SQL = """
SELECT bucket, bearing_temperature_avg, speed_avg, running
FROM pump_1m_calc
WHERE device_id = %(device)s AND bucket <= %(now)s - INTERVAL '1 minute' AND bucket > %(now)s - INTERVAL '10 minutes'
ORDER BY bucket DESC LIMIT 1
"""

TREND_SQL = """
SELECT local_day, target, day_median, eval_minutes, window_days, slope_per_day, r2, days_to_target, days_lower, days_upper,
       interval_floor_applied, interval_clamped, status, reason
FROM trend_daily
WHERE device_id = %(device)s AND metric = 'vibration' AND local_day <= %(today)s AND local_day > %(since)s
ORDER BY local_day DESC
"""

ANOMALY_SQL = """
SELECT max(bucket) AS last_bucket,
       (array_agg(score ORDER BY bucket DESC))[1] AS score, (array_agg(threshold ORDER BY bucket DESC))[1] AS threshold,
       (array_agg(is_outside ORDER BY bucket DESC))[1] AS is_outside,
       count(*) AS scored_minutes, count(*) FILTER (WHERE is_outside) AS outside_minutes
FROM (SELECT bucket, score, threshold, is_outside FROM anomaly_scores
      WHERE device_id = %(device)s AND bucket <= %(now)s - INTERVAL '1 minute' AND bucket > %(now)s - INTERVAL '7 days'
      ORDER BY bucket DESC LIMIT 60) a
"""


LEARNING_SQL = """
SELECT opened_at, details
FROM events
WHERE device_id = %(device)s AND category = 'data' AND kind = 'model_unavailable' AND details->>'reason' = 'window_open'
  AND opened_at <= %(now)s AND (closed_at IS NULL OR closed_at > %(now)s)
ORDER BY opened_at DESC LIMIT 1
"""


def _since(event: dict, tz) -> str:
    """Od kiedy trwa obecny poziom zdarzenia: ostatnie przejście w ten poziom (`details.transitions`), inaczej otwarcie."""
    at = event["opened_at"]
    for t in reversed((event.get("details") or {}).get("transitions") or []):
        if isinstance(t, dict) and t.get("severity") == event["severity"] and t.get("at"):
            try:
                parsed = datetime.fromisoformat(t["at"])
            except (TypeError, ValueError):
                break
            if parsed.tzinfo is not None:
                at = parsed
            break
    return at.astimezone(tz).isoformat()


def _learning(row: dict | None) -> dict | None:
    if not row:
        return None
    d = row.get("details") or {}
    try:
        first, after = date.fromisoformat(d["train_from"]), date.fromisoformat(d["train_to"])
    except (KeyError, TypeError, ValueError):
        return None
    return {"train_from": first.isoformat(), "last_day": (after - timedelta(days=1)).isoformat(), "scoring_from": after.isoformat()}


def _trend(row: dict) -> dict:
    upper = row["days_upper"]
    return {"local_day": row["local_day"].isoformat(), "status": row["status"], "reason": row["reason"],
            "target": row["target"], "days_to_target": row["days_to_target"], "days_lower": row["days_lower"],
            "days_upper": None if upper is None or upper == float("inf") else upper,
            "upper_open": upper == float("inf"), "day_median": row["day_median"], "eval_minutes": row["eval_minutes"],
            "r2": row["r2"], "slope_per_day": row["slope_per_day"],
            "interval_floor_applied": row["interval_floor_applied"], "interval_clamped": row["interval_clamped"]}


def pump_condition(ctx: ToolContext, args: dict) -> ToolResult:
    device, history_days = args["device"], args["history_days"]
    p = {"device": device, "now": ctx.now}
    today = ctx.now.astimezone(ctx.tz).date()
    result = ToolResult("pump_condition", args, period={"kind": "now", "from": ctx.now.astimezone(ctx.tz).isoformat(),
                                                        "to": ctx.now.astimezone(ctx.tz).isoformat()})
    events = ctx.query(LEVEL_SQL, p)
    learning_row = ctx.one(LEARNING_SQL, p)
    learning = _learning(learning_row)
    if learning:
        events = [e for e in events if not (e["kind"] == "anomaly" and e["opened_at"] < learning_row["opened_at"])]
    critical = next((e for e in events if e["kind"] == "vibration" and e["severity"] == "critical"), None)
    if critical:
        events = [e for e in events if e["kind"] != "trend"]
    top = events[0] if events else None
    running = ctx.one(RUNNING_SQL, p) or {}
    now_row = ctx.one(NOW_SQL, p)
    days_back = max(history_days or 1, 1)
    trend_rows = ctx.query(TREND_SQL, {**p, "today": today, "since": today - timedelta(days=max(days_back, 14))})
    anomaly = ctx.one(ANOMALY_SQL, p) or {}
    latest = _trend(trend_rows[0]) if trend_rows else None
    if learning:
        first = date.fromisoformat(learning["train_from"])
        if latest:
            latest["before_replacement"] = date.fromisoformat(latest["local_day"]) < first
        anomaly = {}                                           # w oknie nauki nie ma oceny – oceny są ze starego modelu
    result.summary = {
        "level": top["severity"] if top else "none",
        "level_kind": top["kind"] if top else None,
        "open_machine_events": [{"severity": e["severity"], "kind": e["kind"],
                                 "opened_at": e["opened_at"].astimezone(ctx.tz).isoformat(), "since": _since(e, ctx.tz),
                                 "message": e["message"]}
                                for e in events],
        "threshold_exceeded": None if critical is None else {
            "since": _since(critical, ctx.tz), "value_worst": critical["value_worst"], "threshold": critical["threshold"],
            "unit": critical["unit"] or "mm/s"},
        "model_learning": learning,
        "vibration_mm_s": running.get("vibration_last_hour"),
        "vibration_median_15_mm_s": running.get("vibration_median_15"),
        "running_minutes_used": running.get("running_minutes") or 0,
        "last_running_minute": running["last_running"].astimezone(ctx.tz).isoformat() if running.get("last_running") else None,
        "bearing_temperature_c": now_row["bearing_temperature_avg"] if now_row else None,
        "bearing_temperature_median_15_c": running.get("temperature_median_15"),
        "running_now": bool(now_row and now_row["running"]),
        "trend": latest,
        "anomaly": None if not anomaly.get("last_bucket") else {
            "minute": anomaly["last_bucket"].astimezone(ctx.tz).isoformat(), "score": anomaly["score"],
            "threshold": anomaly["threshold"], "is_outside": anomaly["is_outside"],
            "scored_minutes": anomaly["scored_minutes"], "outside_minutes": anomaly["outside_minutes"]},
    }
    if history_days:
        since = today - timedelta(days=history_days)
        result.rows = [_trend(r) for r in reversed(trend_rows) if r["local_day"] > since]
        if learning:
            for row in result.rows:
                row["before_replacement"] = date.fromisoformat(row["local_day"]) < date.fromisoformat(learning["train_from"])
    if latest is None:
        result.status = "no_trend_data"
    dev = ctx.device(device)
    result.meta = {"device": device, "name": dev.name, "sources": [dev.source],
                   "source_table": "events, pump_1m_calc, trend_daily, anomaly_scores"}
    return result
