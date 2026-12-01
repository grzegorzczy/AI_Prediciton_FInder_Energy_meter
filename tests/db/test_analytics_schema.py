"""Migracja 015 (E4-k2): rola app_analytics, tabele energy_state_1m / energy_daily / tariffs, funkcja machine_states,
zamienniki wolnych widoków (K6-U4) – te same wyniki co widoki na tym samym zakresie."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from dbtools import METER, create_legacy_views, refresh_all, role_connect, seed_devices, series
from test_energy_ext import fill_random, refresh_ext

BASE = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(days=3)
MIN = timedelta(minutes=1)


def row(bucket, **over):
    base = dict(bucket=bucket, device_id=METER, local_day=bucket.date(), state="run", time_category="work", shift="I",
                day_type="workday", zone="peak", samples=60, coverage=1.0, meter_error_s=0.0, gap_s=0.0, power_avg_w=100.0,
                energy_wh=100 / 60, idle_waste=False, price_zl_kwh=1.2322, price_components=json.dumps({"energy": 0.6935}),
                price_provisional=False, cost_zl=100 / 60 / 1000 * 1.2322, config_version="test")
    base.update(over)
    return base


def insert(conn, values: dict, conflict: str = ""):
    cols = ", ".join(values)
    marks = ", ".join(f"%({c})s" for c in values)
    conn.execute(f"INSERT INTO energy_state_1m ({cols}) VALUES ({marks}) {conflict}", values)


# --- rola i uprawnienia ------------------------------------------------------------------------------------------------------

def test_analytics_role_reads_sources_and_writes_only_its_own_tables(pg, migrated_db, role_passwords, admin):
    seed_devices(admin)
    with role_connect(pg, migrated_db, "app_analytics", role_passwords["app_analytics"]) as an:
        for table in ("measurements", "devices", "data_windows", "energy_1m", "energy_1h", "energy_ext_1m", "energy_ext_1h",
                      "energy_daily_check"):
            an.execute(f"SELECT count(*) FROM {table}").fetchone()
        insert(an, row(BASE))
        an.execute("UPDATE energy_state_1m SET cost_zl = cost_zl WHERE device_id = %s", (METER,))
        an.execute("INSERT INTO tariffs (component, label, valid_from, zone, rate_zl_kwh, provisional, source, config_version) "
                   "VALUES ('energy', 'Energia', '2026-01-01', 'peak', 0.6935, false, 'test', 'test')")
        an.execute("DELETE FROM tariffs")
        for statement in ("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                          "VALUES (now(), 'finder_7m24_1', 'active_power', 1, 'W', 'real')",
                          "UPDATE devices SET name = 'x'",
                          "INSERT INTO data_windows (start_time, end_time, kind, description) VALUES (now(), now(), 'deploy', 'x')",
                          "CREATE TABLE x (a int)"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                an.execute(statement)
        for rows_fn in ("machine_states(now() - interval '1 day', now())",
                        "energy_1m_calc_range(now() - interval '1 hour', now())",
                        "reactive_1h_calc_range(now() - interval '1 day', now())"):
            an.execute(f"SELECT count(*) FROM {rows_fn}").fetchone()
    settings = admin.execute(
        "SELECT r.rolcanlogin, r.rolconnlimit, s.setconfig FROM pg_roles r "
        "LEFT JOIN pg_db_role_setting s ON s.setrole = r.oid AND s.setdatabase = 0 WHERE r.rolname = 'app_analytics'").fetchone()
    assert settings[0] is True and settings[1] == 5
    assert {"statement_timeout=120s", "idle_in_transaction_session_timeout=60s", "lock_timeout=10s"} <= set(settings[2])


def test_reader_reads_new_tables_and_functions_but_cannot_write(pg, migrated_db, role_passwords, admin):
    seed_devices(admin)
    insert(admin, row(BASE))
    with role_connect(pg, migrated_db, "app_reader", role_passwords["app_reader"]) as reader:
        assert reader.execute("SELECT count(*) FROM energy_state_1m").fetchone()[0] == 1
        reader.execute("SELECT count(*) FROM energy_daily").fetchone()
        reader.execute("SELECT count(*) FROM tariffs").fetchone()
        assert reader.execute("SELECT count(*) FROM machine_states(%s, %s)", (BASE, BASE + MIN)).fetchone()[0] == 1
        with pytest.raises(psycopg.Error):
            insert(reader, row(BASE + MIN))
    with role_connect(pg, migrated_db, "app_writer", role_passwords["app_writer"]) as writer:   # ingest: bez dostępu
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            writer.execute("SELECT count(*) FROM energy_state_1m")


def test_without_password_the_role_exists_without_login(pg, fresh_db, run_migrate):
    """Produkcja przed k4: .env bez APP_ANALYTICS_PASSWORD – migracja przechodzi, rola NOLOGIN (granty 015 działają)."""
    result = run_migrate(fresh_db, analytics_password="")
    assert result.returncode == 0, result.stderr
    assert "APP_ANALYTICS_PASSWORD not set" in result.stderr
    with psycopg.connect(dbname=fresh_db, autocommit=True, **pg) as conn:
        assert conn.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'app_analytics'").fetchone()[0] is False
        assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] >= 15   # 015 i późniejsze
    assert run_migrate(fresh_db).returncode == 0                          # z hasłem: logowanie włączone (reszta testów)
    with psycopg.connect(dbname=fresh_db, autocommit=True, **pg) as conn:
        assert conn.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'app_analytics'").fetchone()[0] is True


# --- tabela minutowa: reguły danych, kompresja, retencja --------------------------------------------------------------------

@pytest.mark.parametrize("name, over", [
    ("no_data przy pokryciu 0,7", dict(state="no_data", coverage=0.7)),
    ("off przy pokryciu 0,3", dict(state="off", coverage=0.3, samples=18, energy_wh=0.1, cost_zl=0.0001)),
    ("próbki bez energii", dict(energy_wh=None, cost_zl=None, power_avg_w=None)),
    ("zero zamiast NULL", dict(samples=0, coverage=0.0, state="no_data", gap_s=60.0, energy_wh=0.0, cost_zl=0.0)),
    ("koszt bez energii", dict(samples=0, coverage=0.0, state="no_data", gap_s=60.0, energy_wh=None, power_avg_w=None)),
    ("strata idle w biegu", dict(idle_waste=True)),
    ("strata idle w przerwie", dict(state="idle", time_category="break", idle_waste=True)),
    ("braki ponad minutę", dict(meter_error_s=30.0, gap_s=31.0)),
    ("nieznany stan", dict(state="stop")),
    ("składniki nie obiekt", dict(price_components=json.dumps([0.6935]))),
])
def test_minute_rules_are_enforced_by_the_table(admin, name, over):
    seed_devices(admin)
    with pytest.raises(psycopg.errors.CheckViolation):
        insert(admin, row(BASE, **over))


def test_valid_rows_including_a_minute_without_samples(admin):
    seed_devices(admin)
    insert(admin, row(BASE))
    insert(admin, row(BASE + MIN, state="no_data", samples=0, coverage=0.0, gap_s=60.0, energy_wh=None, power_avg_w=None,
                      cost_zl=None))
    insert(admin, row(BASE + 2 * MIN, state="no_data", samples=0, coverage=0.0, meter_error_s=60.0, energy_wh=None,
                      power_avg_w=None, cost_zl=None))
    insert(admin, row(BASE + 3 * MIN, state="idle", idle_waste=True, samples=56, coverage=56 / 60, meter_error_s=4.0))
    assert admin.execute("SELECT count(*) FROM energy_state_1m").fetchone()[0] == 4


def test_compression_after_14_days_and_retention_of_one_year(admin):
    jobs = dict(admin.execute(
        "SELECT proc_name, config FROM timescaledb_information.jobs WHERE hypertable_name = 'energy_state_1m'").fetchall())
    assert jobs["policy_compression"]["compress_after"] == "14 days"
    assert jobs["policy_retention"]["drop_after"] == "365 days"
    interval = admin.execute("SELECT time_interval FROM timescaledb_information.dimensions "
                             "WHERE hypertable_name = 'energy_state_1m'").fetchone()[0]
    assert interval == timedelta(days=7)


def test_recompute_can_upsert_into_a_compressed_chunk(pg, migrated_db, role_passwords, admin):
    """D3: recompute historii starszej niż 14 dni pisze do skompresowanych chunków (upsert po device_id, bucket) –
    kontem usługi app_analytics, nie superuserem (uprawnienia przechodzą na wewnętrzną hypertabelę kompresji)."""
    seed_devices(admin)
    old = BASE - timedelta(days=30)
    for i in range(3):
        insert(admin, row(old + i * MIN))
    compressed = admin.execute("SELECT count(compress_chunk(c)) FROM show_chunks('energy_state_1m') c").fetchone()[0]
    assert compressed >= 1
    with role_connect(pg, migrated_db, "app_analytics", role_passwords["app_analytics"]) as an:
        insert(an, row(old + MIN, cost_zl=0.5, energy_wh=0.5 / 1.2322 * 1000, config_version="v2"),
               "ON CONFLICT (device_id, bucket) DO UPDATE SET cost_zl = EXCLUDED.cost_zl, energy_wh = EXCLUDED.energy_wh, "
               "config_version = EXCLUDED.config_version")
        an.execute("DELETE FROM energy_state_1m WHERE bucket = %s", (old + 2 * MIN,))                 # recompute: usunięcie
        insert(an, row(old + 2 * MIN))
    got = admin.execute("SELECT bucket, cost_zl, config_version FROM energy_state_1m ORDER BY bucket").fetchall()
    assert [(c, v) for _, c, v in got] == [(pytest.approx(row(old)["cost_zl"]), "test"), (0.5, "v2"),
                                           (pytest.approx(row(old)["cost_zl"]), "test")]


def test_daily_estimate_only_with_half_coverage(admin):
    seed_devices(admin)
    base = dict(local_day="2026-11-25", device_id=METER, day_seconds=86400, minutes=1440, meter_error_s=0, gap_s=50000,
                energy_wh=1000.0, cost_zl=1.0, state_minutes="{}", energy_by_state_wh="{}", cost_by_state_zl="{}",
                cost_by_component_zl="{}", idle_waste_min=0, price_provisional=False, config_version="t")
    cols = ", ".join(base) + ", coverage, energy_estimate_wh, cost_estimate_zl"
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.execute(f"INSERT INTO energy_daily ({cols}) VALUES ({', '.join(['%s'] * (len(base) + 3))})",
                      (*base.values(), 0.4, 2500.0, 2.5))
    with pytest.raises(psycopg.errors.CheckViolation):                                   # doba 23/24/25 h
        admin.execute(f"INSERT INTO energy_daily ({cols}) VALUES ({', '.join(['%s'] * (len(base) + 3))})",
                      (*{**base, "day_seconds": 86000}.values(), 0.9, 1111.0, 1.1))
    admin.execute(f"INSERT INTO energy_daily ({cols}) VALUES ({', '.join(['%s'] * (len(base) + 3))})",
                  (*base.values(), 0.4, None, None))


# --- machine_states -----------------------------------------------------------------------------------------------------------

def test_machine_states_are_islands_of_equal_minutes(admin):
    seed_devices(admin)
    states = ["off"] * 3 + ["idle"] * 2 + ["off"] + ["no_data"] * 2
    for i, state in enumerate(states):
        if state == "no_data":
            insert(admin, row(BASE + i * MIN, state=state, samples=0, coverage=0.0, gap_s=60.0, energy_wh=None,
                              power_avg_w=None, cost_zl=None))
        else:
            insert(admin, row(BASE + i * MIN, state=state))
    got = admin.execute("SELECT state, start_time, end_time, minutes FROM machine_states(%s, %s, %s)",
                        (BASE, BASE + 8 * MIN, METER)).fetchall()
    assert got == [("off", BASE, BASE + 3 * MIN, 3), ("idle", BASE + 3 * MIN, BASE + 5 * MIN, 2),
                   ("off", BASE + 5 * MIN, BASE + 6 * MIN, 1), ("no_data", BASE + 6 * MIN, BASE + 8 * MIN, 2)]
    clipped = admin.execute("SELECT state, minutes FROM machine_states(%s, %s)", (BASE + MIN, BASE + 4 * MIN)).fetchall()
    assert clipped == [("off", 2), ("idle", 1)]                                           # przycięte do zakresu


# --- K6-U4: funkcje z zakresem = stare widoki --------------------------------------------------------------------------------

def _rows(conn, sql: str, params=()):
    cur = conn.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _same(a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x.keys() != y.keys():
            return False
        for k in x:
            if isinstance(x[k], float) and isinstance(y[k], float):
                if x[k] != pytest.approx(y[k], rel=1e-12, abs=1e-12):
                    return False
            elif x[k] != y[k]:
                return False
    return True


def test_energy_function_equals_the_view_on_the_same_range(admin):
    seed_devices(admin)
    hours = 4
    series(admin, "active_power", BASE, hours * 3600, "100 + mod(g, 600)")
    series(admin, "voltage", BASE, hours * 3600, "230 + mod(g, 7)")
    # licznik z odczytem co 1 s, z luką 20 min (przyrost pierwszego wiaderka po luce) i resetem po 3 h
    admin.execute("DELETE FROM measurements WHERE metric = 'active_power' AND time >= %s AND time < %s",
                  (BASE + 90 * MIN, BASE + 110 * MIN))
    series(admin, "energy_import_wh", BASE, 90 * 60, "1000000 + floor(g / 36.0) * 100")
    series(admin, "energy_import_wh", BASE + 110 * MIN, 70 * 60, "1000000 + floor((g + 6600) / 36.0) * 100")
    series(admin, "energy_import_wh", BASE + 3 * 60 * MIN, 60 * 60, "floor(g / 36.0) * 100")      # reset licznika
    series(admin, "energy_export_wh", BASE, hours * 3600, "5000")
    series(admin, "meter_status", BASE, hours * 3600, "CASE WHEN mod(g, 64) < 4 THEN 1 ELSE 0 END")
    refresh_all(admin)
    create_legacy_views(admin)                    # E4-k6: widoki usunięte migracją 018 – porównanie z ich definicją z 003
    for start, end in ((BASE + 100 * MIN, BASE + 200 * MIN), (BASE + 111 * MIN, BASE + 112 * MIN), (BASE, BASE + hours * 60 * MIN)):
        view = _rows(admin, "SELECT * FROM energy_1m_calc WHERE device_id = %s AND bucket >= %s AND bucket < %s ORDER BY bucket",
                     (METER, start, end))
        func = _rows(admin, "SELECT * FROM energy_1m_calc_range(%s, %s, %s)", (start, end, METER))
        assert view and _same(view, func), (start, end)
    everything = _rows(admin, "SELECT * FROM energy_1m_calc_range(%s, %s)", (BASE, BASE + hours * 60 * MIN))
    assert len(everything) == len(_rows(admin, "SELECT * FROM energy_1m_calc"))           # p_device NULL = wszystkie


def test_reactive_function_equals_the_view_on_the_same_range(admin):
    from test_energy_ext import seed_reactive_devices

    seed_reactive_devices(admin)
    fill_random(admin)
    refresh_ext(admin)
    create_legacy_views(admin)                    # E4-k6: widok usunięty migracją 018 – definicja z 008
    hours = _rows(admin, "SELECT bucket FROM reactive_1h_calc ORDER BY bucket")
    assert len(hours) >= 3
    for start, end in ((hours[1]["bucket"], hours[-1]["bucket"]), (hours[0]["bucket"], hours[-1]["bucket"] + timedelta(hours=1))):
        view = _rows(admin, "SELECT * FROM reactive_1h_calc WHERE device_id = %s AND bucket >= %s AND bucket < %s ORDER BY bucket",
                     (METER, start, end))
        func = _rows(admin, "SELECT * FROM reactive_1h_calc_range(%s, %s, %s)", (start, end, METER))
        assert view and _same(view, func), (start, end)
