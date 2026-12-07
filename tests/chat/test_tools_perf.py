"""k3: czas narzędzi czatu T1–T11 na roku danych (każde wywołanie < 5 s – limit statement_timeout kont czatu, zasada 4).

Uruchamiany tylko przez tests/run-perf.sh (AIP_PERF=1, baza poza tmpfs). Zegar zamrożony jak w testach narzędzi (tooldata.NOW).
Zbiór (rok wstecz od NOW, jak po roku pracy; zadania polityk TimescaleDB wyłączone, kompresja ręcznie wg progów z migracji):
  * energy_state_1m – 5 liczników × minuta przez rok (tooldata.MINUTES_SQL), energy_daily – doby z tych minut (UPSERT_DAY);
  * measurements – Finder: metryki dbtools.PERF_METRICS co minutę przez rok, mieszalnik: moc/napięcie/prąd co minutę przez rok,
    pompa: 5 metryk co minutę przez rok; diagnostyka Findera (kod błędu, licznik błędów, wiek danych) i link_status PLC
    co SEKUNDĘ przez ostatnie 31 dni (T9, U2) – w skompresowanych chunkach;
  * agregaty energy_1m/1h, energy_ext_1m/1h, pump_1m odświeżone za cały rok, skompresowane;
  * anomaly_scores – minuta pracy pompy przez rok, trend_daily – doba przez rok, events – ok. 1500 zdarzeń.
Uproszczenie: produkcja trzyma surowe measurements 90 dni (retencja), tu jest rok – więcej danych niż na produkcji.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timedelta

import pytest

import tooldata
from dbtools import PERF_METRICS, REPO

pytestmark = [
    pytest.mark.perf,
    pytest.mark.skipif(os.environ.get("AIP_PERF") != "1", reason="pomiar wydajności: tests/run-perf.sh"),
]

LIMIT_S = 5.0
NOW = tooldata.NOW
TZ = tooldata.TZ
UTC = tooldata.UTC
DAYS = int(os.environ.get("AIP_PERF_DAYS", "365"))          # mniej dób – szybka próba samego zbioru
START = datetime.combine((NOW - timedelta(days=DAYS)).date(), datetime.min.time(), tzinfo=TZ)
RAW_DAYS = min(31, DAYS)
PUMP = tooldata.PUMP
FINDER = "finder_7m24_1"
MIXER = "sim_mieszalnik"

MIXER_METRICS = {"active_power": ("6000 + 4000 * sin(g / 70.0) + 100 * random()", "W"),
                 "voltage": ("231 + 20 * sin(g / 61.0)", "V"), "current": ("9 + 6 * sin(g / 70.0)", "A"),
                 "reactive_power": ("1800 + 1200 * sin(g / 70.0)", "var")}

DIAG = [   # (urządzenie, metryka, wyrażenie od g = sekunda od początku)
    (FINDER, "meter_error_code", "CASE WHEN g %% 3600 < 5 THEN 162 ELSE 0 END"),
    (FINDER, "meter_error_count", "floor(g / 3600.0)"),
    (FINDER, "meter_data_age_ms", "800 + (g %% 7) * 100"),
    ("plc-01", "link_status", "CASE WHEN g %% 86400 < 60 THEN 1 ELSE 0 END"),
]

COMPRESS_AFTER = {"measurements": timedelta(days=1), "energy_state_1m": timedelta(days=14), "anomaly_scores": timedelta(days=14),
                  "energy_1m": timedelta(days=14), "energy_ext_1m": timedelta(days=14), "pump_1m": timedelta(days=14),
                  "energy_1h": timedelta(days=60), "energy_ext_1h": timedelta(days=60)}


def _step(info: dict, name: str, fn, *args) -> None:
    t0 = time.perf_counter()
    fn(*args)
    info[name] = time.perf_counter() - t0
    print(f"[perf] {name}: {info[name]:.0f} s", flush=True)


def _minutes(conn, cfg) -> None:
    holidays = sorted(cfg.holidays)
    for dev, (p_run, p_idle, p_off) in tooldata.METERS.items():
        conn.execute(tooldata.MINUTES_SQL, {"start": START, "end": tooldata.COMPUTED_END, "holidays": holidays, "device": dev,
                                            "p_run": p_run, "p_idle": p_idle, "p_off": p_off,
                                            "provisional_from": tooldata.PROVISIONAL_FROM})


def _daily(conn) -> None:
    sys.path.insert(0, str(REPO / "services" / "analytics" / "src"))
    from analytics.store import UPSERT_DAY

    day = START.date()
    while day <= NOW.date():
        start = datetime.combine(day, datetime.min.time(), tzinfo=TZ)
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=TZ)
        seconds = int((end.astimezone(UTC) - start.astimezone(UTC)).total_seconds())
        for dev in tooldata.METERS:
            conn.execute(UPSERT_DAY, {"device": dev, "start": start, "end": end, "day": day, "day_seconds": seconds,
                                      "closed": end <= NOW, "shifts": dev != FINDER})
        day += timedelta(days=1)


def _per_minute(conn, device: str, metrics: dict, source: str) -> None:
    minutes = int((NOW - START).total_seconds() // 60)
    for metric, (expr, unit) in metrics.items():
        conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                     f"SELECT %s::timestamptz + g * INTERVAL '1 minute', %s, %s, ({expr})::float8, %s, %s "
                     "FROM generate_series(0, %s - 1) AS g ON CONFLICT DO NOTHING",
                     (START, device, metric, unit, source, minutes))


def _measurements(conn) -> None:
    _per_minute(conn, FINDER, PERF_METRICS, "real")
    _per_minute(conn, MIXER, MIXER_METRICS, "sim")
    conn.execute(tooldata.PUMP_SQL, {"device": PUMP, "start": START, "end": tooldata.COMPUTED_END})


def _diagnostics(conn) -> None:
    conn.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES "
                 "('plc-01', 'PLC', 'zaklad1', 'linia1', 'plc', 'real', '{}') ON CONFLICT (device_id) DO NOTHING")
    start = NOW - timedelta(days=RAW_DAYS)
    for dev, metric, expr in DIAG:
        conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                     f"SELECT %s::timestamptz + g * INTERVAL '1 second', %s, %s, ({expr})::float8, '', 'real' "
                     "FROM generate_series(0, %s - 1) AS g ON CONFLICT DO NOTHING",
                     (start, dev, metric, RAW_DAYS * 86400))


def _aggregates(conn) -> None:
    for view in ("energy_1m", "energy_ext_1m", "energy_1h", "energy_ext_1h", "pump_1m"):
        tooldata._refresh(conn, view, START - timedelta(hours=1), NOW + timedelta(hours=1))


def _condition_and_events(conn) -> None:
    conn.execute("INSERT INTO anomaly_models (model_version, device_id, train_from, train_to, train_minutes, expected_minutes, "
                 "features, quantile, threshold, n_estimators, random_state, sklearn_version, config_version) VALUES "
                 "('m1', %s, '2025-11-01', '2025-11-15', 5000, 5200, ARRAY['vibration'], 0.995, -0.6, 100, 0, 'test', 'test')",
                 (PUMP,))
    conn.execute("INSERT INTO anomaly_scores (bucket, device_id, model_version, score, threshold, is_outside, features) "
                 "SELECT b, %s, 'm1', s, -0.6, s < -0.6, '{}' "
                 "FROM (SELECT b, -0.4 - 0.25 * random() AS s "
                 "      FROM generate_series(%s::timestamptz, %s::timestamptz, INTERVAL '1 minute') b "
                 "      WHERE extract(isodow FROM b AT TIME ZONE 'Europe/Warsaw') <= 5 "
                 "        AND extract(hour FROM b AT TIME ZONE 'Europe/Warsaw') BETWEEN 6 AND 21) x",
                 (PUMP, START, tooldata.COMPUTED_END - timedelta(minutes=1)))
    conn.execute("INSERT INTO trend_daily (local_day, device_id, metric, target, day_median, eval_minutes, window_from, "
                 "window_days, slope_per_day, r2, fitted, days_to_target, days_lower, days_upper, status, config_version) "
                 "SELECT d::date, %s, 'vibration', 4.5, 2.0, 900, d::date - 14, 14, 0.03, 0.8, 2.0, 60, 40, 90, 'ok', 'test' "
                 "FROM generate_series(%s::date, %s::date, INTERVAL '1 day') d", (PUMP, START.date(), NOW.date()))
    conn.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, closed_at, value_worst, "
                 "threshold, unit, message, details, config_version) "
                 "SELECT dev, CASE WHEN k %% 2 = 0 THEN 'data' ELSE 'machine' END, "
                 "       CASE WHEN k %% 2 = 0 THEN (ARRAY['plc_offline', 'meter_errors', 'idle_waste', 'model_unavailable'])[1 + (k / 2) %% 4] "
                 "            ELSE (ARRAY['vibration', 'temperature', 'trend', 'anomaly'])[1 + (k / 2) %% 4] END, "
                 "       (ARRAY['info', 'warning', 'alarm', 'critical'])[1 + k %% 4], o, o, "
                 "       o + INTERVAL '40 minutes', 1, 1, '', 'zdarzenie testowe', "
                 "       '{\"transitions\": []}', 'test' "
                 "FROM generate_series(1, 1500) k, "
                 "     LATERAL (SELECT %s::timestamptz + k * INTERVAL '5 hours 50 minutes' AS o, "
                 "                     (ARRAY[%s, 'finder_7m24_1', 'sim_pakowaczka', 'sim_chlodnia'])[1 + k %% 4] AS dev) x "
                 "WHERE o + INTERVAL '40 minutes' < %s", (START, PUMP, NOW))
    conn.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, value_worst, threshold, unit, "
                 "message, details, config_version) VALUES "
                 "(%s, 'machine', 'vibration', 'warning', %s, %s, 1, 1, '', 'otwarte', '{}', 'test'), "
                 "('finder_7m24_1', 'data', 'meter_errors', 'warning', %s, %s, 1, 1, '', 'otwarte', '{}', 'test')",
                 (PUMP, NOW - timedelta(days=3), NOW - timedelta(days=3), NOW - timedelta(hours=2), NOW - timedelta(hours=2)))
    # ostatnie odczyty (T4)
    for dev in tooldata.METERS:
        source = "real" if dev == FINDER else "sim"
        conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                     "SELECT %s - g * INTERVAL '1 second', %s, 'active_power', 100, 'W', %s FROM generate_series(1, 59) g "
                     "ON CONFLICT DO NOTHING", (NOW, dev, source))


def _compress(conn) -> int:
    caggs = {r["view_name"]: r["materialization_hypertable_name"] for r in conn.execute(
        "SELECT view_name, materialization_hypertable_name FROM timescaledb_information.continuous_aggregates").fetchall()}
    done = 0
    for table, after in COMPRESS_AFTER.items():
        ht = caggs.get(table, table)
        chunks = conn.execute("SELECT format('%%I.%%I', chunk_schema, chunk_name) AS c FROM timescaledb_information.chunks "
                              "WHERE hypertable_name = %s AND range_end <= %s AND NOT is_compressed",
                              (ht, NOW - after)).fetchall()
        for c in chunks:
            conn.execute("SELECT compress_chunk(%s::regclass, true)", (c["c"],))
            done += 1
    return done


@pytest.fixture(scope="module")
def year_db(pg, role_passwords, cfg):
    import uuid

    from psycopg import sql
    from psycopg.rows import dict_row

    from dbtools import MIGRATIONS, admin_connect, role_connect, run_migrate_process

    name = "perf_chat_" + uuid.uuid4().hex[:8]
    with admin_connect(pg) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    env = {**os.environ, "DB_HOST": pg["host"], "DB_PORT": str(pg["port"]), "POSTGRES_DB": name, "POSTGRES_USER": pg["user"],
           "POSTGRES_PASSWORD": pg["password"], "APP_WRITER_PASSWORD": role_passwords["app_writer"],
           "APP_READER_PASSWORD": role_passwords["app_reader"], "APP_ANALYTICS_PASSWORD": role_passwords["app_analytics"],
           "APP_CHAT_PASSWORD": role_passwords["app_chat"], "APP_CHAT_SQL_PASSWORD": role_passwords["app_chat_sql"],
           "APP_CHAT_LOG_PASSWORD": role_passwords["app_chat_log"], "MIGRATIONS_DIR": str(MIGRATIONS), "DB_WAIT_S": "5"}
    try:
        result = run_migrate_process(env, timeout=300)
        assert result.returncode == 0, result.stderr
        admin = admin_connect(pg, name)
        admin.row_factory = dict_row
        # zadania polityk (retencja liczona od prawdziwego now(), odświeżanie w tle) wyłączone – kompresja ręcznie niżej
        admin.execute("SELECT alter_job(job_id, scheduled => false) FROM timescaledb_information.jobs WHERE job_id >= 1000")
        info: dict = {}
        tooldata._devices(admin)
        _step(info, "minuty energy_state_1m", _minutes, admin, cfg)
        _step(info, "doby energy_daily", _daily, admin)
        _step(info, "measurements co minutę", _measurements, admin)
        _step(info, "measurements co sekundę (31 dni)", _diagnostics, admin)
        _step(info, "odświeżenie agregatów", _aggregates, admin)
        _step(info, "stan pompy i zdarzenia", _condition_and_events, admin)
        t0 = time.perf_counter()
        info["chunks"] = _compress(admin)
        print(f"[perf] kompresja: {info['chunks']} chunków, {time.perf_counter() - t0:.0f} s", flush=True)
        admin.execute("ANALYZE")
        counts = {t: admin.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
                  for t in ("measurements", "energy_state_1m", "energy_daily", "energy_1m", "energy_1h", "pump_1m",
                            "anomaly_scores", "events")}
        size = admin.execute("SELECT pg_size_pretty(pg_database_size(current_database())) AS s").fetchone()["s"]
        print(f"[perf] zbiór: {counts}, baza {size}", flush=True)
        chat = role_connect(pg, name, "app_chat", role_passwords["app_chat"])
        chat.row_factory = dict_row
        yield admin, chat, counts
        chat.close()
        admin.close()
    finally:
        if not os.environ.get("AIP_PERF_KEEP"):
            with admin_connect(pg) as conn:
                conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


YEAR = {"kind": "range", "from": (START + timedelta(days=1)).date().isoformat(), "to": (NOW - timedelta(days=1)).date().isoformat()}
D92 = {"kind": "last_n_days", "n": 92}
D31 = {"kind": "last_n_days", "n": 31}

CALLS = [   # (opis, narzędzie, argumenty); T2 i T8 – najdłuższy dozwolony okres (minute_data_days = 92, katalog k1)
    ("T1 rok, wszystkie, doby energy_daily", "energy_summary", {"device": "all", "period": YEAR}),
    ("T1 rok, składniki ceny", "energy_summary", {"device": "all", "period": YEAR, "group_by": "component"}),
    ("T1 rok, podział na doby", "energy_summary", {"device": "all", "period": YEAR, "group_by": "day"}),
    ("T1 92 dni (minuty), podział na doby", "energy_summary", {"device": "all", "period": D92, "group_by": "day"}),
    ("T1 92 dni (minuty), zmiany", "energy_summary", {"device": "all", "period": D92, "group_by": "shift"}),
    ("T1 31 dni, godziny", "energy_summary", {"device": "all", "period": D31, "group_by": "hour"}),
    ("T1 listopad vs październik", "energy_summary", {"device": "all", "period": {"kind": "month", "date": "2026-11"},
                                                      "compare": "previous"}),
    ("T2 ranking energii, 92 dni", "ranking", {"measure": "energy", "period": D92}),
    ("T2 ranking biegu jałowego, 92 dni", "ranking", {"measure": "idle_cost", "period": D92}),
    ("T3 poza pracą, wszystkie, 92 dni", "idle_off_hours", {"device": "all", "period": D92}),
    ("T3 poza pracą, pakowaczka, 92 dni", "idle_off_hours", {"device": "sim_pakowaczka", "period": D92}),
    ("T4 stan wszystkich", "device_status", {"device": "all"}),
    ("T5 stany pasteryzatora, 92 dni", "state_periods", {"device": "sim_pasteryzator", "period": D92}),
    ("T5 praca pompy, 92 dni", "state_periods", {"device": PUMP, "period": D92}),
    ("T6 zdarzenia, rok", "events", {"period": YEAR}),
    ("T6 otwarte", "events", {"open_only": True}),
    ("T7 stan pompy, historia 366 dób", "pump_condition", {"device": PUMP, "history_days": 366}),
    ("T8 moc Findera, 92 dni", "measurement_stats", {"device": FINDER, "metric": "active_power", "period": D92}),
    ("T8 napięcie Findera, 92 dni, doby", "measurement_stats", {"device": FINDER, "metric": "voltage", "period": D92,
                                                             "group_by": "day"}),
    ("T8 napięcie poza pasmem, 92 dni", "measurement_stats", {"device": FINDER, "metric": "voltage", "agg": "outside_band",
                                                              "period": D92}),
    ("T8 energia bierna, 92 dni", "measurement_stats", {"device": FINDER, "metric": "reactive_energy", "agg": "sum",
                                                        "period": D92}),
    ("T8 moc wszystkich, 92 dni", "measurement_stats", {"device": "all", "metric": "active_power", "period": D92}),
    ("T8 temperatura łożyska pompy, 92 dni", "measurement_stats", {"device": PUMP, "metric": "bearing_temperature",
                                                                   "agg": "max", "period": D92}),
    ("T8 moc Findera teraz", "measurement_stats", {"device": FINDER, "metric": "active_power", "period": {"kind": "now"}}),
    ("T9 Finder, 31 dni surowych (kody)", "data_quality", {"device": FINDER, "period": D31}),
    ("T9 wszystkie, 31 dni surowych", "data_quality", {"device": "all", "period": D31}),
    ("T9 Finder, 90 dni (energy_daily)", "data_quality", {"device": FINDER, "period": {"kind": "last_n_days", "n": 90}}),
    ("T9 wszystkie, rok (energy_daily)", "data_quality", {"device": "all", "period": YEAR}),
    ("T10 CSV doby, rok", "csv_report", {"report": "energy_daily", "device": "all", "period": YEAR}),
    ("T10 CSV godziny, 31 dni", "csv_report", {"report": "energy_hourly", "device": "all", "period": D31}),
    ("T10 CSV napięcie godzinowo, 31 dni", "csv_report", {"report": "measurement_hourly", "device": FINDER,
                                                          "metric": "voltage", "period": D31}),
    ("T10 CSV pompa doby, 92 dni", "csv_report", {"report": "pump_daily", "device": PUMP, "period": D92}),
    ("T10 CSV zdarzenia, rok", "csv_report", {"report": "events", "device": "all", "period": YEAR}),
    ("T10 CSV stany, 92 dni", "csv_report", {"report": "state_periods", "device": "sim_pakowaczka", "period": D92}),
    ("T11 prognoza bieżący miesiąc", "energy_forecast", {"device": "all", "month": "current"}),
    ("T11 prognoza następny miesiąc", "energy_forecast", {"device": "all", "month": "next"}),
]


SLOW_STATEMENT_S = 0.5


def _timed_context(chat, cfg, log: list):
    """ToolContext, który mierzy każde zapytanie narzędzia (także to przerwane przez statement_timeout)."""
    from chat.tools import ToolContext

    class Timed(ToolContext):
        def query(self, sql, params=None):
            t0 = time.perf_counter()
            try:
                return super().query(sql, params)
            finally:
                log.append((time.perf_counter() - t0, " ".join(sql.split())[:160]))

    return Timed(chat, cfg, NOW)


def test_every_tool_call_on_a_year_of_data_stays_under_five_seconds(year_db, cfg):
    from chat import catalog
    from chat.tools import run

    _, chat, counts = year_db
    assert counts["energy_state_1m"] >= 5 * DAYS * 1440 * 0.99
    slow, failed, statuses = {}, {}, {}
    for label, tool, args in CALLS:
        validated = catalog.validate({"tool": tool, "args": args}, cfg.device_refs())
        times = []
        status = rows = None
        for _ in range(2):
            log: list = []
            t0 = time.perf_counter()
            try:
                result = run(_timed_context(chat, cfg, log), validated)
            except Exception as exc:          # noqa: BLE001 – przekroczenie statement_timeout albo błąd: zapis i dalej
                failed[label] = f"{type(exc).__name__}: {exc}"
                break
            finally:
                for seconds, sql in log:
                    if seconds >= SLOW_STATEMENT_S:
                        print(f"[perf]   zapytanie {seconds * 1000:.0f} ms: {sql}", flush=True)
            times.append(time.perf_counter() - t0)
            status, rows = result.status, len(result.rows)
        if label in failed:
            print(f"[perf] {label}: BŁĄD {failed[label]}", flush=True)
            continue
        print(f"[perf] {label}: status {status}, {rows} wierszy, pierwszy {times[0] * 1000:.0f} ms, "
              f"drugi {times[1] * 1000:.0f} ms", flush=True)
        if max(times) >= LIMIT_S:
            slow[label] = round(max(times), 2)
        if status != "ok":
            statuses[label] = status
    assert not failed, f"błędy: {failed}"
    assert not slow, f"wywołania >= {LIMIT_S} s: {slow}"
    assert not statuses, f"status inny niż ok: {statuses}"


def _explain(chat, sql_text: str, mode: str, args: tuple) -> str:
    """EXPLAIN ANALYZE zapytania przygotowanego (PREPARE) w danym trybie plan_cache_mode; parametry jako literały."""
    from psycopg import sql

    with chat.transaction():
        chat.execute(sql.SQL("SET LOCAL plan_cache_mode = {}").format(sql.Literal(mode)))
        chat.execute("PREPARE u1_probe (text, text, timestamptz, interval) AS " + sql_text)
        try:
            rows = chat.execute(sql.SQL("EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY ON) EXECUTE u1_probe ({})").format(
                sql.SQL(", ").join(sql.Literal(a) for a in args))).fetchall()
        finally:
            chat.execute("DEALLOCATE u1_probe")
    return "\n".join(r["QUERY PLAN"] for r in rows)


def test_t4_repeated_on_one_connection_and_generic_plan_u1(year_db, cfg):
    """E6 review k3/k7 U1: T4 „wszystkie” wykonuje LAST_READING_SQL 6 razy na wywołanie; psycopg przygotowuje zapytanie po 5
    wykonaniach, a PostgreSQL po 5 planach własnych może wybrać plan ogólny (k3: pierwsze wywołanie 58 ms, drugie 1515 ms).
    Pomiar: 5 wywołań T4 na jednym połączeniu (jak w usłudze czatu) + EXPLAIN planu ogólnego i własnego – czy plan ogólny
    wyklucza chunki przy starcie (ChunkAppend: „Chunks excluded during startup”)."""
    import re

    from chat import catalog
    from chat.tools import ToolContext, run
    from chat.tools.status import LAST_READING_SQL, LOOKBACK

    _, chat, _ = year_db
    validated = catalog.validate({"tool": "device_status", "args": {"device": "all"}}, cfg.device_refs())
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        run(ToolContext(chat, cfg, NOW), validated)
        times.append(time.perf_counter() - t0)
    print("[perf] U1 T4 wszystkie, 5 wywołań na jednym połączeniu: "
          + ", ".join(f"{t * 1000:.0f} ms" for t in times), flush=True)
    text = (LAST_READING_SQL.replace("%(device)s", "$1").replace("%(metric)s", "$2").replace("%(now)s", "$3")
            .replace("%(lookback)s", "$4"))
    plans = {}
    for mode in ("force_custom_plan", "force_generic_plan"):
        plan = _explain(chat, text, mode, (MIXER, "active_power", NOW, LOOKBACK))
        plans[mode] = plan
        chunks = len(set(re.findall(r"_hyper_\d+_\d+_chunk", plan)))
        excluded = re.findall(r"Chunks excluded during (?:startup|runtime): (\d+)", plan)
        exec_ms = re.findall(r"Execution Time: ([\d.]+) ms", plan)
        print(f"[perf] U1 {mode}: chunki w planie {chunks}, wykluczone przy starcie/w biegu {excluded}, "
              f"wykonanie {exec_ms} ms", flush=True)
    print("[perf] U1 plan ogólny:\n" + "\n".join(plans["force_generic_plan"].splitlines()[:60]), flush=True)
    assert max(times) < LIMIT_S
