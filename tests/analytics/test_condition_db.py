"""E5-k4: ocena stanu w usłudze na bazie aip-test (migracje do 019, konto app_analytics, prawdziwy widok pump_1m_calc).

Dane syntetyczne: pompa pracuje codziennie 6:00–22:00 lokalnie, jedna próbka na minutę i metrykę (jak historia symulatora);
okno nauki IF skrócone do 7 dób od początku danych (config testu, nie produkcji)."""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from analytics.condition_service import ConditionRunner, loop_pass, replay
from analytics.condition_store import ConditionStore, ReplayRefused
from analytics.config import load_config
from dbtools import REPO, seed_devices

TZ = ZoneInfo("Europe/Warsaw")
PUMP = "sim_pump_p101"
D0 = date(2026, 9, 7)                                  # poniedziałek – pierwsza doba danych
M = timedelta(minutes=1)


def start_of(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=TZ).astimezone(timezone.utc)


@pytest.fixture(scope="module")
def base_cfg():
    return load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")


def make_cfg(base_cfg, train_from=D0, train_days=7):
    c = base_cfg.condition[PUMP]
    c = replace(c, anomaly=replace(c.anomaly, train_from=train_from, train_days=train_days))
    return replace(base_cfg, condition={PUMP: c})


@pytest.fixture
def cstore(pg, migrated_db, role_passwords):
    s = ConditionStore({"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
                        "password": role_passwords["app_analytics"]})
    yield s
    s.close()


def seed(admin):
    seed_devices(admin)
    admin.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES "
                  "(%s, 'Pompa', 'zaklad1', 'linia2', 'pump', 'sim', '{}')", (PUMP,))


def fill_pump(admin, first: date, days: int, vib_sql: str = "1.1 + 0.02 * sin(g / 7.0)", temp_sql: str = "55 + 0.3 * sin(g / 11.0)",
              skip: tuple[int, int] | None = None, current_sql: str = "20 + 0.2 * sin(g / 13.0)") -> None:
    """Minuty [first, first + days); praca 6:00–22:00 lokalnie; g = numer minuty; `skip` – minuty bez żadnych wierszy (luka)."""
    start = start_of(first)
    n = int((start_of(first + timedelta(days=days)) - start) / M)
    where = f"NOT (g BETWEEN {skip[0]} AND {skip[1]})" if skip else "TRUE"
    admin.execute("SELECT setseed(0.42)")
    for metric, expr, unit in (("speed", "CASE WHEN run THEN 2950 + 3 * sin(g / 5.0) ELSE 0 END", "rpm"),
                               ("vibration_rms", f"CASE WHEN run THEN {vib_sql} ELSE 0.1 END", "mm/s"),
                               ("bearing_temperature", f"CASE WHEN run THEN {temp_sql} ELSE 30 END", "°C"),
                               ("motor_current", f"CASE WHEN run THEN {current_sql} ELSE 0 END", "A"),
                               ("flow", "CASE WHEN run THEN 40 + 0.4 * sin(g / 17.0) ELSE 0 END", "m3/h")):
        admin.execute(
            "INSERT INTO measurements (time, device_id, metric, value, unit, source) "
            f"SELECT t, %s, %s, ({expr})::float8, %s, 'sim' FROM "
            "(SELECT g, %s::timestamptz + g * interval '1 minute' AS t FROM generate_series(0, %s - 1) g) x, "
            "LATERAL (SELECT ((t AT TIME ZONE 'Europe/Warsaw')::time >= '06:00' "
            "                 AND (t AT TIME ZONE 'Europe/Warsaw')::time < '22:00') AS run) r "
            f"WHERE {where}", (PUMP, metric, unit, start, n))


def snapshot(admin):
    """Wszystko, co zapisuje ocena stanu (bez pochodzenia i chwili obliczenia): wyniki IF, trend, zdarzenia z `details`
    (bez `details.last` – zależy od granic porcji), stan śledzenia."""
    scores = admin.execute("SELECT bucket, round(score::numeric, 9), is_outside FROM anomaly_scores ORDER BY bucket").fetchall()
    trend = admin.execute("SELECT local_day, status, reason, round(days_to_target::numeric, 6), round(days_lower::numeric, 6), "
                          "round(days_upper::numeric, 6), interval_floor_applied, interval_clamped FROM trend_daily "
                          "ORDER BY local_day").fetchall()
    events = admin.execute("SELECT kind, severity, opened_at, updated_at, closed_at, round(value_worst::numeric, 9), message, "
                           "details - 'last' FROM events ORDER BY kind, opened_at").fetchall()
    state = admin.execute("SELECT device_id, tracker, last, streak, streak_since, note FROM condition_state "
                          "ORDER BY device_id, tracker").fetchall()
    return scores, trend, events, state


def clear(admin):
    admin.execute("DELETE FROM anomaly_scores; DELETE FROM trend_daily; DELETE FROM events; DELETE FROM condition_state")


# zużycie: drgania rosną 8 %/dobę (Ostrzeżenie ok. doby 6, trend do 4,5 mm/s – Alarm), doba 8: temperatura i prąd odchodzą od
# stanu zdrowego razem z drganiami (IF – Informacja); szum z setseed (powtarzalny)
WEAR = dict(vib_sql="1.1 * exp(0.08 * g / 1440.0) * (1 + 0.01 * (random() - 0.5))",
            temp_sql="CASE WHEN g BETWEEN 8 * 1440 AND 8 * 1440 + 1000 THEN 63 ELSE 55 END + 0.6 * (random() - 0.5)",
            current_sql="CASE WHEN g BETWEEN 8 * 1440 AND 8 * 1440 + 1000 THEN 23 ELSE 20 END + 0.4 * (random() - 0.5)")


# --- przebieg ciągły = porcje (W4 review k3, K3R-U4 uwaga końcowa, W4 review k4) --------------------------------------------

def test_catch_up_in_one_pass_equals_many_small_passes(admin, cstore, base_cfg):
    """Ten sam zapis (wyniki IF, trend, zdarzenia z details, stan): jeden przebieg nadrabiający historię i przebiegi co 97 min
    (przecinają pracę, doby, okno mediany i ciągi IF). Scenariusz otwiera zdarzenia drgań, trendu i IF."""
    cfg = make_cfg(base_cfg)
    seed(admin)
    fill_pump(admin, D0, 10, **WEAR)
    end = start_of(D0 + timedelta(days=10)) + 5 * M
    stats = ConditionRunner(cstore, cfg).run(end)
    assert not stats.failed and stats.days == 10
    one = snapshot(admin)
    scores, trend, events, state = one
    assert len(trend) == 10 and len(scores) > 5000
    kinds = {e[0] for e in events}
    assert {"vibration", "trend", "anomaly"} <= kinds, kinds
    assert admin.execute("SELECT DISTINCT source FROM anomaly_scores").fetchall() == [("replay",)]   # nadrabianie historii
    clear(admin)
    runner = ConditionRunner(cstore, cfg)
    # porcje od końca okna nauki IF (D0+7): wcześniej okno trwa i modelu nie ma (K7-U3, przegląd k7a W1) – wtedy pierwsza porcja
    # nadrabia doby 0–6 jednym przebiegiem, kolejne co 97 min (praca, doby, okno mediany, ciągi IF)
    t = start_of(D0 + timedelta(days=7)) + 97 * M
    while t < end:
        runner.run(t)
        t += 97 * M
    runner.run(end)
    assert snapshot(admin) == one


def test_restart_does_not_duplicate_or_double_count(admin, cstore, base_cfg):
    """W5 review k3, W4 review k4: nowy proces (model uczony od nowa) kontynuuje z późniejszym „teraz” – wynik taki sam jak
    jeden przebieg do tej chwili; ponowny start bez nowych minut niczego nie zmienia."""
    cfg = make_cfg(base_cfg)
    seed(admin)
    fill_pump(admin, D0, 10, **WEAR)
    t1 = start_of(D0 + timedelta(days=8)) + 13 * 60 * M + 7 * M       # doba 8, 13:07 – w trakcie pracy i ciągu IF
    t2 = start_of(D0 + timedelta(days=10)) + 5 * M
    ConditionRunner(cstore, cfg).run(t1)
    ConditionRunner(cstore, cfg).run(t2)
    restarted = snapshot(admin)
    stats = ConditionRunner(cstore, cfg).run(t2)
    assert stats.minutes == 0 and stats.events == 0 and snapshot(admin) == restarted
    clear(admin)
    ConditionRunner(cstore, cfg).run(t2)
    assert snapshot(admin) == restarted
    assert admin.execute("SELECT count(*) FROM anomaly_models").fetchone()[0] == 1


def test_trend_rows_for_every_day_pass_the_schema(admin, cstore, base_cfg):
    cfg = make_cfg(base_cfg)
    seed(admin)
    fill_pump(admin, D0, 12, vib_sql="1.1 * exp(0.03 * g / 1440.0) * (1 + 0.01 * sin(g / 7.0))")
    ConditionRunner(cstore, cfg).run(start_of(D0 + timedelta(days=12)) + 5 * M)
    rows = admin.execute("SELECT local_day, status, reason, day_median IS NOT NULL, days_lower FROM trend_daily "
                         "ORDER BY local_day").fetchall()
    assert [r[0] for r in rows] == [D0 + timedelta(days=i) for i in range(12)]
    assert [r[1] for r in rows[:6]] == ["no_trend"] * 6 and all(r[2] == "too_few_days" for r in rows[:6])
    assert all(r[1] == "ok" and r[4] >= 0 for r in rows[6:])
    ev = admin.execute("SELECT kind, details FROM events WHERE kind = 'trend'").fetchall()
    for _, d in ev:
        json.dumps(d, allow_nan=False)
        assert d["local_day"] == d["latest"]["local_day"]              # K3R-U4


# --- przebieg wsteczny (K2R-U1) ---------------------------------------------------------------------------------------------

def live_then(admin, cstore, cfg, days=9, seeded=False):
    if not seeded:
        seed(admin)
    fill_pump(admin, D0, days, vib_sql="CASE WHEN g < 7 * 1440 THEN 1.1 + 0.02 * sin(g / 7.0) ELSE 2.0 + 0.02 * sin(g / 7.0) END")
    end = start_of(D0 + timedelta(days=days)) - 3 * 60 * M
    ConditionRunner(cstore, cfg).run(end)                             # ostatnia godzina – live
    return end


def test_replay_refuses_live_rows_without_the_flag_and_takes_over(admin, cstore, base_cfg):
    cfg = make_cfg(base_cfg)
    end = live_then(admin, cstore, cfg)
    live = admin.execute("SELECT count(*) FROM anomaly_scores WHERE source = 'live'").fetchone()[0]
    assert live > 0
    with pytest.raises(ReplayRefused, match="overwrite-live"):
        replay(cstore, cfg, start_of(D0), end, overwrite_live=False)
    assert admin.execute("SELECT count(*) FROM anomaly_scores WHERE source = 'live'").fetchone()[0] == live   # nic nie usunięto
    counts, stats = replay(cstore, cfg, start_of(D0), end, overwrite_live=True)
    assert counts["live"] >= live and not stats.failed
    assert admin.execute("SELECT DISTINCT source FROM anomaly_scores").fetchall() == [("replay",)]
    opened = admin.execute("SELECT id, source FROM events WHERE kind = 'vibration' AND closed_at IS NULL").fetchall()
    assert len(opened) == 1 and opened[0][1] == "replay"
    # przejęcie: pętla aktualizuje zdarzenie otwarte przez replay, bez drugiego wiersza; source zostaje replay
    loop_pass(ConditionRunner(cstore, cfg), end + 60 * M)
    after = admin.execute("SELECT id, source, updated_at FROM events WHERE kind = 'vibration'").fetchall()
    assert [(i, s) for i, s, _ in after] == opened
    assert admin.execute("SELECT count(*) FROM anomaly_scores WHERE source = 'live'").fetchone()[0] > 0


def test_interrupted_replay_does_not_make_the_loop_recount_history(admin, cstore, base_cfg):
    """B1 review k4: przebieg wsteczny przerwany zaraz po usunięciu zakresu – pętla liczy od --from, nie od początku historii;
    zamknięte zdarzenie sprzed --from zostaje jedno."""
    cfg = make_cfg(base_cfg)
    seed(admin)
    vib = "CASE WHEN g BETWEEN 7 * 1440 AND 7 * 1440 + 1000 THEN 2.2 ELSE 1.1 END + 0.02 * sin(g / 7.0)"
    fill_pump(admin, D0, 10, vib_sql=vib)
    end = start_of(D0 + timedelta(days=10)) + 5 * M
    ConditionRunner(cstore, cfg).run(end)
    before = admin.execute("SELECT id, opened_at, closed_at FROM events WHERE kind = 'vibration'").fetchall()
    assert len(before) == 1 and before[0][2] is not None
    scores_before = admin.execute("SELECT count(*) FROM anomaly_scores WHERE bucket < %s",
                                  (start_of(D0 + timedelta(days=9)),)).fetchone()[0]
    from analytics.engine import Stopped
    with pytest.raises(Stopped):
        replay(cstore, cfg, start_of(D0 + timedelta(days=9)), end, overwrite_live=True, progress=lambda: False)
    ConditionRunner(cstore, cfg).run(end + 10 * M)
    assert admin.execute("SELECT id, opened_at, closed_at FROM events WHERE kind = 'vibration'").fetchall() == before
    assert admin.execute("SELECT count(*) FROM anomaly_scores WHERE bucket < %s",
                         (start_of(D0 + timedelta(days=9)),)).fetchone()[0] == scores_before
    assert admin.execute("SELECT kind, opened_at, count(*) FROM events GROUP BY 1, 2 HAVING count(*) > 1").fetchall() == []


def test_daily_events_belong_to_the_day_they_were_computed_for(admin, cstore, base_cfg):
    """W2 review k4: zdarzenie trendu z doby D−1 jest otwarte o 00:00 doby D – przebieg wsteczny od D go nie kasuje po cichu:
    jest sprzed zakresu i trwa w chwili --from, więc przebieg odmawia; zdarzenie z doby D – w zakresie (usuwane)."""
    cfg = make_cfg(base_cfg)
    seed(admin)
    day = D0 + timedelta(days=5)
    at = start_of(day)
    def trend_event(opened_day):
        admin.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, closed_at, message, details, "
                      "source, config_version) VALUES (%s, 'machine', 'trend', 'warning', %s, %s, %s, 'x', %s, 'replay', 't')",
                      (PUMP, at, at + 60 * M, at + 60 * M, json.dumps({"opened_day": opened_day.isoformat()})))
    trend_event(day - timedelta(days=1))
    with pytest.raises(ReplayRefused, match="trwa w chwili --from"):
        replay(cstore, cfg, at, at + 2 * 24 * 60 * M, overwrite_live=True)
    admin.execute("DELETE FROM events")
    trend_event(day)
    counts, _ = replay(cstore, cfg, at, at + 10 * M, overwrite_live=True)
    assert counts["events"] == 1 and admin.execute("SELECT count(*) FROM events").fetchone()[0] == 0


def test_replay_always_refuses_acknowledged_events_and_events_crossing_the_start(admin, cstore, base_cfg):
    cfg = make_cfg(base_cfg)
    end = live_then(admin, cstore, cfg)
    opened = admin.execute("SELECT opened_at FROM events WHERE kind = 'vibration'").fetchone()[0]
    with pytest.raises(ReplayRefused, match="trwa w chwili --from"):
        replay(cstore, cfg, opened + 60 * M, end, overwrite_live=True)
    admin.execute("UPDATE events SET acknowledged_at = now() WHERE kind = 'vibration'")
    with pytest.raises(ReplayRefused, match="potwierdzone"):
        replay(cstore, cfg, start_of(D0), end, overwrite_live=True)
    assert admin.execute("SELECT count(*) FROM events WHERE acknowledged_at IS NOT NULL").fetchone()[0] == 1


def test_loop_skips_condition_while_replay_holds_the_lock(admin, cstore, base_cfg, pg, migrated_db, role_passwords):
    cfg = make_cfg(base_cfg)
    seed(admin)
    other = ConditionStore({"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
                            "password": role_passwords["app_analytics"]})
    try:
        assert other.try_lock()
        assert loop_pass(ConditionRunner(cstore, cfg), start_of(D0 + timedelta(days=1))) is None
    finally:
        other.unlock()
        other.close()


# --- brak danych do nauki (K0-U4) i diagnostyka (D10) -----------------------------------------------------------------------

def test_missing_training_window_is_a_data_event_once_and_thresholds_still_work(admin, cstore, base_cfg):
    cfg = make_cfg(base_cfg, train_from=D0 - timedelta(days=30))          # okno nauki przed danymi (jak po retencji)
    seed(admin)
    fill_pump(admin, D0, 2, vib_sql="2.0")
    end = start_of(D0 + timedelta(days=2))
    ConditionRunner(cstore, cfg).run(end)
    ConditionRunner(cstore, cfg).run(end + 10 * M)                      # drugi start – bez drugiego zdarzenia
    rows = admin.execute("SELECT category, kind, severity, closed_at FROM events ORDER BY kind").fetchall()
    assert ("data", "model_unavailable", "warning", None) in rows
    assert sum(1 for r in rows if r[1] == "model_unavailable") == 1
    assert any(r[1] == "vibration" for r in rows)                       # progi działają bez IF
    assert admin.execute("SELECT count(*) FROM anomaly_scores").fetchone()[0] == 0
    assert admin.execute("SELECT count(*) FROM anomaly_models").fetchone()[0] == 0


def test_gap_in_pump_data_gives_no_scores_and_no_machine_event(admin, cstore, base_cfg):
    """Kryterium pkt 3: luka 20 min w pracy (brak wierszy) – brak wyników IF dla tych minut, brak zdarzenia maszyny."""
    cfg = make_cfg(base_cfg)
    seed(admin)
    gap = (8 * 1440 + 10 * 60, 8 * 1440 + 10 * 60 + 19)                # doba 8, 10:00–10:19 lokalnie (g od lokalnej północy)
    fill_pump(admin, D0, 9, skip=gap)
    ConditionRunner(cstore, cfg).run(start_of(D0 + timedelta(days=9)))
    g0 = start_of(D0) + gap[0] * M
    n = admin.execute("SELECT count(*) FROM anomaly_scores WHERE bucket BETWEEN %s AND %s", (g0, g0 + 19 * M)).fetchone()[0]
    assert n == 0
    assert admin.execute("SELECT count(*) FROM events WHERE category = 'machine' AND kind <> 'anomaly'").fetchone()[0] == 0


def test_plc_without_rows_for_5_minutes_is_a_data_event_from_the_first_sample(admin, cstore, base_cfg):
    cfg = make_cfg(base_cfg)
    seed(admin)
    t0 = start_of(D0) + 9 * 60 * M
    admin.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                  "SELECT %s::timestamptz + g * interval '1 second', 'plc-01', 'link_status', 0, '', 'real' "
                  "FROM generate_series(0, 3600 - 1) g WHERE NOT (g BETWEEN 600 AND 600 + 6 * 60 - 1)", (t0,))
    ConditionRunner(cstore, cfg).run(t0 + 62 * M)
    rows = admin.execute("SELECT category, kind, opened_at, closed_at, details ->> 'cause' FROM events").fetchall()
    assert rows == [("data", "plc_offline", t0 + 10 * M, t0 + 16 * M, "no_rows")]   # nic sprzed pierwszej próbki


def test_meter_errors_shortly_after_midnight_do_not_open_an_event(admin, cstore, base_cfg):
    """K3R-U1: mianownik = pełna doba – 60 s błędu o 00:05 to 0,07 % doby, nie 20 %."""
    from analytics.events import MeterDay, Track, track_meter
    d0 = start_of(D0)
    day = MeterDay(D0, 60.0, 86400.0, d0, d0 + 5 * M, complete=False)
    assert track_meter(Track(), [day], "m", base_cfg.site.data_diagnostics).open is None


# --- diagnostyka na bazie: licznik i bieg jałowy (W4 review k4) -------------------------------------------------------------

def energy_store(pg, migrated_db, role_passwords):
    from analytics.store import Store
    return Store({"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
                  "password": role_passwords["app_analytics"]})


def test_meter_errors_from_energy_daily(admin, cstore, base_cfg, pg, migrated_db, role_passwords):
    """Plan k0, test 2: epizody błędu RS485 (4 s co 64 s = 6,25 % doby) – zdarzenie `data/meter_errors` (doba z energy_daily,
    mianownik = pełna doba); doba bez błędów zamyka je."""
    from analytics.engine import compute_range
    from test_engine_db import fill_day
    from dbtools import METER
    cfg = make_cfg(base_cfg)
    seed(admin)
    day = date(2026, 11, 25)
    start, end = fill_day(admin, day)
    s = energy_store(pg, migrated_db, role_passwords)
    try:
        compute_range(s, cfg, start, end, [METER])
        ConditionRunner(cstore, cfg).run(end + 5 * M)
        rows = admin.execute("SELECT category, kind, severity, details ->> 'opened_day', closed_at, value_worst "
                             "FROM events WHERE device_id = %s", (METER,)).fetchall()
        assert len(rows) == 1 and rows[0][:5] == ("data", "meter_errors", "warning", day.isoformat(), None)
        assert rows[0][5] == pytest.approx(4 / 64 * (86400 - 1800) / 86400, rel=0.02)
        nxt, nxt_end = fill_day(admin, day + timedelta(days=1), outage=(0, 0), error_every_s=10 ** 9)
        compute_range(s, cfg, nxt, nxt_end, [METER])
        ConditionRunner(cstore, cfg).run(nxt_end + 5 * M)
        closed = admin.execute("SELECT closed_at, details ->> 'close_reason' FROM events WHERE device_id = %s", (METER,)).fetchone()
        assert closed == (nxt, "day_within_limit")
    finally:
        s.close()


def test_idle_waste_over_30_minutes_from_energy_state(admin, cstore, base_cfg, pg, migrated_db, role_passwords):
    """D10: bieg jałowy pakowaczki w czasie pracy 40 min (flaga idle_waste z energii) – Informacja `data/idle_waste` od
    pierwszej minuty ciągu, zamknięta po powrocie do pracy; minuty nie policzone przez energię nie są przetwarzane."""
    from analytics.engine import compute_range
    from dbtools import refresh_all
    cfg = make_cfg(base_cfg)
    seed(admin)
    dev = "sim_pakowaczka"
    admin.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES "
                  "(%s, 'Pakowaczka', 'zaklad1', 'linia1', 'energy_meter', 'sim', '{\"poll_interval_s\": 1.0}')", (dev,))
    day = date(2026, 11, 25)                                               # środa – praca od 6:00
    t6 = start_of(day) + 6 * 60 * M
    admin.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                  "SELECT %s::timestamptz + g * interval '1 second', %s, 'active_power', "
                  "CASE WHEN g BETWEEN 7200 AND 7200 + 2400 - 1 THEN 1000 ELSE 3000 END, 'W', 'sim' "
                  "FROM generate_series(0, 4 * 3600 - 1) g", (t6, dev))
    refresh_all(admin)
    s = energy_store(pg, migrated_db, role_passwords)
    try:
        compute_range(s, cfg, t6, t6 + 240 * M, [dev])
        ConditionRunner(cstore, cfg).run(t6 + 240 * M + 5 * M)
        rows = admin.execute("SELECT category, kind, severity, opened_at, closed_at, details ->> 'minutes' FROM events "
                             "WHERE device_id = %s", (dev,)).fetchall()
        assert rows == [("data", "idle_waste", "info", t6 + 120 * M, t6 + 160 * M, "40")]
    finally:
        s.close()


# --- CLI (kody wyjścia) -----------------------------------------------------------------------------------------------------

def test_cli_condition_replay_exit_codes(admin, cstore, base_cfg, pg, migrated_db, role_passwords, monkeypatch):
    """0 – przebieg wykonany; 3 – odmowa (wiersze live bez --overwrite-live); 2 – zły config."""
    from analytics import main as service
    seed(admin)
    for k, v in {"DB_HOST": pg["host"], "DB_PORT": str(pg["port"]), "DB_NAME": migrated_db, "DB_USER": "app_analytics",
                 "DB_PASSWORD": role_passwords["app_analytics"], "DEVICES_CONFIG": str(REPO / "config" / "devices.yaml"),
                 "SITE_CONFIG": str(REPO / "config" / "site.yaml")}.items():
        monkeypatch.setenv(k, v)
    assert service.main(["condition-replay", "--from", "2026-09-05T00:00:00+02:00"]) == 0
    live_then(admin, cstore, make_cfg(base_cfg), seeded=True)
    assert service.main(["condition-replay", "--from", "2026-09-05T00:00:00+02:00"]) == 3
    monkeypatch.setenv("SITE_CONFIG", str(REPO / "config" / "nie-ma.yaml"))
    assert service.main(["condition-replay", "--from", "2026-09-05T00:00:00+02:00"]) == 2


# --- wymiana łożyska (D12 [b], K7-U3, E5-k7a) -------------------------------------------------------------------------------

def test_after_bearing_replacement_if_waits_for_the_window_and_threshold_events_close(admin, cstore, base_cfg):
    """Po wymianie łożyska (doba D0 – stare łożysko, drgania 5 mm/s i 88 °C; od D0+1 nowe – 1,1 mm/s i 55 °C):
    - okno nauki IF [D0+1, D0+31) jeszcze trwa – jedno zdarzenie Informacja z przyczyną i datami (nie „brak danych”), bez wyników IF;
    - zdarzenia progów zamykają się histerezą (60 min pracy < 90 % progu ostrzeżenia), bez ręcznego zamykania;
    - trend liczy tylko doby nowego łożyska (`trend_from`) – „za mało dób”, okno od D0+1."""
    c = base_cfg.condition[PUMP]
    c = replace(c, anomaly=replace(c.anomaly, train_from=D0 + timedelta(days=1), train_days=30), trend_from=D0 + timedelta(days=1))
    cfg = replace(base_cfg, condition={PUMP: c})
    seed(admin)
    fill_pump(admin, D0, 3, vib_sql="CASE WHEN g < 1440 THEN 5.0 ELSE 1.1 END + 0.02 * sin(g / 7.0)",
              temp_sql="CASE WHEN g < 1440 THEN 88 ELSE 55 END + 0.3 * sin(g / 11.0)")
    end = start_of(D0 + timedelta(days=3))
    ConditionRunner(cstore, cfg).run(end)
    ConditionRunner(cstore, cfg).run(end + 10 * M)                      # drugi start – bez drugiego zdarzenia
    info = admin.execute("SELECT category, severity, message, details FROM events WHERE kind = 'model_unavailable'").fetchall()
    assert len(info) == 1
    category, severity, message, details = info[0]
    assert (category, severity) == ("data", "info")
    assert "po wymianie łożyska – okno nauki 08.09.2026–07.10.2026; ocena odchylenia od 08.10.2026" in message
    assert (details["reason"], details["train_from"], details["train_to"]) == ("window_open", "2026-09-08", "2026-10-08")
    assert admin.execute("SELECT count(*) FROM anomaly_scores").fetchone()[0] == 0
    for kind in ("vibration", "temperature"):
        rows = admin.execute("SELECT severity, closed_at, details ->> 'close_reason' FROM events WHERE kind = %s", (kind,)).fetchall()
        assert rows and all(r[1] is not None and r[2] == "below_hysteresis" for r in rows), (kind, rows)
        assert any(r[0] == "critical" for r in rows), (kind, rows)
        assert all(r[1] < start_of(D0 + timedelta(days=2)) for r in rows)          # zamknięte już pierwszej doby nowego łożyska
    trend = admin.execute("SELECT local_day, status, reason, window_from FROM trend_daily WHERE local_day > %s ORDER BY 1",
                          (D0,)).fetchall()
    assert trend and all(r[1:] == ("no_trend", "too_few_days", D0 + timedelta(days=1)) for r in trend)
    # okno nauki minęło, a minut w nim za mało (dane tylko z 2 dób) – Informacja zamknięta („zmiana przyczyny”), Ostrzeżenie
    # o brakach danych (K0-U4) otwarte; bez tego Informacja „ocena od 08.10” zostałaby otwarta bez końca
    fill_pump(admin, D0 + timedelta(days=31), 1)
    ConditionRunner(cstore, cfg).run(start_of(D0 + timedelta(days=32)))
    rows = admin.execute("SELECT severity, closed_at IS NOT NULL, details ->> 'close_reason', details ->> 'reason' FROM events "
                         "WHERE kind = 'model_unavailable' ORDER BY opened_at").fetchall()
    assert rows == [("info", True, "reason_changed", "window_open"), ("warning", False, None, None)]


def test_if_waits_for_the_end_of_the_training_window_even_with_enough_minutes(admin, cstore, base_cfg):
    """Przegląd k7a W1/W2: okno nauki [D0, D0+7) trwa – brak nauki, choć pokrycie wystarczy (dane w bazie wcześniej); jedna
    Informacja; nauka zaraz po końcu okna (nie po dobie RETRAIN), zdarzenie zamknięte „model nauczony”."""
    cfg = make_cfg(base_cfg)
    seed(admin)
    fill_pump(admin, D0, 8)
    runner = ConditionRunner(cstore, cfg)
    b = start_of(D0 + timedelta(days=7))
    runner.run(b - 2 * 60 * M)
    assert admin.execute("SELECT count(*) FROM anomaly_models").fetchone()[0] == 0
    assert admin.execute("SELECT count(*) FROM anomaly_scores").fetchone()[0] == 0
    assert admin.execute("SELECT severity, details ->> 'reason' FROM events WHERE kind = 'model_unavailable'").fetchall() == \
        [("info", "window_open")]
    runner.run(b + 5 * M)                                               # ten sam proces: ponowna próba po końcu okna
    assert admin.execute("SELECT train_from, train_to FROM anomaly_models").fetchall() == [(D0, D0 + timedelta(days=7))]
    assert admin.execute("SELECT closed_at IS NOT NULL, details ->> 'close_reason' FROM events "
                         "WHERE kind = 'model_unavailable'").fetchall() == [(True, "model_trained")]
