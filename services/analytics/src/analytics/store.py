"""Dostęp do bazy dla usługi analytics (rola app_analytics: odczyt źródeł, zapis tylko do energy_state_1m, energy_daily, tariffs)."""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import date, datetime, timezone

import psycopg
from psycopg.types.json import Jsonb

from .compute import MinuteInput, day_bounds
from .config import AnalyticsConfig

LOG = logging.getLogger("analytics.store")

MINUTE_COLUMNS = ("bucket", "device_id", "local_day", "state", "time_category", "shift", "day_type", "zone", "samples",
                  "coverage", "meter_error_s", "gap_s", "power_avg_w", "energy_wh", "idle_waste", "price_zl_kwh",
                  "price_components", "price_provisional", "cost_zl", "config_version")
UPSERT_MINUTES = (
    f"INSERT INTO energy_state_1m ({', '.join(MINUTE_COLUMNS)}) VALUES ({', '.join('%(' + c + ')s' for c in MINUTE_COLUMNS)}) "
    "ON CONFLICT (device_id, bucket) DO UPDATE SET "
    + ", ".join(f"{c} = EXCLUDED.{c}" for c in MINUTE_COLUMNS if c not in ("bucket", "device_id"))
    + ", computed_at = now() WHERE ("
    + ", ".join(f"energy_state_1m.{c}" for c in MINUTE_COLUMNS if c not in ("bucket", "device_id"))
    + ") IS DISTINCT FROM ("
    + ", ".join(f"EXCLUDED.{c}" for c in MINUTE_COLUMNS if c not in ("bucket", "device_id"))
    + ")"
)

# Doba z minut energy_state_1m (K0-D1, K0-U6, K0-U8). Pokrycie = sekundy z próbką / długość doby lokalnej; szacunek tylko ≥ 0,5.
# Poza pracą i moc bazowa tylko dla urządzeń `shifts` (parametr %(shifts)s); doba bez minut (np. po retencji) – bez zapisu.
# Szacunek z uzupełnieniem tylko dla doby zamkniętej (%(closed)s, W2 review k3): dla bieżącej byłby prognozą do końca doby.
UPSERT_DAY = """
WITH m AS (
    SELECT * FROM energy_state_1m WHERE device_id = %(device)s AND bucket >= %(start)s AND bucket < %(end)s
), comp AS (
    SELECT jsonb_object_agg(key, cost) AS by_component FROM (
        SELECT c.key, sum(m.energy_wh / 1000.0 * c.value::float8) AS cost
        FROM m, jsonb_each_text(m.price_components) c WHERE m.energy_wh IS NOT NULL GROUP BY c.key) x
), agg AS (
    SELECT count(*) AS minutes,
           least(1.0, sum(coverage * 60.0) / %(day_seconds)s) AS coverage,
           sum(meter_error_s) AS meter_error_s, sum(gap_s) AS gap_s,
           sum(energy_wh) AS energy_wh, sum(cost_zl) AS cost_zl,
           jsonb_build_object('off', count(*) FILTER (WHERE state = 'off'), 'idle', count(*) FILTER (WHERE state = 'idle'),
                              'run', count(*) FILTER (WHERE state = 'run'), 'no_data', count(*) FILTER (WHERE state = 'no_data'))
               AS state_minutes,
           jsonb_strip_nulls(jsonb_build_object(
               'off', sum(energy_wh) FILTER (WHERE state = 'off'), 'idle', sum(energy_wh) FILTER (WHERE state = 'idle'),
               'run', sum(energy_wh) FILTER (WHERE state = 'run'), 'no_data', sum(energy_wh) FILTER (WHERE state = 'no_data')))
               AS energy_by_state_wh,
           jsonb_strip_nulls(jsonb_build_object(
               'off', sum(cost_zl) FILTER (WHERE state = 'off'), 'idle', sum(cost_zl) FILTER (WHERE state = 'idle'),
               'run', sum(cost_zl) FILTER (WHERE state = 'run'), 'no_data', sum(cost_zl) FILTER (WHERE state = 'no_data')))
               AS cost_by_state_zl,
           count(*) FILTER (WHERE idle_waste) AS idle_waste_min,
           sum(energy_wh) FILTER (WHERE idle_waste) AS idle_waste_wh, sum(cost_zl) FILTER (WHERE idle_waste) AS idle_waste_zl,
           sum(energy_wh) FILTER (WHERE time_category = 'off_hours' AND state = 'off') AS standby_wh,
           sum(cost_zl)   FILTER (WHERE time_category = 'off_hours' AND state = 'off') AS standby_zl,
           sum(energy_wh) FILTER (WHERE time_category = 'off_hours' AND state IN ('idle', 'run')) AS left_on_wh,
           sum(cost_zl)   FILTER (WHERE time_category = 'off_hours' AND state IN ('idle', 'run')) AS left_on_zl,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY power_avg_w)
               FILTER (WHERE time_category = 'off_hours' AND state <> 'no_data') AS base_power_w,
           bool_or(price_provisional) AS provisional,
           CASE WHEN count(DISTINCT config_version) > 1 THEN 'mixed' ELSE min(config_version) END AS config_version
    FROM m
)
INSERT INTO energy_daily (local_day, device_id, day_seconds, minutes, coverage, meter_error_s, gap_s, energy_wh, cost_zl,
                          energy_estimate_wh, cost_estimate_zl, state_minutes, energy_by_state_wh, cost_by_state_zl,
                          cost_by_component_zl, idle_waste_min, idle_waste_wh, idle_waste_zl, off_hours_standby_wh,
                          off_hours_standby_zl, off_hours_left_on_wh, off_hours_left_on_zl, base_power_w, price_provisional,
                          config_version)
SELECT %(day)s, %(device)s, %(day_seconds)s, a.minutes, a.coverage, a.meter_error_s, a.gap_s, a.energy_wh, a.cost_zl,
       CASE WHEN %(closed)s AND a.coverage >= 0.5 AND a.energy_wh IS NOT NULL THEN a.energy_wh / a.coverage END,
       CASE WHEN %(closed)s AND a.coverage >= 0.5 AND a.cost_zl IS NOT NULL THEN a.cost_zl / a.coverage END,
       a.state_minutes, a.energy_by_state_wh, a.cost_by_state_zl, COALESCE(comp.by_component, '{}'::jsonb),
       a.idle_waste_min, a.idle_waste_wh, a.idle_waste_zl,
       CASE WHEN %(shifts)s THEN a.standby_wh END, CASE WHEN %(shifts)s THEN a.standby_zl END,
       CASE WHEN %(shifts)s THEN a.left_on_wh END, CASE WHEN %(shifts)s THEN a.left_on_zl END,
       CASE WHEN %(shifts)s THEN a.base_power_w END, a.provisional, a.config_version
FROM agg a, comp
WHERE a.minutes > 0
ON CONFLICT (device_id, local_day) DO UPDATE SET
    day_seconds = EXCLUDED.day_seconds, minutes = EXCLUDED.minutes, coverage = EXCLUDED.coverage,
    meter_error_s = EXCLUDED.meter_error_s, gap_s = EXCLUDED.gap_s, energy_wh = EXCLUDED.energy_wh, cost_zl = EXCLUDED.cost_zl,
    energy_estimate_wh = EXCLUDED.energy_estimate_wh, cost_estimate_zl = EXCLUDED.cost_estimate_zl,
    state_minutes = EXCLUDED.state_minutes, energy_by_state_wh = EXCLUDED.energy_by_state_wh,
    cost_by_state_zl = EXCLUDED.cost_by_state_zl, cost_by_component_zl = EXCLUDED.cost_by_component_zl,
    idle_waste_min = EXCLUDED.idle_waste_min, idle_waste_wh = EXCLUDED.idle_waste_wh, idle_waste_zl = EXCLUDED.idle_waste_zl,
    off_hours_standby_wh = EXCLUDED.off_hours_standby_wh, off_hours_standby_zl = EXCLUDED.off_hours_standby_zl,
    off_hours_left_on_wh = EXCLUDED.off_hours_left_on_wh, off_hours_left_on_zl = EXCLUDED.off_hours_left_on_zl,
    base_power_w = EXCLUDED.base_power_w, price_provisional = EXCLUDED.price_provisional,
    config_version = EXCLUDED.config_version, computed_at = now()
"""


class StoreUnavailable(Exception):
    """Baza niedostępna lub bez schematu 015 – stan do ponawiania, nie powód zakończenia procesu."""


class Store:
    def __init__(self, conninfo: dict):
        self._conninfo = conninfo
        self._conn: psycopg.Connection | None = None

    def conn(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed:
            try:
                self._conn = psycopg.connect(**self._conninfo, autocommit=True, connect_timeout=5,
                                             application_name="aip-analytics")
            except psycopg.Error as exc:
                raise StoreUnavailable(str(exc).strip().splitlines()[-1] if str(exc).strip() else type(exc).__name__) from None
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def check_schema(self) -> None:
        try:
            self.conn().execute("SELECT 1 FROM energy_state_1m LIMIT 0")
        except psycopg.Error as exc:
            self.close()
            raise StoreUnavailable(f"brak schematu 015 lub uprawnień: {str(exc).strip().splitlines()[0]}") from None

    @contextmanager
    def day_lock(self, device_id: str, day: date):
        """K3R-U1: transakcja z blokadą doradczą (doba lokalna × urządzenie), wspólna dla pętli usługi i CLI recompute.
        Drugi proces czeka (najwyżej lock_timeout roli, 10 s) – porcja trwa ułamki sekundy; blokada znika z końcem transakcji."""
        with self.conn().transaction():
            self.conn().execute("SELECT pg_advisory_xact_lock(hashtext(%s), %s)", (device_id, day.toordinal()))
            yield

    def device_meta(self, device_ids: list[str]) -> dict[str, dict]:
        """device_id -> {enabled, poll_interval_s} dla urządzeń z configu analityki (meta synchronizuje ingest)."""
        rows = self.conn().execute(
            "SELECT device_id, enabled, (meta ->> 'poll_interval_s')::float8 FROM devices WHERE device_id = ANY(%s)",
            (device_ids,)).fetchall()
        return {d: {"enabled": e, "poll_interval_s": p} for d, e, p in rows}

    def first_bucket(self, device_id: str) -> datetime | None:
        return self.conn().execute("SELECT min(bucket) FROM energy_1m WHERE device_id = %s", (device_id,)).fetchone()[0]

    def last_computed(self, device_id: str) -> datetime | None:
        return self.conn().execute("SELECT max(bucket) FROM energy_state_1m WHERE device_id = %s", (device_id,)).fetchone()[0]

    def stored_versions(self) -> list[str]:
        """Wersje configu ostatnich wyników (D3: zmiana configu bez recompute = WARNING)."""
        rows = self.conn().execute(
            "SELECT DISTINCT config_version FROM energy_state_1m WHERE bucket > now() - interval '1 day'").fetchall()
        return [r[0] for r in rows]

    def minute_inputs(self, device_id: str, start: datetime, end: datetime) -> dict[datetime, MinuteInput]:
        rows = self.conn().execute(
            "SELECT bucket, active_power_n, active_power_sum, meter_error_seconds FROM energy_1m "
            "WHERE device_id = %s AND bucket >= %s AND bucket < %s", (device_id, start, end)).fetchall()
        out = {}
        for b, n, s, e in rows:
            b = b.astimezone(timezone.utc)
            out[b] = MinuteInput(b, int(n or 0), float(s or 0.0), int(e or 0))
        return out

    def write_minutes(self, rows: list[dict]) -> None:
        if not rows:
            return
        params = [{**r, "price_components": Jsonb(r["price_components"])} for r in rows]
        with self.conn().transaction():
            with self.conn().cursor() as cur:
                cur.executemany(UPSERT_MINUTES, params)

    def write_day(self, device_id: str, day: date, cfg: AnalyticsConfig, closed: bool = True) -> None:
        start, end = day_bounds(day, cfg.site.timezone)
        seconds = int((end - start).total_seconds())
        self.conn().execute(UPSERT_DAY, {"device": device_id, "day": day, "start": start, "end": end, "day_seconds": seconds,
                                         "shifts": cfg.devices[device_id].calendar == "shifts", "closed": closed})

    def sync_tariffs(self, cfg: AnalyticsConfig) -> int:
        """Odbicie taryfy z configu (D8): tabela odtwarzana w całości w jednej transakcji."""
        tariff = cfg.site.tariff
        rows = []
        for comp in tariff.components:
            for v in comp.versions:
                for zone, rate in v.rates.items():
                    rows.append((comp.key, comp.label, v.valid_from, v.valid_to, zone, tariff.zone_labels.get(zone), rate,
                                 v.provisional, v.source, cfg.fingerprint))
        with self.conn().transaction():
            self.conn().execute("DELETE FROM tariffs")
            with self.conn().cursor() as cur:
                cur.executemany("INSERT INTO tariffs (component, label, valid_from, valid_to, zone, zone_label, rate_zl_kwh, "
                                "provisional, source, config_version) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", rows)
        return len(rows)


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
