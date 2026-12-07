"""Przykładowe wyniki narzędzi T1–T11 (postać ToolResult z k3) do testów szablonów i routera bez bazy (k4).

Liczby celowo „nieokrągłe” (1234,567 kWh), żeby testy zasady 5 i formatów miały czego szukać. Statusy: ok, no_data,
empty_range, no_energy_measurement, too_few_days, no_trend_data i powody braku trendu (zasada 8).
"""
from __future__ import annotations

from chat.tools.base import ToolResult

DAY = {"kind": "yesterday", "from": "2026-12-01T00:00:00+01:00", "to": "2026-12-02T00:00:00+01:00"}
NOW_P = {"kind": "now", "from": "2026-12-02T10:17:30+01:00", "to": "2026-12-02T10:17:30+01:00"}
MONTH = {"kind": "month", "from": "2026-11-01T00:00:00+01:00", "to": "2026-12-01T00:00:00+01:00"}
ENERGY_KWH = 1234.567
COST_ZL = 987.654


def totals(e=ENERGY_KWH, c=COST_ZL, cov=1.0, prov=False):
    est = cov is not None and 0.5 <= cov < 1
    return {"energy_kwh": e, "cost_zl": c, "coverage": cov, "energy_estimate_kwh": e / cov if est else None,
            "cost_estimate_zl": c / cov if est else None, "price_provisional": prov}


def energy_summary(device="sim_pasteryzator", group_by="none", compare="none", cov=1.0, prov=False, status="ok"):
    args = {"device": device, "period": {"kind": "yesterday"}, "group_by": group_by, "compare": compare}
    r = ToolResult("energy_summary", args, status=status, period=DAY, summary=totals(cov=cov, prov=prov))
    devs = [{"device": device if device != "all" else "sim_pasteryzator", "name": "Pasteryzator", "source": "sim",
             **totals(cov=cov, prov=prov), "share_energy_pct": 100.0, "share_cost_pct": 100.0}]
    r.meta = {"devices": devs, "skipped": [{"device": "sim_pump_p101", "name": "Pompa P-101", "reason": "no_energy_measurement"}]
              if device == "all" else [], "sources": ["sim"], "source_table": "energy_daily", "computed_until": None,
              "day_types": {"workday": 1}, "day_type": "workday"}
    if group_by == "day":
        r.rows = [{"key": f"2026-11-{d:02d}", "day_type": "workday", "energy_kwh": 10.0 + d, "cost_zl": 5.0 + d,
                   "coverage": 1.0, "complete": d not in (1, 25), "price_provisional": False} for d in range(1, 26)]
    if group_by == "state":
        r.rows = [{"key": k, "energy_kwh": 1.5, "cost_zl": 0.5, "minutes": 60, "price_provisional": False}
                  for k in ("run", "idle", "off", "no_data")]
    if compare == "previous":
        r.meta["previous"] = {"period": DAY, "summary": totals(e=1000.0, c=800.0), "source_table": "energy_daily"}
        r.summary["diff_energy_pct"] = 23.4567
        r.summary["diff_cost_pct"] = -1.5
    return r


def no_energy():
    return ToolResult("energy_summary", {"device": "sim_pump_p101", "period": {"kind": "yesterday"}, "group_by": "none",
                                         "compare": "none"}, status="no_energy_measurement",
                      meta={"device": "sim_pump_p101", "name": "Pompa P-101", "source": "sim",
                            "measured": ["bearing_temperature", "flow", "motor_current", "speed", "vibration"]})


def empty_range():
    return ToolResult("energy_summary", {"device": "sim_pasteryzator", "period": {"kind": "today"}, "group_by": "none",
                                         "compare": "none"}, status="empty_range",
                      period={"kind": "today", "from": "2026-12-02T00:00:00+01:00", "to": "2026-12-02T00:00:00+01:00"})


def ranking(measure="energy", unit="kWh"):
    rows = [{"device": d, "name": n, "source": "sim", "value": v, "coverage": 1.0, "price_provisional": False, "rank": i,
             "share_pct": s} for i, (d, n, v, s) in enumerate((("sim_mieszalnik", "Mieszalnik", 3456.789, 40.0),
                                                               ("sim_pasteryzator", "Pasteryzator", 2000.0, 30.0)), 1)]
    return ToolResult("ranking", {"measure": measure, "period": {"kind": "last_n_days", "n": 7}, "top_n": 5}, period=DAY,
                      summary={"measure": measure, "unit": unit, "total": 8641.97, "devices_ranked": 5}, rows=rows,
                      meta={"skipped": [{"device": "sim_pump_p101", "name": "Pompa P-101", "reason": "no_energy_measurement"}],
                            "sources": ["real", "sim"], "source_table": "energy_state_1m", "price_provisional": False})


def idle(device="sim_pakowaczka"):
    row = {"idle_waste_min": 42, "idle_waste_kwh": 0.84, "idle_waste_zl": 0.61, "idle_work_min": 50, "standby_kwh": 1.2,
           "standby_zl": 0.8, "left_on_min": 30, "left_on_kwh": 0.6, "left_on_zl": 0.4, "base_power_w": 80.0,
           "coverage": 1.0, "price_provisional": False}
    return ToolResult("idle_off_hours", {"device": device, "period": {"kind": "yesterday"}}, period=DAY, summary=dict(row),
                      rows=[{"device": device, "name": "Pakowaczka", "source": "sim", **row}],
                      meta={"devices": [], "skipped": [], "sources": ["sim"], "source_table": "energy_state_1m"})


def status_all():
    rows = [{"device": "finder_7m24_1", "name": "Licznik energii Finder 7M.24 nr 1", "kind": "energy_meter", "source": "real",
             "state": "off", "power_w": 7.0, "coverage": 1.0, "last_reading": "2026-12-02T10:17:29+01:00",
             "reading_age_s": 1.0, "stale": False, "open_events": 0, "worst_open_severity": None},
            {"device": "sim_pump_p101", "name": "Pompa P-101", "kind": "pump", "source": "sim", "state": "no_data",
             "vibration_mm_s": None, "last_reading": None, "reading_age_s": None, "stale": True, "open_events": 1,
             "worst_open_severity": "warning"}]
    return ToolResult("device_status", {"device": "all"}, period=NOW_P, rows=rows,
                      summary={"states": {"off": 1, "no_data": 1}, "open_events": 1},
                      meta={"sources": ["real", "sim"], "source_table": "energy_state_1m"})


def state_periods(state=None, status="ok"):
    rows = [{"state": "run", "start": "2026-12-01T06:00:00+01:00", "end": "2026-12-01T13:50:00+01:00", "minutes": 470}]
    summary = {"device": "sim_pasteryzator", "name": "Pasteryzator", "kind": "energy_meter", "source": "sim",
               "minutes": {"run": 470, "idle": 60, "off": 910}, "missing_minutes": 0,
               "first_run_start": "2026-12-01T06:00:00+01:00", "last_run_end": "2026-12-01T21:50:00+01:00",
               "run_intervals": 3, "longest_stop": None}
    if state:
        summary.update({"state_minutes": 470, "state_intervals": 1})
    return ToolResult("state_periods", {"device": "sim_pasteryzator", "period": {"kind": "yesterday"}, "state": state},
                      status=status, period=DAY, rows=rows, summary=summary,
                      meta={"sources": ["sim"], "minutes_in_range": 1440, "source_table": "machine_states()"})


def events(open_only=True, rows=True):
    items = [{"id": 7, "device_id": "sim_pump_p101", "device_name": "Pompa P-101", "category": "machine", "kind": "vibration",
              "severity": "warning", "opened_at": "2026-12-01T08:00:00+01:00", "closed_at": None, "is_open": True,
              "message": "Drgania powyżej progu ostrzeżenia"}] if rows else []
    return ToolResult("events", {"device": None, "period": None, "open_only": open_only, "category": "all",
                                 "min_severity": None}, period=NOW_P, rows=items,
                      summary={"count": len(items), "by_category": {"machine": len(items), "data": 0},
                               "by_severity": {"warning": len(items)} if items else {}, "open": len(items)},
                      meta={"sources": ["sim"], "source_table": "events"})


TRENDS = {
    "ok": {"local_day": "2026-12-01", "status": "ok", "reason": None, "target": 4.5, "days_to_target": 12.34,
           "days_lower": 8.1, "days_upper": 19.7, "upper_open": False, "day_median": 3.1, "eval_minutes": 900, "r2": 0.9,
           "slope_per_day": 0.02, "interval_floor_applied": False, "interval_clamped": False},
    "open": {"local_day": "2026-12-01", "status": "ok", "reason": None, "target": 4.5, "days_to_target": 30.0,
             "days_lower": 20.0, "days_upper": None, "upper_open": True, "day_median": 3.1, "eval_minutes": 900, "r2": 0.7,
             "slope_per_day": 0.01, "interval_floor_applied": False, "interval_clamped": False},
    "target_reached": {"local_day": "2026-12-01", "status": "target_reached", "reason": None, "target": 4.5,
                       "days_to_target": None, "days_lower": None, "days_upper": None, "upper_open": False, "day_median": 4.8,
                       "eval_minutes": 900, "r2": None, "slope_per_day": None, "interval_floor_applied": False,
                       "interval_clamped": False},
}
for reason in ("slope", "too_few_days", "weak_fit"):
    TRENDS[reason] = {**TRENDS["target_reached"], "status": "no_trend", "reason": reason, "day_median": 2.0}


def pump(trend="ok", history=False):
    t = TRENDS.get(trend)
    r = ToolResult("pump_condition", {"device": "sim_pump_p101", "history_days": 7 if history else None}, period=NOW_P,
                   status="ok" if t else "no_trend_data",
                   summary={"level": "warning", "level_kind": "vibration", "open_machine_events": [
                       {"severity": "warning", "kind": "vibration", "opened_at": "2026-12-01T08:00:00+01:00",
                        "message": "Drgania powyżej progu ostrzeżenia"}], "vibration_mm_s": 3.21,
                       "vibration_median_15_mm_s": 3.2, "running_minutes_used": 60, "last_running_minute": None,
                       "bearing_temperature_c": 48.76, "bearing_temperature_median_15_c": 48.5, "running_now": True,
                       "trend": t, "anomaly": {"minute": "2026-12-02T10:16:00+01:00", "score": 0.6, "threshold": 0.5,
                                               "is_outside": True, "scored_minutes": 60, "outside_minutes": 12}},
                   meta={"device": "sim_pump_p101", "name": "Pompa P-101", "sources": ["sim"], "source_table": "trend_daily"})
    if history:
        r.rows = [t or TRENDS["slope"]] * 3
    return r


def measurement(kind="stats", device="finder_7m24_1", metric="voltage", agg="all", group_by="none", status="ok"):
    args = {"device": device, "metric": metric, "period": {"kind": "now" if kind == "now" else "last_n_hours", "n": 24},
            "agg": agg, "group_by": group_by, "compare": "none"}
    if kind == "now":
        args["period"] = {"kind": "now"}
    unit = {"voltage": "V", "bearing_temperature": "°C", "reactive_energy": "varh", "reactive_ratio": ""}.get(metric, "V")
    r = ToolResult("measurement_stats", args, status=status, period=NOW_P if kind == "now" else DAY,
                   meta={"metric": metric, "label": {"voltage": "napięcie", "bearing_temperature": "temperatura łożyska"}.get(
                       metric, metric), "unit": unit, "sources": ["real"], "source_table": "energy_1h"})
    if kind == "now":
        r.rows = [{"device": device, "name": "Licznik Finder", "value": 231.24, "at": "2026-12-02T10:17:20+01:00", "age_s": 10.0}]
        r.summary = r.rows[0]
    elif kind == "band":
        r.summary = {"outside_minutes": 3, "data_minutes": 1440, "minutes_in_range": 1440,
                     "band": {"low": 207.0, "high": 253.0, "nominal": 230}, "source_table": "energy_1m"}
    elif kind == "reactive_energy":
        r.summary = {"sum_pos_varh": 123.45, "sum_neg_varh": 6.7, "samples": 100, "resolution": "minute"}
    elif kind == "reactive_ratio":
        r.summary = {"avg": 0.312, "samples": 100, "resolution": "minute"}
    else:
        r.summary = {"samples": 86400, "avg": 230.123, "min": 221.456, "max": 239.9, "at_min": "2026-12-01T03:12:00+01:00",
                     "at_max": "2026-12-01T22:05:00+01:00", "resolution": "hour", "extremes_from": "samples"}
        if group_by == "day":
            r.rows = [{"key": "2026-12-01", "min": 221.0, "max": 239.0, "samples": 86400, "avg": 230.0}]
    return r


def data_quality(long=False):
    rows = [{"device": "finder_7m24_1", "name": "Licznik Finder", "source": "real", "coverage": 0.972, "meter_error_s": 2400.0,
             "gap_s": 0.0}, {"device": "sim_pump_p101", "name": "Pompa P-101", "source": "sim", "coverage": 1.0,
                             "missing_minutes": 0, "meter_error_s": None, "gap_s": None}]
    breakdown = None if long else {"finder_7m24_1": {"error_codes": [{"code": 161, "samples": 2400}],
                                                     "error_count_increase": 3, "max_data_age_ms": 900, "integral_check": []},
                                   "plc_link": {"bad_samples": 0, "samples": 86400}}
    return ToolResult("data_quality", {"device": "finder_7m24_1", "period": {"kind": "yesterday"}}, period=DAY, rows=rows,
                      summary={"meter_error_s": 2400.0, "gap_s": 0.0, "min_coverage": 0.972, "data_events": [],
                               "data_windows": [{"id": 1, "kind": "maintenance", "description": "Przegląd",
                                                 "start": "2026-12-01T03:00:00+01:00", "end": "2026-12-01T03:40:00+01:00",
                                                 "exclude_from_analytics": True}], "breakdown": breakdown},
                      meta={"sources": ["real", "sim"], "codes_limit_days": 31, "source_table": "energy_daily"})


def csv_report(status="ok"):
    header = ["day", "device_id", "energy_kwh", "cost_zl"]
    rows = [{"day": f"2026-11-{d:02d}", "device_id": "sim_pasteryzator", "energy_kwh": 1.5, "cost_zl": 0.75}
            for d in range(1, 21)] if status == "ok" else []
    return ToolResult("csv_report", {"report": "energy_daily", "device": "all", "period": {"kind": "month", "date": "2026-11"},
                                     "metric": None}, status=status, period=MONTH, rows=rows,
                      summary={"report": "energy_daily", "rows": 150 if rows else 0, "columns": header,
                               "filename": "energy_daily_2026-11-01.csv"},
                      meta={"csv": "day;device_id\n", "sources": ["real", "sim"], "skipped": [], "valid_days": 7})


def forecast(status="ok", month="current"):
    r = ToolResult("energy_forecast", {"device": "all", "month": month}, status=status, period=MONTH,
                   meta={"history": {"from": "2026-11-04", "to": "2026-12-02", "full_days": 28 if status == "ok" else 9},
                         "skipped": [], "sources": ["sim"], "source_table": "energy_daily"})
    if status == "ok":
        r.summary = {"energy_kwh": 5432.1, "energy_low_kwh": 5000.0, "energy_high_kwh": 6000.0, "cost_zl": 3333.33,
                     "cost_low_zl": 3000.0, "cost_high_zl": 3700.0, "measured_kwh": 400.0, "measured_zl": 250.0,
                     "remaining_kwh": 5032.1, "remaining_days_by_type": {"workday": 20}, "price_zl_kwh": 0.6,
                     "price_provisional": True, "day_type_means_kwh": {}, "day_type_counts_history": {},
                     "types_without_history": [], "interval_clamped_types": ["saturday"]}
    return r


def all_results() -> list:
    """Każdy szablon i status – do testu słów zakazanych i do sprawdzenia, że render nie wybucha."""
    out = [energy_summary(), energy_summary(device="all"), energy_summary(group_by="day"), energy_summary(group_by="state"),
           energy_summary(compare="previous"), energy_summary(cov=0.973, prov=True), energy_summary(cov=0.3),
           energy_summary(status="no_data"), no_energy(), empty_range(), ranking(), ranking("idle_cost", "zł"),
           ranking("idle_minutes", "min"), idle(), status_all(), state_periods(), state_periods(state="run"),
           state_periods(status="no_data"), events(), events(open_only=False), events(rows=False),
           measurement("now"), measurement("stats"), measurement("stats", agg="max"), measurement("stats", group_by="day"),
           measurement("band"), measurement("reactive_energy", metric="reactive_energy", agg="sum"),
           measurement("reactive_ratio", metric="reactive_ratio"), measurement("stats", status="no_data"),
           data_quality(), data_quality(long=True), csv_report(), csv_report("no_data"), forecast(),
           forecast(month="next"), forecast("too_few_days")]
    out += [pump(t) for t in (*TRENDS, None)] + [pump("ok", history=True)]
    return out
