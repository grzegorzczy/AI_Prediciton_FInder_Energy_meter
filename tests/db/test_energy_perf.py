"""Pomiar K6-U4 (k7): widoki *_calc na roku danych syntetycznych. Uruchamiany tylko przez tests/run-perf.sh (AIP_PERF=1).

Próg zakresu k7: typowe zapytania Grafany (24 h z energy_1m_calc, 30 dni z energy_1h_calc, energy_daily_check) < 1 s.
Zbiór danych: dbtools.build_year (jeden wiersz na minutę na metrykę, bez interpolacji; opis ograniczeń w docs/handoff/e2-k7-report.md).
"""
from __future__ import annotations

import os
import statistics
import time

import pytest

from dbtools import (METER, PERF_METRICS, admin_connect, build_year, expand_grafana_macros, refresh_all, seed_devices)

pytestmark = [
    pytest.mark.perf,
    pytest.mark.skipif(os.environ.get("AIP_PERF") != "1", reason="pomiar wydajności: tests/run-perf.sh"),
]

LIMIT_S = 1.0
DAYS = int(os.environ.get("AIP_PERF_DAYS", "365"))

BOUNDED_DELTA = """
WITH prev AS (
    SELECT bucket, import_last FROM energy_1m
    WHERE device_id = %(d)s AND bucket < now() - interval '{span}' AND bucket >= now() - interval '{span}' - interval '3 days'
      AND import_last IS NOT NULL ORDER BY bucket DESC LIMIT 1),
r AS (
    SELECT bucket, import_first, import_last, active_power_n, active_power_sum FROM energy_1m
    WHERE device_id = %(d)s AND bucket >= now() - interval '{span}'),
u AS (
    SELECT bucket, import_first, import_last, active_power_n, active_power_sum, false AS pre FROM r
    UNION ALL SELECT bucket, import_last, import_last, NULL, NULL, true FROM prev),
w AS (SELECT u.*, lag(import_last) OVER (ORDER BY bucket) AS prev_import_last FROM u WHERE import_last IS NOT NULL)
SELECT bucket, active_power_sum / 60.0 / 60.0 AS energy_integral_wh, least(1.0, active_power_n * 60.0 / 60.0) AS coverage,
       CASE WHEN prev_import_last IS NULL THEN import_last - import_first WHEN import_last < prev_import_last THEN import_last
            ELSE import_last - prev_import_last END AS energy_import_delta_wh
FROM w WHERE NOT pre ORDER BY bucket
"""

# Zapytania, których czas MUSI mieścić się w progu. Przyrost minutowy panele liczą LAG w zapytaniu z zapasem 3 dni (wynik K6-U4).
QUERIES = {
    "minuty 24 h, LAG w zapytaniu z zapasem": BOUNDED_DELTA.format(span="24 hours"),
    "minuty 7 dni, LAG w zapytaniu z zapasem": BOUNDED_DELTA.format(span="7 days"),
    "energy_1m 24 h (całka bez przyrostu)": (
        "SELECT bucket, active_power_sum / 60.0 / 60.0 AS energy_integral_wh, active_power_n FROM energy_1m "
        "WHERE device_id = %(d)s AND bucket >= now() - interval '24 hours' ORDER BY bucket"),
    "energy_1h_calc 30 dni": (
        "SELECT bucket, energy_integral_wh, coverage, energy_import_delta_wh FROM energy_1h_calc "
        "WHERE device_id = %(d)s AND bucket >= now() - interval '30 days' ORDER BY bucket"),
    "energy_1h_calc rok": (
        "SELECT bucket, energy_integral_wh, coverage, energy_import_delta_wh FROM energy_1h_calc "
        "WHERE device_id = %(d)s ORDER BY bucket"),
    "energy_daily_check rok": "SELECT * FROM energy_daily_check WHERE device_id = %(d)s ORDER BY day",
    # E4-k2 (K6-U4): zamiennik widoku energy_1m_calc – LAG tylko w zakresie z zapasem do ostatniego odczytu licznika
    "energy_1m_calc_range 24 h": (
        "SELECT bucket, energy_integral_wh, coverage, energy_import_delta_wh "
        "FROM energy_1m_calc_range(now() - interval '24 hours', now(), %(d)s)"),
    "energy_1m_calc_range 7 dni": (
        "SELECT bucket, energy_integral_wh, coverage, energy_import_delta_wh "
        "FROM energy_1m_calc_range(now() - interval '7 days', now(), %(d)s)"),
    "energy_1m_calc_range 24 h, wszystkie urządzenia": (
        "SELECT bucket, energy_integral_wh, coverage, energy_import_delta_wh "
        "FROM energy_1m_calc_range(now() - interval '24 hours', now()) WHERE %(d)s::text IS NOT NULL"),
    "reactive_1h_calc_range 30 dni": (
        "SELECT bucket, reactive_pos_integral_varh, reactive_neg_integral_varh, coverage "
        "FROM reactive_1h_calc_range(now() - interval '30 days', now(), %(d)s)"),
    "reactive_1h_calc_range 30 dni, wszystkie urządzenia": (
        "SELECT bucket, reactive_pos_integral_varh, coverage "
        "FROM reactive_1h_calc_range(now() - interval '30 days', now()) WHERE %(d)s::text IS NOT NULL"),
    "energy_daily_check 30 dni": (
        "SELECT * FROM energy_daily_check WHERE device_id = %(d)s AND day >= current_date - 30 ORDER BY day"),
}

# Tylko informacyjnie (bez progu): widok minutowy liczy LAG nad całym agregatem, więc filtr po bucket go nie skraca.
# Na roku danych ok. 17 s (a app_reader ma statement_timeout 10 s), dlatego panele go nie używają.
INFORMATIONAL = {
    "reactive_1h_calc 30 dni (widok, bez progu)": (
        "SELECT bucket, reactive_pos_integral_varh, coverage FROM reactive_1h_calc "
        "WHERE device_id = %(d)s AND bucket >= now() - interval '30 days' ORDER BY bucket"),
    "energy_1m_calc 24 h (widok, bez progu)": (
        "SELECT bucket, energy_integral_wh, coverage, energy_import_delta_wh FROM energy_1m_calc "
        "WHERE device_id = %(d)s AND bucket >= now() - interval '24 hours' ORDER BY bucket"),
}


@pytest.fixture(scope="module")
def year(pg, request):
    """Jedna baza z rokiem danych dla całego modułu (migracje, dane, odświeżenie agregatów)."""
    import subprocess
    import sys
    import uuid

    from psycopg import sql

    from dbtools import MIGRATIONS, run_migrate_process

    name = "perf_" + uuid.uuid4().hex[:8]
    env_pw = os.environ["POSTGRES_PASSWORD"]
    with admin_connect(pg) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    env = {**os.environ, "DB_HOST": pg["host"], "DB_PORT": str(pg["port"]), "POSTGRES_DB": name,
           "POSTGRES_USER": pg["user"], "POSTGRES_PASSWORD": env_pw, "APP_WRITER_PASSWORD": "perf-writer",
           "APP_READER_PASSWORD": "perf-reader", "APP_ANALYTICS_PASSWORD": "perf-analytics",
           "MIGRATIONS_DIR": str(MIGRATIONS), "DB_WAIT_S": "5"}
    assert run_migrate_process(env, timeout=300).returncode == 0                         # K1R-U1
    conn = admin_connect(pg, name)
    seed_devices(conn, poll_interval_s=60.0)
    t0 = time.perf_counter()
    info = build_year(conn, DAYS)
    info["load_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    refresh_all(conn)
    info["refresh_s"] = time.perf_counter() - t0
    info["db"] = name
    info["m_rows"] = conn.execute("SELECT count(*) FROM energy_1m").fetchone()[0]
    info["h_rows"] = conn.execute("SELECT count(*) FROM energy_1h").fetchone()[0]
    info["size"] = conn.execute("SELECT pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
    conn.execute("ANALYZE")
    print(f"\n[perf] zbiór: {info['rows']} wierszy surowych, {info['m_rows']} wiaderek energy_1m, {info['h_rows']} energy_1h, "
          f"baza {info['size']}; ładowanie {info['load_s']:.0f} s, pierwsze odświeżenie agregatów {info['refresh_s']:.0f} s")
    yield conn, info
    conn.close()
    if os.environ.get("AIP_PERF_KEEP"):
        print(f"[perf] baza {name} zostaje (AIP_PERF_KEEP)")
        return
    with admin_connect(pg) as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def timed(conn, query, runs=3):
    times = []
    rows = 0
    for _ in range(runs):
        t0 = time.perf_counter()
        rows = len(conn.execute(query, {"d": METER}).fetchall())
        times.append(time.perf_counter() - t0)
    return times[0], statistics.median(times), rows


def test_calc_views_on_a_year_of_data_stay_under_a_second(year):
    conn, info = year
    assert info["m_rows"] >= DAYS * 1440 * 0.9, "agregat minutowy powinien mieć wiaderko na prawie każdą minutę"
    results = {}
    for name, query in QUERIES.items():
        cold, median, rows = timed(conn, query)
        results[name] = (cold, median, rows)
        print(f"[perf] {name}: {rows} wierszy, pierwszy przebieg {cold * 1000:.0f} ms, mediana {median * 1000:.0f} ms")
    if os.environ.get("AIP_PERF_INFO"):
        for name, query in INFORMATIONAL.items():
            cold, median, rows = timed(conn, query, runs=1)
            print(f"[perf] {name}: {rows} wierszy, {cold * 1000:.0f} ms")
    slow = {n: r[1] for n, r in results.items() if r[1] >= LIMIT_S}
    assert not slow, f"zapytania >= {LIMIT_S} s (mediana): {slow}"


# --- zapytania paneli Grafany na roku danych (k7): jakość i energia < 1 s, „na żywo” na dobie danych sekundowych ---------------

DASH_SPECS = {                      # dashboard: zakresy [dni]
    "jakosc": [1, 7, 30, 365],
    "energia": [1, 7, 30, 365],
    "przeglad": [1],
    "diagnostyka": [1],
}
PANEL_LIMIT_S = 1.0


def _dashboards():
    import json
    from pathlib import Path

    directory = Path(os.environ.get("REPO_DIR", "/repo")) / "grafana" / "dashboards"
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*.json"))}


def _substitute(sql: str) -> str:
    for name, value in {"u_nom": "230", "u_band_pct": "10", "f_nom": "50", "f_band_hz": "0.2", "stale_s": "10"}.items():
        sql = sql.replace("$" + name, value)
    return sql.replace("$device", METER)


def _run_panels(conn, names_and_days):
    from datetime import datetime, timedelta, timezone

    end = datetime.now(timezone.utc)
    slow, lines = {}, []
    dashes = _dashboards()
    for name, days_list in names_and_days.items():
        for days in days_list:
            start = end - (timedelta(days=days) if isinstance(days, int) else days)
            for panel in dashes[name]["panels"]:
                for target in panel.get("targets", []):
                    sql = expand_grafana_macros(_substitute(target["rawSql"]), start, end)
                    times = []
                    for _ in range(2):
                        t0 = time.perf_counter()
                        rows = len(conn.execute(sql).fetchall())
                        times.append(time.perf_counter() - t0)
                    best = min(times)
                    lines.append(f"[perf] {name} / {panel['title']} / {days}: {rows} wierszy, {best * 1000:.0f} ms")
                    if best >= PANEL_LIMIT_S:
                        slow[f"{name}/{panel['title']}/{days}"] = round(best, 2)
    print(chr(10) + chr(10).join(lines))
    return slow


def test_panel_queries_on_a_year_stay_under_a_second(year):
    conn, _ = year
    slow = _run_panels(conn, DASH_SPECS)
    assert not slow, f"zapytania paneli >= {PANEL_LIMIT_S} s na roku danych: {slow}"


def test_live_panels_on_a_day_of_one_second_data_stay_under_a_second(year):
    from datetime import timedelta

    conn, _ = year
    for metric, (expr, unit) in {k: v for k, v in PERF_METRICS.items()
                                 if k in ("active_power", "reactive_power", "apparent_power", "voltage", "current",
                                          "power_factor", "frequency")}.items():
        conn.execute(
            "INSERT INTO measurements (time, device_id, metric, value, unit, source) "
            f"SELECT t, %s, %s, ({expr.replace('g / ', 'extract(epoch FROM t) / ')})::float8, %s, 'real' "
            "FROM generate_series(now() - interval '24 hours' + interval '500 milliseconds', now(), interval '1 second') AS t "
            "ON CONFLICT DO NOTHING", (METER, metric, unit))
    slow = _run_panels(conn, {"na-zywo": [timedelta(minutes=15), timedelta(hours=6), timedelta(hours=24)]})
    assert not slow, f"panele „na żywo” >= {PANEL_LIMIT_S} s na dobie danych sekundowych: {slow}"
