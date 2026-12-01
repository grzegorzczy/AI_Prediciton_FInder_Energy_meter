"""Dostęp do bazy dla oceny stanu (etap 5, E5-k4): odczyt pump_1m_calc, link_status PLC, energy_daily, energy_state_1m; zapis
anomaly_models, anomaly_scores, trend_daily, events, condition_state (migracja 019, konto app_analytics).

`pump_1m` jest agregatem ciągłym z `materialized_only = false` – usługa go nie odświeża (czyta dane w czasie rzeczywistym przez
widok), więc nie ściga się z zadaniami TimescaleDB (K2R-U3).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import psycopg
from psycopg.types.json import Jsonb

from .anomaly import Model, Score, Unavailable
from .condition import PumpMinute
from .condition_config import FEATURES
from .events import Event, Track
from .engine import Stopped
from .store import Store, StoreUnavailable
from .trend import DayMedian, TrendResult

LOCK_KEY = 5_000_005                     # blokada doradcza: pętla oceny stanu i condition-replay nie pracują naraz
# zdarzenie w zakresie przebiegu wstecznego (W2 review k4): dobowe (trend, błędy licznika) po dobie, z której policzono otwarcie
# (otwarte o 00:00 następnej doby), pozostałe po chwili otwarcia; `model_unavailable` – stan procesu, poza przebiegiem
IN_RANGE = ("(CASE WHEN kind IN ('trend', 'meter_errors') THEN (details ->> 'opened_day')::date >= %(day)s "
            "ELSE opened_at >= %(start)s END)")
TREND_COLUMNS = ("local_day", "device_id", "metric", "target", "day_median", "eval_minutes", "window_from", "window_days",
                 "slope_per_day", "r2", "fitted", "days_to_target", "days_lower", "days_upper", "interval_floor_applied",
                 "interval_clamped", "status", "reason", "source", "config_version")
REPLAY_TABLES = ("anomaly_scores", "trend_daily", "events")


class ReplayRefused(Exception):
    """K2R-U1: przebieg wsteczny odmawia (wiersze `live` bez --overwrite-live, potwierdzone zdarzenia, zdarzenie na granicy)."""


def _iso(x) -> str | None:
    return None if x is None else x.isoformat()


def _parse(text: str | None):
    if text is None:
        return None
    return date.fromisoformat(text) if len(text) == 10 else datetime.fromisoformat(text)


class ConditionStore(Store):
    """Dwa połączenia: dane (ponawiane po błędzie) i blokada (W1 review k4 – blokada sesji znika z połączeniem, więc trzyma ją
    osobne połączenie, którego kod nie zamyka po błędzie zapytania; jego utrata przerywa przebieg)."""

    def __init__(self, conninfo: dict):
        super().__init__(conninfo)
        self._lock = None

    # --- blokada ------------------------------------------------------------------------------------------------------------
    def try_lock(self) -> bool:
        """Blokada sesji (nie transakcji): przebieg wsteczny trzyma ją przez cały przebieg, pętla pomija ocenę, gdy zajęta."""
        self.unlock()
        try:
            self._lock = psycopg.connect(**self._conninfo, autocommit=True, connect_timeout=5,
                                         application_name="aip-analytics-lock")
        except psycopg.Error as exc:
            raise StoreUnavailable(str(exc).strip().splitlines()[-1] if str(exc).strip() else type(exc).__name__) from None
        if self._lock.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]:
            return True
        self.unlock()
        return False

    def check_lock(self) -> None:
        """Przed każdą porcją: blokada musi żyć (gdy przebieg ją trzyma). Zerwane połączenie = przerwanie (Stopped)."""
        if self._lock is None:
            return
        try:
            self._lock.execute("SELECT 1")
        except Exception:
            raise Stopped("utracona blokada oceny stanu (połączenie zerwane) – przerwanie przebiegu") from None

    def unlock(self) -> None:
        if self._lock is not None:
            try:
                self._lock.close()                                 # zamknięcie połączenia zwalnia blokadę sesji
            except Exception:
                pass
            self._lock = None

    @contextmanager
    def transaction(self):
        with self.conn().transaction():
            yield

    # --- odczyt danych ------------------------------------------------------------------------------------------------------
    def first_pump_bucket(self, device_id: str) -> datetime | None:
        return self.conn().execute("SELECT min(bucket) FROM pump_1m WHERE device_id = %s", (device_id,)).fetchone()[0]

    def existing_devices(self, device_ids: list[str]) -> set[str]:
        return {r[0] for r in self.conn().execute("SELECT device_id FROM devices WHERE device_id = ANY(%s)",
                                                  (list(set(device_ids)),)).fetchall()}

    def last_pump_bucket(self, device_id: str, since: datetime) -> datetime | None:
        """Ostatnia minuta obecna w pump_1m od `since` (W3 review k4: ocena nie wyprzedza danych)."""
        row = self.conn().execute("SELECT max(bucket) FROM pump_1m WHERE device_id = %s AND bucket >= %s",
                                  (device_id, since)).fetchone()
        return None if row[0] is None else row[0].astimezone(timezone.utc)

    def last_state_bucket(self, device_id: str) -> datetime | None:
        row = self.conn().execute("SELECT max(bucket) FROM energy_state_1m WHERE device_id = %s", (device_id,)).fetchone()
        return None if row[0] is None else row[0].astimezone(timezone.utc)

    def pump_minutes(self, device_id: str, start: datetime, end: datetime) -> list[PumpMinute]:
        cols = ", ".join(FEATURES.values())
        rows = self.conn().execute(
            f"SELECT bucket, speed_n, run_n, {cols} FROM pump_1m_calc WHERE device_id = %s AND bucket >= %s AND bucket < %s "
            "ORDER BY bucket", (device_id, start, end)).fetchall()
        names = list(FEATURES)
        return [PumpMinute(r[0].astimezone(timezone.utc), int(r[1] or 0), int(r[2] or 0),
                           {n: (None if v is None else float(v)) for n, v in zip(names, r[3:])}) for r in rows]

    def first_metric_time(self, device_id: str, metric: str) -> datetime | None:
        return self.conn().execute("SELECT min(time) FROM measurements WHERE device_id = %s AND metric = %s",
                                   (device_id, metric)).fetchone()[0]

    def link_minutes(self, device_id: str, metric: str, start: datetime, end: datetime) -> list[tuple[datetime, str]]:
        """Pełna siatka minut [start, end): ok (jest próbka stanu łącza = 0), link_status (są próbki, żadna = 0), no_rows."""
        rows = self.conn().execute(
            "SELECT g, CASE WHEN m.n IS NULL THEN 'no_rows' WHEN m.ok > 0 THEN 'ok' ELSE 'link_status' END "
            "FROM generate_series(%(s)s::timestamptz, %(e)s::timestamptz - interval '1 minute', interval '1 minute') g "
            "LEFT JOIN (SELECT time_bucket('1 minute', time) b, count(*) n, count(*) FILTER (WHERE value = 0) ok "
            "           FROM measurements WHERE device_id = %(d)s AND metric = %(m)s AND time >= %(s)s AND time < %(e)s "
            "           GROUP BY 1) m ON m.b = g ORDER BY g", {"s": start, "e": end, "d": device_id, "m": metric}).fetchall()
        return [(b.astimezone(timezone.utc), s) for b, s in rows]

    def meter_days(self, device_id: str, first: date, last: date) -> list[tuple[date, float, int]]:
        """(doba, sekundy błędu licznika, długość doby [s]) z energy_daily; mianownik = pełna doba (K3R-U1)."""
        return [(d, float(e or 0.0), int(s)) for d, e, s in self.conn().execute(
            "SELECT local_day, meter_error_s, day_seconds FROM energy_daily WHERE device_id = %s AND local_day BETWEEN %s AND %s "
            "ORDER BY local_day", (device_id, first, last)).fetchall()]

    def first_energy_day(self, device_id: str) -> date | None:
        return self.conn().execute("SELECT min(local_day) FROM energy_daily WHERE device_id = %s", (device_id,)).fetchone()[0]

    def first_state_bucket(self, device_id: str) -> datetime | None:
        return self.conn().execute("SELECT min(bucket) FROM energy_state_1m WHERE device_id = %s", (device_id,)).fetchone()[0]

    def idle_minutes(self, device_id: str, start: datetime, end: datetime) -> list[tuple[datetime, bool | None]]:
        """Flaga straty biegu jałowego na minutę; minuta `no_data` = None (brak danych nie przerywa i nie wydłuża ciągu)."""
        rows = self.conn().execute(
            "SELECT bucket, CASE WHEN state = 'no_data' THEN NULL ELSE idle_waste END FROM energy_state_1m "
            "WHERE device_id = %s AND bucket >= %s AND bucket < %s ORDER BY bucket", (device_id, start, end)).fetchall()
        return [(b.astimezone(timezone.utc), w) for b, w in rows]

    def trend_medians(self, device_id: str, first: date, last: date) -> dict[date, DayMedian]:
        rows = self.conn().execute(
            "SELECT local_day, day_median, eval_minutes FROM trend_daily WHERE device_id = %s AND metric = 'vibration' "
            "AND local_day BETWEEN %s AND %s AND day_median IS NOT NULL", (device_id, first, last)).fetchall()
        return {d: DayMedian(d, float(m), int(n)) for d, m, n in rows}

    # --- model --------------------------------------------------------------------------------------------------------------
    def save_model(self, device_id: str, m: Model, cfg, sk_version: str, config_version: str) -> None:
        a = cfg.anomaly
        self.conn().execute(
            "INSERT INTO anomaly_models (model_version, device_id, train_from, train_to, train_minutes, expected_minutes, "
            "features, quantile, threshold, n_estimators, random_state, sklearn_version, config_version) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (m.version, device_id, a.train_from, a.train_to, m.train_minutes, m.expected_minutes, list(m.features), a.quantile,
             m.threshold, a.n_estimators, a.random_state, sk_version, config_version))

    def write_scores(self, device_id: str, model: Model, scores: list[Score], source: str) -> None:
        if not scores:
            return
        with self.conn().cursor() as cur:
            cur.executemany(
                "INSERT INTO anomaly_scores (bucket, device_id, model_version, score, threshold, is_outside, features, source) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (device_id, bucket) DO UPDATE SET "
                "model_version = EXCLUDED.model_version, score = EXCLUDED.score, threshold = EXCLUDED.threshold, "
                "is_outside = EXCLUDED.is_outside, features = EXCLUDED.features, source = EXCLUDED.source, computed_at = now()",
                [(s.bucket, device_id, model.version, s.score, model.threshold, s.is_outside, Jsonb(s.features), source)
                 for s in scores])

    def write_trend(self, device_id: str, r: TrendResult, source: str, config_version: str) -> None:
        row = {**{k: getattr(r, k) for k in TREND_COLUMNS if hasattr(r, k)}, "device_id": device_id, "metric": "vibration",
               "source": source, "config_version": config_version}
        cols = ", ".join(TREND_COLUMNS)
        vals = ", ".join(f"%({c})s" for c in TREND_COLUMNS)
        upd = ", ".join(f"{c} = EXCLUDED.{c}" for c in TREND_COLUMNS if c not in ("local_day", "device_id", "metric"))
        self.conn().execute(f"INSERT INTO trend_daily ({cols}) VALUES ({vals}) ON CONFLICT (device_id, metric, local_day) "
                            f"DO UPDATE SET {upd}, computed_at = now()", row)

    # --- zdarzenia i stan ---------------------------------------------------------------------------------------------------
    def load_track(self, device_id: str, kind: str) -> Track:
        """Track po restarcie: otwarte zdarzenie z `events` + stan z `condition_state` (W5 review k3)."""
        ev = None
        row = self.conn().execute(
            "SELECT id, severity, opened_at, updated_at, message, value_worst, threshold, unit, details, source FROM events "
            "WHERE device_id = %s AND kind = %s AND closed_at IS NULL", (device_id, kind)).fetchone()
        if row:
            ev = Event(device_id, kind, row[1], row[2], row[3], row[4], row[5], row[6], row[7], dict(row[8]), None, row[9], row[0])
        st = self.conn().execute("SELECT last, streak, streak_since, note FROM condition_state WHERE device_id = %s AND tracker = %s",
                                 (device_id, kind)).fetchone()
        if st is None:
            return Track.restore(ev)
        return Track(open=ev, streak=st[1], streak_since=_parse(st[2]), last=_parse(st[0]), note=st[3])

    def save_track(self, device_id: str, kind: str, track: Track, config_version: str) -> None:
        for ev in sorted(track.changed, key=lambda e: e.closed_at is None):        # zamknięte przed nowym (indeks „jedno otwarte”)
            self.save_event(ev, config_version)
        self.save_state(device_id, kind, track.last, track.streak, track.streak_since, track.note)
        track.changed = []

    def save_state(self, device_id: str, tracker: str, last, streak: int = 0, since=None, note=None) -> None:
        self.conn().execute(
            "INSERT INTO condition_state (device_id, tracker, last, streak, streak_since, note) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (device_id, tracker) DO UPDATE SET last = EXCLUDED.last, streak = EXCLUDED.streak, "
            "streak_since = EXCLUDED.streak_since, note = EXCLUDED.note, updated_at = now()",
            (device_id, tracker, _iso(last), streak, _iso(since), note))

    def load_state_last(self, device_id: str, tracker: str):
        row = self.conn().execute("SELECT last FROM condition_state WHERE device_id = %s AND tracker = %s",
                                  (device_id, tracker)).fetchone()
        return _parse(row[0]) if row else None

    def save_event(self, ev: Event, config_version: str) -> None:
        params = (ev.severity, ev.opened_at, ev.updated_at, ev.closed_at, ev.value_worst, ev.threshold, ev.unit, ev.message,
                  Jsonb(ev.details), config_version)
        if ev.id is None:
            ev.id = self.conn().execute(
                "INSERT INTO events (severity, opened_at, updated_at, closed_at, value_worst, threshold, unit, message, details, "
                "config_version, device_id, category, kind, source) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "RETURNING id", params + (ev.device_id, ev.category, ev.kind, ev.source)).fetchone()[0]
        else:
            self.conn().execute(
                "UPDATE events SET severity = %s, opened_at = %s, updated_at = %s, closed_at = %s, value_worst = %s, threshold = %s, "
                "unit = %s, message = %s, details = %s, config_version = %s WHERE id = %s", params + (ev.id,))

    # --- przebieg wsteczny (K2R-U1) -----------------------------------------------------------------------------------------
    def replay_check(self, start: datetime, local_from: date, overwrite_live: bool) -> dict[str, int]:
        """Liczba wierszy do usunięcia na tabelę; odmowa: potwierdzone zdarzenie w zakresie (zawsze), zdarzenie przecinające
        początek zakresu (zawsze – historia sprzed zakresu zostaje nietknięta), wiersze `live` bez --overwrite-live."""
        acked = self.conn().execute("SELECT count(*) FROM events WHERE acknowledged_at IS NOT NULL AND "
                                    "(opened_at >= %s OR closed_at IS NULL OR closed_at >= %s)", (start, start)).fetchone()[0]
        if acked:
            raise ReplayRefused(f"w zakresie są potwierdzone zdarzenia ({acked}) – przebieg wsteczny ich nie usuwa")
        p = {"start": start, "day": local_from}
        cross = self.conn().execute(f"SELECT id, kind, opened_at FROM events WHERE kind <> 'model_unavailable' AND NOT {IN_RANGE} "
                                    "AND (closed_at IS NULL OR closed_at >= %(start)s) ORDER BY opened_at", p).fetchall()
        if cross:
            i, k, t = cross[0]
            raise ReplayRefused(f"zdarzenie {i} ({k}) otwarte {t:%Y-%m-%d %H:%M} trwa w chwili --from – wybierz --from nie później "
                                f"niż {t:%Y-%m-%d} (albo wcześniej)")
        counts, live = {}, 0
        for table, where in (("anomaly_scores", "bucket >= %(start)s"), ("trend_daily", "local_day >= %(day)s"),
                             ("events", f"kind <> 'model_unavailable' AND {IN_RANGE}")):
            n, nl = self.conn().execute(f"SELECT count(*), count(*) FILTER (WHERE source = 'live') FROM {table} WHERE {where}",
                                        p).fetchone()
            counts[table], live = n, live + nl
        counts["live"] = live
        if live and not overwrite_live:
            raise ReplayRefused(f"w zakresie jest {live} wierszy policzonych na żywo – nadpisanie tylko z --overwrite-live")
        return counts

    def replay_delete(self, start: datetime, local_from: date) -> None:
        self.conn().execute("DELETE FROM anomaly_scores WHERE bucket >= %s", (start,))
        self.conn().execute("DELETE FROM trend_daily WHERE local_day >= %s", (local_from,))
        self.conn().execute(f"DELETE FROM events WHERE kind <> 'model_unavailable' AND {IN_RANGE}",
                            {"start": start, "day": local_from})
        # stanu nie kasujemy (B1 review k4): replay() ustawia znaczniki wszystkich śledzeń na chwilę przed zakresem w tej samej
        # transakcji – przerwany przebieg zostawia pętli punkt startu, nie „od początku historii”
        self.conn().execute("UPDATE condition_state SET streak = 0, streak_since = NULL, note = NULL")

    def condition_watermarks(self) -> dict[tuple[str, str], object]:
        return {(d, t): _parse(l) for d, t, l in self.conn().execute("SELECT device_id, tracker, last FROM condition_state")}

    @staticmethod
    def day_start(day: date, zone) -> datetime:
        return datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(timezone.utc)

    @staticmethod
    def next_day_start(day: date, zone) -> datetime:
        return ConditionStore.day_start(day + timedelta(days=1), zone)


__all__ = ["ConditionStore", "ReplayRefused", "Unavailable"]
