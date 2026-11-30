"""E4-k3: usługa analytics na bazie testowej (konto app_analytics, migracje do 015, prawdziwe agregaty energy_1m)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from analytics.compute import day_bounds
from analytics.config import load_config
from analytics.engine import compute_range, run_once
from analytics.store import Store
from dbtools import METER, REPO, refresh_all, seed_devices, series

TZ = ZoneInfo("Europe/Warsaw")
DAY = date(2026, 11, 25)                          # dzień kontrolny etapu 4 (środa)


@pytest.fixture(scope="module")
def cfg():
    return load_config(REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")


@pytest.fixture
def store(pg, migrated_db, role_passwords):
    s = Store({"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
               "password": role_passwords["app_analytics"]})
    yield s
    s.close()


def fill_day(conn, day: date, outage=(10 * 60, 10 * 60 + 30), error_every_s=64):
    """Finder 7 W co sekundę przez dobę lokalną; 30 min bez żadnej próbki (PLC offline) i epizody błędu RS485 po 4 s."""
    start, end = day_bounds(day, TZ)
    seconds = int((end - start).total_seconds())
    keep = f"NOT (g BETWEEN {outage[0] * 60} AND {outage[1] * 60 - 1})"
    ok = f"{keep} AND mod(g, {error_every_s}) >= 4"
    conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                 "SELECT %s::timestamptz + g * interval '1 second', %s, 'active_power', 7.0, 'W', 'real' "
                 f"FROM generate_series(0, %s - 1) g WHERE {ok}", (start, METER, seconds))
    conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                 "SELECT %s::timestamptz + g * interval '1 second', %s, 'meter_status', "
                 f"CASE WHEN mod(g, {error_every_s}) < 4 THEN 1 ELSE 0 END, '', 'real' "
                 f"FROM generate_series(0, %s - 1) g WHERE {keep}", (start, METER, seconds))
    refresh_all(conn)
    return start, end


def test_full_day_with_an_outage_and_error_episodes(admin, store, cfg):
    seed_devices(admin)
    start, end = fill_day(admin, DAY)
    stats = compute_range(store, cfg, start, end, [METER])
    assert stats.minutes == 1440 and stats.days == 1
    rows = admin.execute("SELECT count(*), sum(gap_s), sum(meter_error_s), count(*) FILTER (WHERE state = 'no_data'), "
                         "count(*) FILTER (WHERE energy_wh IS NULL) FROM energy_state_1m WHERE device_id = %s", (METER,)).fetchone()
    count, gap, err, no_data, null_energy = rows
    assert count == 1440                                                    # K0-U1: minuty przerwy też mają wiersz
    assert no_data == 30 and null_energy == 30 and gap == pytest.approx(1800)  # PLC offline = gap, nie błąd licznika
    expected_err = admin.execute("SELECT count(*) FROM measurements WHERE metric = 'meter_status' AND value <> 0").fetchone()[0]
    assert err == pytest.approx(expected_err)                               # epizody 4 s = meter_error_s, stan bez zmian
    states = dict(admin.execute("SELECT state, count(*) FROM energy_state_1m GROUP BY 1").fetchall())
    assert states == {"run": 1410, "no_data": 30}
    day = admin.execute("SELECT minutes, day_seconds, coverage, gap_s, meter_error_s, energy_wh, cost_zl, energy_estimate_wh, "
                        "cost_estimate_zl, state_minutes, base_power_w, off_hours_standby_wh FROM energy_daily").fetchone()
    present = admin.execute("SELECT count(*) FROM measurements WHERE metric = 'active_power'").fetchone()[0]
    assert day[0] == 1440 and day[1] == 86400
    assert day[2] == pytest.approx(present / 86400)                         # K0-U8: sekundy z próbką / długość doby
    assert day[5] == pytest.approx(present * 7.0 / 3600)                    # energia zmierzona = całka obecnych próbek
    assert day[7] == pytest.approx(day[5] / day[2]) and day[8] == pytest.approx(day[6] / day[2])   # szacunek obok, osobno
    assert day[9] == {"off": 0, "idle": 0, "run": 1410, "no_data": 30}
    assert day[10] is None and day[11] is None                              # Finder `always`: bez mocy bazowej i „poza pracą”
    cost = admin.execute("SELECT sum(energy_wh / 1000 * price_zl_kwh) FROM energy_state_1m").fetchone()[0]
    assert day[6] == pytest.approx(cost)


def test_recompute_is_idempotent(admin, store, cfg):
    seed_devices(admin)
    start, end = fill_day(admin, DAY)
    compute_range(store, cfg, start, end, [METER])
    first = admin.execute("SELECT bucket, state, energy_wh, cost_zl, gap_s FROM energy_state_1m ORDER BY bucket").fetchall()
    daily = admin.execute("SELECT energy_wh, cost_zl, coverage FROM energy_daily").fetchall()
    compute_range(store, cfg, start, end, [METER])
    assert admin.execute("SELECT bucket, state, energy_wh, cost_zl, gap_s FROM energy_state_1m ORDER BY bucket").fetchall() == first
    assert admin.execute("SELECT energy_wh, cost_zl, coverage FROM energy_daily").fetchall() == daily


def test_run_once_computes_history_then_picks_up_late_data(admin, store, cfg):
    seed_devices(admin)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    series(admin, "active_power", now - timedelta(hours=3), 3 * 3600 - 300, "7", unit="W")      # do now − 5 min
    refresh_all(admin)
    first = run_once(store, cfg, now)
    assert first.minutes >= 175 and store.last_computed(METER) == now - timedelta(minutes=3)
    gap_minute = now - timedelta(minutes=30)
    admin.execute("DELETE FROM measurements WHERE time >= %s AND time < %s", (gap_minute, gap_minute + timedelta(minutes=1)))
    refresh_all(admin)
    run_once(store, cfg, now + timedelta(minutes=1))                                            # okno 2 h: minuta przeliczona
    state = admin.execute("SELECT state, gap_s FROM energy_state_1m WHERE bucket = %s", (gap_minute,)).fetchone()
    assert state == ("no_data", 60.0)


@pytest.mark.parametrize("day, minutes, seconds", [(date(2026, 10, 25), 1500, 90000), (date(2026, 3, 29), 1380, 82800)])
def test_dst_days_have_all_minutes_with_data(admin, store, cfg, day, minutes, seconds):
    """Doby 25 h i 23 h: każda minuta (także powtórzona godzina 2:00 jesienią) ma dane – klucze minut w UTC (M1 review k3)."""
    seed_devices(admin)
    start, end = fill_day(admin, day, outage=(0, 0))
    compute_range(store, cfg, start, end, [METER])
    assert admin.execute("SELECT count(*), count(*) FILTER (WHERE state = 'no_data'), count(*) FILTER (WHERE energy_wh IS NULL) "
                         "FROM energy_state_1m").fetchone() == (minutes, 0, 0)
    assert admin.execute("SELECT day_seconds, minutes FROM energy_daily").fetchone() == (seconds, minutes)


def test_estimate_only_for_a_closed_day(admin, store, cfg):
    """W2 review k3: doba w toku ma koszt zmierzony, ale bez szacunku z uzupełnieniem (byłby prognozą do końca doby)."""
    seed_devices(admin)
    start, end = fill_day(admin, DAY)
    noon = start + timedelta(hours=12)
    compute_range(store, cfg, start, noon, [METER])                       # data_end = noon: doba niezamknięta
    open_day = admin.execute("SELECT cost_zl, cost_estimate_zl, energy_estimate_wh FROM energy_daily").fetchone()
    assert open_day[0] > 0 and open_day[1] is None and open_day[2] is None
    compute_range(store, cfg, start, end, [METER])
    assert admin.execute("SELECT cost_estimate_zl FROM energy_daily").fetchone()[0] is not None


def _seed_pasteurizer(conn):
    conn.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES "
                 "('sim_pasteryzator', 'Pasteryzator', 'zaklad1', 'linia2', 'energy_meter', 'sim', '{\"poll_interval_s\": 1.0}')")


def test_idle_run_across_a_batch_boundary_is_marked_like_in_one_batch(admin, store, cfg):
    """M2 review k3: ciąg idle przecinający granicę porcji (recompute --to w środku ciągu) – te same flagi co w jednym przebiegu."""
    seed_devices(admin)
    _seed_pasteurizer(admin)
    t0 = datetime(2026, 11, 25, 8, 0, tzinfo=TZ).astimezone(timezone.utc)            # praca, zmiana I
    # 5 min run, 8 min idle (strata), 5 min run
    series(admin, "active_power", t0, 300, "12000", device="sim_pasteryzator", unit="W")
    series(admin, "active_power", t0 + timedelta(minutes=5), 480, "2500", device="sim_pasteryzator", unit="W")
    series(admin, "active_power", t0 + timedelta(minutes=13), 300, "12000", device="sim_pasteryzator", unit="W")
    refresh_all(admin)
    end = t0 + timedelta(minutes=18)
    compute_range(store, cfg, t0, end, ["sim_pasteryzator"])
    whole = admin.execute("SELECT bucket, idle_waste FROM energy_state_1m ORDER BY bucket").fetchall()
    assert [w for _, w in whole] == [False] * 5 + [True] * 8 + [False] * 5
    admin.execute("DELETE FROM energy_state_1m")
    mid = t0 + timedelta(minutes=8)                                                    # granica w środku ciągu idle
    compute_range(store, cfg, t0, mid, ["sim_pasteryzator"], data_end=end)
    compute_range(store, cfg, mid, end, ["sim_pasteryzator"], data_end=end)
    assert admin.execute("SELECT bucket, idle_waste FROM energy_state_1m ORDER BY bucket").fetchall() == whole


def test_one_failing_device_does_not_stop_the_others(admin, store, cfg, monkeypatch):
    """W1 review k3: wyjątek przy jednym urządzeniu – pozostałe liczone, urządzenie w `failed`."""
    seed_devices(admin)
    _seed_pasteurizer(admin)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    for dev in (METER, "sim_pasteryzator"):
        series(admin, "active_power", now - timedelta(minutes=30), 1500, "7", device=dev, unit="W")
    refresh_all(admin)
    original = store.minute_inputs

    def broken(device_id, start, end):
        if device_id == METER:
            raise RuntimeError("symulowany błąd danych")
        return original(device_id, start, end)

    monkeypatch.setattr(store, "minute_inputs", broken)
    stats = run_once(store, cfg, now)
    assert stats.failed == [METER] and stats.devices == 1
    assert admin.execute("SELECT DISTINCT device_id FROM energy_state_1m").fetchall() == [("sim_pasteryzator",)]


def test_devices_missing_in_the_database_are_skipped(store, admin, cfg):
    seed_devices(admin)                                               # tylko Finder w devices; liczniki sim z configu – pominięte
    start, end = day_bounds(DAY, TZ)
    stats = compute_range(store, cfg, start, end)
    assert stats.skipped == len(cfg.devices) - 1


def test_tariffs_are_synced_from_the_config(store, admin, cfg):
    rows = store.sync_tariffs(cfg)
    got = admin.execute("SELECT component, zone, rate_zl_kwh, provisional FROM tariffs "
                        "WHERE valid_from = '2026-02-01' ORDER BY 1, 2").fetchall()
    assert got == [("quality", "all", 0.0332, False)]
    assert rows == admin.execute("SELECT count(*) FROM tariffs").fetchone()[0] == store.sync_tariffs(cfg)


def test_two_parallel_runs_of_the_same_day_give_the_result_of_one(pg, migrated_db, role_passwords, admin, cfg):
    """K3R-U1: pętla i `recompute` jednocześnie na tej samej dobie – blokada doba × urządzenie, wynik jak po jednym przebiegu."""
    import threading

    seed_devices(admin)
    start, end = fill_day(admin, DAY)
    info = {"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
            "password": role_passwords["app_analytics"]}
    stores, errors = [Store(info), Store(info)], []
    barrier = threading.Barrier(2)

    def work(s):
        try:
            barrier.wait()
            compute_range(s, cfg, start, end, [METER])
        except Exception as exc:                                              # noqa: BLE001 – test zbiera każdy błąd
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(s,)) for s in stores]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not any(t.is_alive() for t in threads), "przebieg zawieszony"
    for s in stores:
        s.close()
    assert not errors, errors
    parallel = admin.execute("SELECT bucket, state, energy_wh, cost_zl, gap_s, meter_error_s FROM energy_state_1m "
                             "ORDER BY bucket").fetchall()
    daily = admin.execute("SELECT minutes, energy_wh, cost_zl, coverage FROM energy_daily").fetchall()
    admin.execute("DELETE FROM energy_state_1m")
    admin.execute("DELETE FROM energy_daily")
    single = Store(info)
    compute_range(single, cfg, start, end, [METER])
    single.close()
    assert admin.execute("SELECT bucket, state, energy_wh, cost_zl, gap_s, meter_error_s FROM energy_state_1m "
                         "ORDER BY bucket").fetchall() == parallel
    assert admin.execute("SELECT minutes, energy_wh, cost_zl, coverage FROM energy_daily").fetchall() == daily
    assert len(parallel) == 1440 and len(daily) == 1


def test_batch_waits_for_the_day_lock_held_by_another_process(pg, migrated_db, role_passwords, admin, cfg):
    """K3R-U1 (W1 review A k4): blokada doba × urządzenie trzymana przez inny proces – porcja czeka i nic nie zapisuje,
    po zwolnieniu blokady liczy normalnie (test wykrywa brak blokady, w przeciwieństwie do dwóch identycznych przebiegów)."""
    import threading
    import time

    import psycopg

    seed_devices(admin)
    start, end = fill_day(admin, DAY)
    info = {"host": pg["host"], "port": pg["port"], "dbname": migrated_db, "user": "app_analytics",
            "password": role_passwords["app_analytics"]}
    holder = psycopg.connect(dbname=migrated_db, **pg)                       # transakcja otwarta (bez autocommit)
    holder.execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)", (METER, DAY.toordinal()))
    store, errors = Store(info), []
    worker = threading.Thread(target=lambda: errors.extend([]) if compute_range(store, cfg, start, end, [METER]) else None)
    worker.start()
    time.sleep(3)
    assert worker.is_alive()                                                  # czeka na blokadę (lock_timeout roli: 10 s)
    assert admin.execute("SELECT count(*) FROM energy_state_1m").fetchone()[0] == 0
    holder.rollback()                                                         # zwolnienie blokady
    holder.close()
    worker.join(60)
    store.close()
    assert not worker.is_alive()
    assert admin.execute("SELECT count(*) FROM energy_state_1m").fetchone()[0] == 1440
