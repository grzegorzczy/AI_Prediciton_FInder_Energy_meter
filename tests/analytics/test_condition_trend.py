"""E5-k3: trend do progu (D4, P5, K0-U2, K0-U3, K2R-U2, K2R-U4), zdarzenia trendu, diagnostyka danych (D10, K1R-U3) i język
komunikatów (zasada 8). Funkcje czyste, dane syntetyczne."""
from __future__ import annotations

import math
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from analytics.condition import PumpMinute, evaluation_minutes
from analytics.config import load_config
from analytics.events import MeterDay, Track, track_idle_waste, track_meter, track_plc, track_trend
from analytics.trend import DayMedian, daily_medians, fit_trend, trend_level
from dbtools import REPO

PUMP = "sim_pump_p101"
TZ = ZoneInfo("Europe/Warsaw")
D0 = date(2026, 9, 7)                     # poniedziałek
M = timedelta(minutes=1)


@pytest.fixture(scope="module")
def full():
    return load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")


@pytest.fixture(scope="module")
def cfg(full):
    return full.condition[PUMP]


def series(f, n, start=D0, sundays=False, minutes=900):
    """Doby pracy (bez niedziel) z medianą f(nr doby kalendarzowej)."""
    out = {}
    for i in range(n):
        d = start + timedelta(days=i)
        if d.weekday() == 6 and not sundays:
            continue
        out[d] = DayMedian(d, f(i), minutes)
    return out


def end_of(d):
    return datetime(d.year, d.month, d.day, tzinfo=TZ).astimezone(timezone.utc) + timedelta(days=1)


# --- brak trendu (kryterium, punkt 3) ---------------------------------------------------------------------------------------

def test_flat_data_gives_no_trend_slope_without_days(cfg):
    days = series(lambda i: 1.5 * (1 - 0.0005 * i), 20)
    r = fit_trend(days, D0 + timedelta(days=19), 4.5, cfg.trend)
    assert (r.status, r.reason) == ("no_trend", "slope")
    assert r.days_to_target is None and r.days_lower is None and r.days_upper is None


def test_six_work_days_is_too_few(cfg):
    days = series(lambda i: 1.1 * math.exp(0.02 * i), 7)               # 7 dób kalendarzowych z niedzielą = 6 dób pracy
    r = fit_trend(days, D0 + timedelta(days=6), 4.5, cfg.trend)
    assert (r.status, r.reason, r.window_days) == ("no_trend", "too_few_days", 6) and r.days_to_target is None


def test_short_days_are_not_work_days(cfg):
    days = series(lambda i: 1.1 * math.exp(0.02 * i), 20, minutes=59)    # < min_eval_minutes
    assert fit_trend(days, D0 + timedelta(days=19), 4.5, cfg.trend).reason == "too_few_days"


def test_noise_without_trend_is_a_weak_fit(cfg):
    days = series(lambda i: 2.0 * math.exp(0.002 * i + (0.08 if i % 2 else -0.08)), 20)
    r = fit_trend(days, D0 + timedelta(days=19), 4.5, cfg.trend)
    assert (r.status, r.reason) == ("no_trend", "weak_fit") and r.slope_per_day > 0 and r.r2 < cfg.trend.min_r2
    assert r.days_to_target is None


def test_target_already_reached(cfg):
    days = series(lambda i: 1.1 * math.exp(0.02 * i), 80)
    asof = D0 + timedelta(days=78)
    r = fit_trend(days, asof, 4.5, cfg.trend)
    assert days[asof].median >= 4.5 and r.status == "target_reached" and r.days_to_target is None


# --- trend wykładniczy (kryterium, punkt 3) ---------------------------------------------------------------------------------

GROWTH = 0.0185
TRUE_CROSS = math.log(4.5 / 1.1) / GROWTH                              # ok. 76,1 doby od D0


def noisy(seed=0):
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 0.01, 120)
    return series(lambda i: 1.1 * math.exp(GROWTH * i + noise[i]), 120)


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_exponential_curve_interval_contains_the_true_crossing_and_alarm_comes_first(cfg, seed):
    """Krzywa wykładnicza z szumem 1 %: prawdziwa liczba dni do przekroczenia w przedziale w ≥ 90 % dób (przedział 80 % z
    bootstrapu reszt, poszerzony do minimum P5); Ostrzeżenie przed Alarmem, Alarm co najmniej 10 dni przed przekroczeniem,
    a jego prognoza najwyżej 2 doby od prawdy
    (szum 1 % na medianie doby). Wynik zawsze w przedziale (CHECK trend_daily_interval)."""
    days = noisy(seed)
    first_warn = first_alarm = None
    inside = total = 0
    for i in range(14, int(TRUE_CROSS)):
        r = fit_trend(days, D0 + timedelta(days=i), 4.5, cfg.trend)
        if r.status != "ok":
            continue
        assert r.days_lower <= r.days_to_target <= r.days_upper and r.days_lower >= 0
        left = TRUE_CROSS - i
        total += 1
        inside += r.days_lower <= left <= r.days_upper
        lvl = trend_level(r, cfg.trend)
        if lvl == "warning" and first_warn is None:
            first_warn = i
        if lvl == "alarm" and first_alarm is None:
            first_alarm = (i, r)
    assert total >= 55 and inside / total >= 0.9
    assert first_warn is not None and first_alarm is not None and first_warn < first_alarm[0]
    i, r = first_alarm
    assert TRUE_CROSS - i >= 10                                        # Alarm (dolna ≤ 14) wyprzedza przekroczenie
    assert abs(r.days_to_target - (TRUE_CROSS - i)) <= 2.0


def test_interval_floor_on_clean_data(cfg):
    """P5: czysta krzywa – bootstrap daje ±0,0; przedział poszerzony do ± max(10 %, 1 doba) z flagą."""
    days = series(lambda i: 1.1 * math.exp(GROWTH * i), 60)
    r = fit_trend(days, D0 + timedelta(days=59), 4.5, cfg.trend)
    assert r.status == "ok" and r.interval_floor_applied
    half = max(0.1 * r.days_to_target, 1.0)
    assert r.days_lower == pytest.approx(r.days_to_target - half) and r.days_upper == pytest.approx(r.days_to_target + half)
    assert r.days_to_target == pytest.approx(TRUE_CROSS - 59, abs=0.01)


def test_lower_bound_is_never_negative_near_the_target(cfg):
    """K2R-U2: szacunek < 1 doby – przedział minimalny ± 1 doba przycięty do 0."""
    days = series(lambda i: 1.1 * math.exp(GROWTH * i), 77, sundays=True)
    asof = max(d for d in days if days[d].median < 4.5)
    r = fit_trend(days, asof, 4.5, cfg.trend)
    assert r.status == "ok" and r.days_to_target < 1.0 and r.days_lower == 0.0 <= r.days_to_target <= r.days_upper


def test_interval_is_closed_around_the_fit_and_flagged(cfg, monkeypatch):
    """K2R-U4: percentyle bootstrapu bez wyniku dopasowania – przedział domknięty do wyniku, flaga `interval_clamped`."""
    import analytics.trend as trend
    monkeypatch.setattr(trend, "_quantile", lambda values, q: 1000.0 + q)    # oba percentyle daleko powyżej wyniku
    r = fit_trend(noisy(), D0 + timedelta(days=50), 4.5, cfg.trend)
    assert r.status == "ok" and r.interval_clamped and r.days_lower <= r.days_to_target <= r.days_upper


def test_open_upper_bound_when_some_resamples_have_no_growth(cfg):
    days = series(lambda i: 1.5 * math.exp(0.002 * i + (0.03 if i % 2 else -0.03)), 20)
    r = fit_trend(days, D0 + timedelta(days=19), 4.5, replace(cfg.trend, min_r2=0.01, interval=0.9))
    assert r.status == "ok" and r.days_upper == math.inf and math.isfinite(r.days_lower)


def test_trend_is_deterministic(cfg):
    a = fit_trend(noisy(), D0 + timedelta(days=60), 4.5, cfg.trend)
    b = fit_trend(noisy(), D0 + timedelta(days=60), 4.5, cfg.trend)
    assert a == b


def test_daily_medians_from_evaluation_minutes_use_the_local_day(cfg):
    start = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
    mins = [PumpMinute(start + i * M, 60, 60, {"vibration": 1.0 + (i % 3), "bearing_temperature": 55.0, "motor_current": 20.0,
                                               "flow": 40.0, "speed": 2950.0}) for i in range(120)]
    med = daily_medians(evaluation_minutes(mins, cfg), TZ)
    assert list(med) == [date(2026, 12, 1)] and med[date(2026, 12, 1)].minutes == 90
    assert med[date(2026, 12, 1)].median == 2.0


# --- zdarzenie trendu (D6, K0-U2) -------------------------------------------------------------------------------------------

def results(cfg, days, first, last):
    out = []
    for i in range(first, last + 1):
        d = D0 + timedelta(days=i)
        out.append((fit_trend(days, d, 4.5, cfg.trend), end_of(d)))
    return out


def test_trend_event_warns_escalates_to_alarm_in_one_row_and_closes_on_threshold(cfg):
    days = noisy()
    rs = results(cfg, days, 14, 70)
    track = track_trend(Track(), rs, cfg)
    e = track.open
    assert e.kind == "trend" and e.category == "machine" and e.severity == "alarm"
    assert [t["severity"] for t in e.details["transitions"]] == ["warning", "alarm"]
    assert e.threshold == 14 and e.unit == "d"
    assert "szacowana liczba dni (kalendarzowych) do przekroczenia progu 4,5 mm/s" in e.message
    crit_at = end_of(D0 + timedelta(days=75)) - timedelta(hours=10)
    track = track_trend(track, results(cfg, days, 71, 76), cfg, vibration_critical_at=crit_at)
    assert track.open is None and e.closed_at == crit_at and e.details["close_reason"] == "threshold_exceeded"
    track = track_trend(track, results(cfg, days, 77, 80), cfg, vibration_critical_at=crit_at)
    assert track.open is None                                           # po przekroczeniu – bez nowego zdarzenia trendu


def test_trend_event_closes_after_two_clear_days_not_one(cfg):
    days = noisy()
    track = track_trend(Track(), results(cfg, days, 14, 50), cfg)
    e = track.open
    assert e is not None
    flat = dict(days)
    for i in range(51, 70):                                             # zużycie „staje” – brak trendu
        d = D0 + timedelta(days=i)
        if d in flat:
            flat[d] = DayMedian(d, flat[D0 + timedelta(days=50)].median * (1 - 0.001 * (i - 50)), 900)
    rs = [r for r in results(cfg, flat, 51, 69) if r[0].status == "no_trend"]
    track = track_trend(track, rs[:1], cfg)
    assert track.open is e and track.streak == 1
    track = track_trend(track, rs[1:2], cfg)
    assert track.open is None and e.details["close_reason"] == "no_trend" and e.closed_at == rs[0][1]


def test_trend_event_is_idempotent(cfg):
    rs = results(cfg, noisy(), 14, 60)
    track = track_trend(Track(), rs, cfg)
    e = track.open
    track = track_trend(track, rs, cfg)
    assert track.open is e and track.changed == []


# --- diagnostyka danych (D10, K1R-U3) – kategoria `data` --------------------------------------------------------------------

T = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)


def statuses(*parts):
    out, t = [], T
    for status, n in parts:
        for _ in range(n):
            out.append((t, status))
            t += M
    return out


def test_plc_without_data_for_5_minutes_is_a_data_event_with_cause(full):
    diag = full.site.data_diagnostics
    track = track_plc(Track(), statuses(("ok", 10), ("no_rows", 4), ("ok", 10)), "plc-01", diag)
    assert track.open is None and track.changed == []
    track = track_plc(Track(), statuses(("ok", 10), ("no_rows", 5), ("link_status", 3)), "plc-01", diag)
    e = track.open
    assert e.category == "data" and e.kind == "plc_offline" and e.opened_at == T + 10 * M
    assert e.details["cause"] == "no_rows" and e.details["causes"] == ["link_status", "no_rows"]
    assert "brak danych z plc > 5 min" in e.message.lower() and "collector, broker albo ingest" in e.message
    assert "nie działa" not in e.message
    track = track_plc(track, [(T + (18 + i) * M, "ok") for i in range(5)], "plc-01", diag)
    assert track.open is None and e.closed_at == T + 18 * M and e.details["close_reason"] == "data_back"


def test_plc_link_status_cause(full):
    track = track_plc(Track(), statuses(("link_status", 6)), "plc-01", full.site.data_diagnostics)
    assert track.open.details["cause"] == "link_status" and "link_status" in track.open.message


def test_meter_errors_above_one_percent_of_the_day(full):
    diag = full.site.data_diagnostics
    def day(d, err, complete=True):
        s = datetime(2026, 11, d, tzinfo=TZ).astimezone(timezone.utc)
        return MeterDay(date(2026, 11, d), err, 86400.0, s, s + timedelta(days=1), complete)
    track = track_meter(Track(), [day(28, 800.0)], "finder_e1", diag)
    assert track.open is None
    track = track_meter(track, [day(29, 900.0, complete=False)], "finder_e1", diag)
    e = track.open
    assert e.category == "data" and e.kind == "meter_errors" and e.value_worst == pytest.approx(900 / 86400)
    assert "stan toru danych, nie maszyny" in e.message
    track = track_meter(track, [day(29, 1200.0), day(30, 100.0)], "finder_e1", diag)
    assert track.open is None and e.value_worst == pytest.approx(1200 / 86400)
    assert e.closed_at == day(30, 0).day_start and e.details["close_reason"] == "day_within_limit"


def test_idle_waste_over_30_minutes_is_information(full):
    diag = full.site.data_diagnostics
    mins = [(T + i * M, True) for i in range(29)] + [(T + 29 * M, False)]
    assert track_idle_waste(Track(), mins, "finder_e1", diag).open is None
    mins = [(T + i * M, True) for i in range(31)] + [(T + 31 * M, None)] + [(T + (32 + i) * M, True) for i in range(5)]
    track = track_idle_waste(Track(), mins, "finder_e1", diag)
    e = track.open
    assert e.category == "data" and e.kind == "idle_waste" and e.severity == "info" and e.opened_at == T
    assert e.details["minutes"] == 36
    track = track_idle_waste(track, [(T + 40 * M, False)], "finder_e1", diag)
    assert track.open is None and e.closed_at == T + 40 * M


# --- język (zasada 8, kryterium punkt 10) -----------------------------------------------------------------------------------

def test_engine_sources_never_say_failure_prediction():
    src = REPO / "services" / "analytics" / "src" / "analytics"
    for name in ("condition.py", "trend.py", "anomaly.py", "events.py"):
        for line in (src / name).read_text(encoding="utf-8").lower().splitlines():
            if "awari" in line:                                       # tylko w zaprzeczeniu, np. nie „przewidywanie awarii”
                assert "nie " in line or "żadnego" in line, (name, line)
    events = (src / "events.py").read_text(encoding="utf-8")
    assert "szacowana liczba dni (kalendarzowych) do przekroczenia progu" in events
    assert "odchylenie od stanu zdrowego" in events


# --- poprawki po review k3 ----------------------------------------------------------------------------------------------------

def test_trend_event_closes_by_hysteresis_when_both_bounds_move_away(cfg):
    """K0-U2: dolna > 15,5 i górna > 33 przez 2 kolejne doby – zamknięcie `below_hysteresis` (od pierwszej z nich)."""
    from analytics.trend import TrendResult
    def r(i, days, lo, hi):
        return (TrendResult(D0 + timedelta(days=i), 4.5, 3.0, 900, "ok", days_to_target=days, days_lower=lo, days_upper=hi),
                end_of(D0 + timedelta(days=i)))
    track = track_trend(Track(), [r(0, 12.0, 11.0, 13.0)], cfg)
    e = track.open
    track = track_trend(track, [r(1, 20.0, 16.0, 34.0), r(2, 14.5, 13.0, 16.0), r(3, 20.0, 16.0, 34.0)], cfg)
    assert track.open is e and track.streak == 1                         # doba 2 przerwała ciąg
    track = track_trend(track, [r(4, 21.0, 17.0, 35.0)], cfg)
    assert track.open is None and e.details["close_reason"] == "below_hysteresis" and e.closed_at == end_of(D0 + timedelta(days=3))


def test_target_reached_closes_the_trend_event_without_a_vibration_event(cfg):
    from analytics.trend import TrendResult
    ok = TrendResult(D0, 4.5, 4.3, 900, "ok", days_to_target=2.0, days_lower=1.0, days_upper=3.0)
    reached = TrendResult(D0 + timedelta(days=1), 4.5, 4.6, 900, "target_reached")
    track = track_trend(Track(), [(ok, end_of(D0)), (reached, end_of(D0 + timedelta(days=1)))], cfg)
    assert track.open is None and track.changed[0].details["close_reason"] == "threshold_exceeded"


def test_event_details_are_valid_json_also_for_an_open_upper_bound(cfg):
    """W1 review k3: jsonb nie przyjmuje Infinity – górna granica otwarta jako null z flagą; komunikat bez „∞”."""
    import json
    from analytics.trend import TrendResult
    a = TrendResult(D0, 4.5, 3.0, 900, "ok", days_to_target=10.0, days_lower=9.0, days_upper=12.0)
    b = TrendResult(D0 + timedelta(days=1), 4.5, 3.0, 900, "ok", days_to_target=11.0, days_lower=8.0, days_upper=math.inf)
    track = track_trend(Track(), [(a, end_of(D0)), (b, end_of(D0 + timedelta(days=1)))], cfg)
    e = track.open
    json.dumps(e.details, allow_nan=False)
    assert e.details["latest"]["days_upper"] is None and e.details["latest"]["upper_open"] is True
    assert "przedział otwarty z góry" in e.message and "∞" not in e.message


def test_every_event_message_uses_the_approved_language(cfg, full):
    """Zasada 8 na komunikatach wszystkich rodzajów zdarzeń: bez „awari”, bez „przewidywan”; trend i IF – właściwe nazwy."""
    from analytics.events import model_unavailable_event
    msgs = [e.message for _, e in [(None, x) for x in track_trend(Track(), results(cfg, noisy(), 14, 70), cfg).changed]]
    diag = full.site.data_diagnostics
    msgs += [track_plc(Track(), statuses(("no_rows", 6)), "plc-01", diag).open.message,
             track_plc(Track(), statuses(("link_status", 6)), "plc-01", diag).open.message,
             track_idle_waste(Track(), [(T + i * M, True) for i in range(31)], "m", diag).open.message,
             model_unavailable_event("p", T, 10, 100, 0.9, "v").message]
    s = datetime(2026, 11, 28, tzinfo=TZ).astimezone(timezone.utc)
    msgs.append(track_meter(Track(), [MeterDay(date(2026, 11, 28), 2000.0, 86400.0, s, s + timedelta(days=1), True)], "m",
                            diag).open.message)
    for m in msgs:
        assert "awari" not in m.lower() and "przewidywan" not in m.lower() and "prognoz" not in m.lower(), m
    assert any("szacowana liczba dni (kalendarzowych) do przekroczenia progu" in m for m in msgs)


# --- wymiana łożyska (D12 [b], E5-k7a) --------------------------------------------------------------------------------------

def test_trend_after_bearing_replacement_uses_only_days_of_the_new_bearing(cfg):
    """Doby starego łożyska (rosnące do ok. 4 mm/s) nie wchodzą do okna po wymianie: najpierw „za mało dób”, po 7 dobach
    pracy nowego łożyska – dopasowanie tylko z nich (płaskie 1,1 mm/s = brak trendu, nie mieszanka starego i nowego)."""
    old = series(lambda i: 1.1 * math.exp(0.03 * i), 44)                         # stare łożysko: 1,1 → ok. 4 mm/s
    since = D0 + timedelta(days=44)
    new = series(lambda i: 1.1 * (1 + (0.004 if i % 2 else -0.004)), 14, start=since)
    days = {**old, **new}
    early = fit_trend(days, since + timedelta(days=3), 4.5, cfg.trend, since)
    assert (early.status, early.reason, early.window_from) == ("no_trend", "too_few_days", since)
    assert early.window_days == sum(1 for d in new if d <= since + timedelta(days=3))
    mixed = fit_trend(days, since + timedelta(days=3), 4.5, cfg.trend)            # bez `since` okno łapie stare doby
    assert mixed.window_from < since
    later = fit_trend(days, since + timedelta(days=13), 4.5, cfg.trend, since)
    assert later.window_from >= since and later.status == "no_trend" and later.reason in ("slope", "weak_fit")
    assert later.days_to_target is None
