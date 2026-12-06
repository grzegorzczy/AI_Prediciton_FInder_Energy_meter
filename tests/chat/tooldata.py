"""Dane testowe narzędzi czatu (k3): deterministyczne minuty `energy_state_1m` (jak po analityce), doby `energy_daily`
(liczone SQL-em analityki z tych minut), pomiary pompy i ostatnie odczyty w `measurements`, zdarzenia `events`.

Zegar zamrożony: NOW = środa 2.12.2026 10:17:30 (Europe/Warsaw). Analityka policzyła minuty do 10:15 włącznie (minuta 10:16
jeszcze nie) – jak na produkcji z opóźnieniem. Zakres danych od 20.10.2026 00:00: obejmuje dobę 25 h (25.10), cały listopad
ze świętem 11.11 i 1.12 (stawki tymczasowe od 1.12).
Specjalne fragmenty (sprawdzane w testach):
  * sim_pakowaczka 20.11 08:00–09:30 – brak danych (pokrycie < 100 %, „brak danych ≠ zero”), w dni robocze 22:00–22:29
    zostawiona na biegu jałowym po zmianie (poza pracą, „zostawione”);
  * finder_7m24_1 30.11 12:00–12:59 – minuty częściowe (40 próbek), 1.12 03:00–03:39 – błąd licznika (meter_status ≠ 0).
Liczniki trójfazowe symulatora i Finder (stałe 7 W) dostają różne moce, żeby ranking miał jednoznaczną kolejność.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg

from dbtools import REPO

TZ = ZoneInfo("Europe/Warsaw")
UTC = ZoneInfo("UTC")
NOW = datetime(2026, 12, 2, 10, 17, 30, tzinfo=TZ)
START = datetime(2026, 10, 20, 0, 0, tzinfo=TZ)
COMPUTED_END = datetime(2026, 12, 2, 10, 16, tzinfo=TZ)        # wyłącznie: ostatnia policzona minuta 10:15
PUMP_FROM = datetime(2026, 11, 28, 0, 0, tzinfo=TZ)

# id → (moc pracy W, moc biegu jałowego W, moc postoju W)
METERS = {
    "sim_pasteryzator": (8000.0, 1500.0, 120.0),
    "sim_chlodnia": (5000.0, 2000.0, 900.0),
    "sim_mieszalnik": (11000.0, 2500.0, 60.0),
    "sim_pakowaczka": (4000.0, 1200.0, 80.0),
    "finder_7m24_1": (7.0, 7.0, 7.0),
}
PUMP = "sim_pump_p101"
PROVISIONAL_FROM = date(2026, 12, 1)

MINUTES_SQL = """
WITH g AS (
    SELECT b AS bucket, b AT TIME ZONE 'Europe/Warsaw' AS lt
    FROM generate_series(%(start)s::timestamptz, %(end)s::timestamptz - INTERVAL '1 minute', INTERVAL '1 minute') b
), c AS (
    SELECT bucket, lt, lt::date AS local_day, extract(isodow FROM lt)::int AS dow, extract(hour FROM lt)::int AS h,
           extract(minute FROM lt)::int AS mi, (lt::date = ANY(%(holidays)s::date[])) AS hol
    FROM g
), d AS (
    SELECT *, CASE WHEN hol OR dow = 7 THEN 'sunday_holiday' WHEN dow = 6 THEN 'saturday' ELSE 'workday' END AS day_type,
           CASE WHEN NOT hol AND dow <= 6 AND h >= 6 AND h < 14 THEN 'I'
                WHEN NOT hol AND dow <= 5 AND h >= 14 AND h < 22 THEN 'II' END AS shift
    FROM c
), e AS (
    SELECT *, CASE WHEN shift IS NULL THEN 'off_hours' WHEN h = 10 AND mi < 15 THEN 'break' ELSE 'work' END AS time_category,
           CASE WHEN (h >= 7 AND h < 13) OR (h >= 16 AND h < 21) THEN 'peak' ELSE 'offpeak' END AS zone,
           (%(device)s::text = 'sim_pakowaczka' AND lt >= '2026-11-20 08:00' AND lt < '2026-11-20 09:30') AS gap,
           (%(device)s::text = 'finder_7m24_1' AND lt >= '2026-12-01 03:00' AND lt < '2026-12-01 03:40') AS meter_err,
           (%(device)s::text = 'finder_7m24_1' AND lt >= '2026-11-30 12:00' AND lt < '2026-11-30 13:00') AS partial
    FROM d
), s AS (
    SELECT *, CASE WHEN gap OR meter_err THEN 0 WHEN partial THEN 40 ELSE 60 END AS samples,
           CASE WHEN gap OR meter_err THEN 'no_data'
                WHEN %(device)s::text = 'finder_7m24_1' THEN 'off'
                WHEN time_category = 'work' AND mi >= 50 THEN 'idle'
                WHEN time_category IN ('work', 'break') THEN 'run'
                WHEN %(device)s::text = 'sim_pakowaczka' AND day_type = 'workday' AND h = 22 AND mi < 30 THEN 'idle'
                ELSE 'off' END AS state
    FROM e
), p AS (
    SELECT *, CASE WHEN samples = 0 THEN NULL
                   WHEN state = 'run' THEN %(p_run)s * (0.9 + 0.2 * ((extract(epoch FROM bucket)::bigint / 60) %% 7) / 6.0)
                   WHEN state = 'idle' THEN %(p_idle)s ELSE %(p_off)s END AS pw,
           CASE WHEN zone = 'peak' THEN 0.95 ELSE 0.62 END AS price,
           CASE WHEN zone = 'peak' THEN 0.55 ELSE 0.35 END AS price_energy
    FROM s
)
INSERT INTO energy_state_1m (bucket, device_id, local_day, state, time_category, shift, day_type, zone, samples, coverage,
                             meter_error_s, gap_s, power_avg_w, energy_wh, idle_waste, price_zl_kwh, price_components,
                             price_provisional, cost_zl, config_version)
SELECT bucket, %(device)s, local_day, state, time_category, shift, day_type, zone, samples, samples / 60.0,
       CASE WHEN meter_err THEN 60 ELSE 0 END, CASE WHEN meter_err THEN 0 ELSE 60 - samples END,
       pw, pw * samples / 3600.0, (state = 'idle' AND time_category = 'work'),
       price, jsonb_build_object('energy', price_energy, 'distribution', price - price_energy),
       local_day >= %(provisional_from)s, pw * samples / 3600.0 / 1000.0 * price, 'test'
FROM p
"""

PUMP_SQL = """
INSERT INTO measurements (time, device_id, metric, value, unit, source)
SELECT b + INTERVAL '30 seconds', %(device)s, m.metric,
       CASE WHEN run THEN m.v_run ELSE m.v_off END, m.unit, 'sim'
FROM (SELECT b, (extract(isodow FROM b AT TIME ZONE 'Europe/Warsaw') <= 5
                 AND extract(hour FROM b AT TIME ZONE 'Europe/Warsaw') BETWEEN 6 AND 21) AS run
      FROM generate_series(%(start)s::timestamptz, %(end)s::timestamptz - INTERVAL '1 minute', INTERVAL '1 minute') b) g,
     (VALUES ('speed', 2900.0, 0.0, 'rpm'), ('vibration_rms', 2.1, 0.1, 'mm/s'), ('bearing_temperature', 61.0, 24.0, '°C'),
             ('flow', 40.0, 0.0, 'm³/h'), ('motor_current', 18.0, 0.0, 'A')) AS m(metric, v_run, v_off, unit)
"""

EVENTS = [   # (device, category, kind, severity, opened, closed, transitions)
    (PUMP, "machine", "vibration", "warning", "2026-11-25 08:00", None, 2),
    ("finder_7m24_1", "data", "meter_errors", "warning", "2026-12-01 03:05", "2026-12-01 03:45", 1),
    ("sim_pakowaczka", "data", "idle_waste", "info", "2026-11-30 10:00", "2026-11-30 11:00", 1),
    (PUMP, "machine", "trend", "alarm", "2026-11-01 06:00", "2026-11-10 12:00", 3),
    (PUMP, "machine", "anomaly", "info", "2026-12-02 09:00", None, 1),
    (PUMP, "machine", "temperature", "warning", "2026-12-02 11:00", None, 1),      # po NOW – narzędzie go nie widzi
    ("sim_mieszalnik", "data", "plc_offline", "critical", "2026-10-28 23:00", "2026-11-02 01:00", 1),
]


def _devices(conn) -> None:
    sys.path.insert(0, str(REPO / "services" / "chat" / "src"))
    from chat.config import load_config

    cfg = load_config(REPO / "config" / "chat.yaml", REPO / "config" / "devices.yaml", REPO / "config" / "site.yaml")
    for d in cfg.devices.values():
        site_line = ("zaklad1", "linia1") if d.source == "real" else ("zaklad1", "linia2")
        conn.execute("INSERT INTO devices (device_id, name, site, line, kind, source, meta) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                     "ON CONFLICT (device_id) DO NOTHING",
                     (d.id, d.name, *site_line, d.kind, d.source, json.dumps({"poll_interval_s": 1.0})))
    return cfg


def _energy_daily(conn, devices: list[str]) -> None:
    sys.path.insert(0, str(REPO / "services" / "analytics" / "src"))
    from analytics.store import UPSERT_DAY

    day = START.date()
    while day <= NOW.date():
        start = datetime.combine(day, datetime.min.time(), tzinfo=TZ)
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=TZ)
        seconds = int((end.astimezone(UTC) - start.astimezone(UTC)).total_seconds())
        for dev in devices:
            conn.execute(UPSERT_DAY, {"device": dev, "start": start, "end": end, "day": day, "day_seconds": seconds,
                                      "closed": end <= NOW, "shifts": dev != "finder_7m24_1"})
        day += timedelta(days=1)


def seed(conn) -> None:
    cfg = _devices(conn)
    holidays = sorted(cfg.holidays)
    for dev, (p_run, p_idle, p_off) in METERS.items():
        conn.execute(MINUTES_SQL, {"start": START, "end": COMPUTED_END, "holidays": holidays, "device": dev,
                                   "p_run": p_run, "p_idle": p_idle, "p_off": p_off, "provisional_from": PROVISIONAL_FROM})
    _energy_daily(conn, list(METERS))
    conn.execute(PUMP_SQL, {"device": PUMP, "start": PUMP_FROM, "end": COMPUTED_END})
    for attempt in range(10):                  # zadanie polityki w tle może akurat odświeżać (jak dbtools.refresh_all)
        try:
            conn.execute("CALL refresh_continuous_aggregate('pump_1m', %s, %s)", (PUMP_FROM, NOW + timedelta(minutes=1)))
            break
        except psycopg.errors.LockNotAvailable:
            if attempt == 9:
                raise
            time.sleep(1)
    # ostatnie odczyty liczników (T4: wiek ostatniego odczytu); mieszalnik – 20 min temu
    for dev in METERS:
        last = NOW - (timedelta(minutes=20) if dev == "sim_mieszalnik" else timedelta(seconds=3))
        source = "real" if dev == "finder_7m24_1" else "sim"
        conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) "
                     "SELECT %s - g * INTERVAL '1 second', %s, 'active_power', 100, 'W', %s FROM generate_series(0, 59) g",
                     (last, dev, source))
    conn.execute("INSERT INTO measurements (time, device_id, metric, value, unit, source) VALUES "
                 "(%s, 'finder_7m24_1', 'meter_status', 0, '', 'real')", (NOW - timedelta(seconds=3),))
    for dev, cat, kind, sev, opened, closed, trans in EVENTS:
        o = datetime.fromisoformat(opened).replace(tzinfo=TZ)
        c = datetime.fromisoformat(closed).replace(tzinfo=TZ) if closed else None
        details = {"transitions": [{"severity": sev}] * trans}
        if c:
            details["close_reason"] = "recovered"
        conn.execute("INSERT INTO events (device_id, category, kind, severity, opened_at, updated_at, closed_at, value_worst, "
                     "threshold, unit, message, details, config_version) VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 1, '', %s, %s, 'test')",
                     (dev, cat, kind, sev, o, c or o, c, f"test {kind}", json.dumps(details)))
