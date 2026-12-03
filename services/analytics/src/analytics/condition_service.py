"""Ocena stanu w usłudze analytics (etap 5, E5-k4): pętla co 5 min (D8) i przebieg wsteczny (`condition-replay`, kryterium pkt 1).

Jedna ścieżka obliczeń dla obu trybów – „jakby wtedy”:
- minuty pompy porcjami po dobie lokalnej (K0-U5: przewidywalna pamięć); każda porcja czytana z zapasem wstecz (2 × rozgrzewanie
  + okno mediany + 15 min), żeby mediana krocząca i start pracy wyszły tak samo jak przy przebiegu ciągłym (W4 review k3);
- stan śledzenia (ostatnia minuta, ciąg w toku) w `condition_state`, otwarte zdarzenia w `events` – restart niczego nie dubluje
  (W5 review k3); porcja (wyniki IF, trend, zdarzenia, stan) zapisywana w jednej transakcji;
- ocena minut pompy kończy się na ostatniej minucie obecnej w `pump_1m` (W3 review k4): dane spóźnione (np. zaległa kolejka
  brokera po awarii bazy) czekają na ocenę, zamiast zostać pominięte;
- trend raz na dobę, po zamknięciu doby lokalnej (D4; tylko doby zakończone – D4 review k3), z medianami poprzednich dób
  z `trend_daily`;
- Isolation Forest uczony raz na proces (deterministycznie, model bez pliku); brak danych do nauki = zdarzenie `data`
  (K0-U4), progi i trend działają dalej; nauka ponawiana raz na dobę, dopóki modelu nie ma (D1 review k4);
- diagnostyka danych (D10): stan łącza z PLC (od pierwszej próbki – wcześniej nie było czego oceniać), błędy licznika z
  `energy_daily`, bieg jałowy z `energy_state_1m` (tylko minuty już policzone przez energię, z opóźnieniem na ustalenie flagi).
Pierwszy start bez stanu nadrabia historię od pierwszej minuty (jak energia). Minuty starsze niż godzina mają `source = replay`
(odpowiedź 7 review k0), bieżące – `live`. Przebieg wsteczny (CLI) liczy od `--from` od nowa (K2R-U1: warunki w
ConditionStore.replay_check) i zostawia stan, od którego pętla przejmuje otwarte zdarzenia (`source` zostaje `replay`).
Pętla i przebieg wsteczny wykluczają się blokadą doradczą na osobnym połączeniu; utrata blokady przerywa przebieg (W1 review k4).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from . import anomaly
from .condition import MINUTE, evaluation_minutes, required_features
from .condition_config import ConditionConfig
from .condition_store import ConditionStore
from .config import AnalyticsConfig
from .engine import Stopped
from .events import (MeterDay, Track, critical_since, model_unavailable_event, track_anomaly, track_idle_waste, track_meter,
                     track_plc, track_threshold, track_trend)
from .trend import daily_medians, fit_trend

LOG = logging.getLogger("analytics.condition")

EVERY = timedelta(minutes=5)             # D8: ocena co 5 min
SETTLE = timedelta(minutes=2)            # jak energia: minuty młodsze niż 2 min mogą jeszcze dostać próbki
LIVE_LAG = timedelta(hours=1)            # minuty starsze = nadrabianie historii (source = replay)
RETRAIN = timedelta(days=1)              # brak modelu: ponowna próba nauki raz na dobę
MINUTE_KINDS = ("vibration", "temperature", "anomaly")


@dataclass
class ConditionStats:
    minutes: int = 0
    scores: int = 0
    days: int = 0
    events: int = 0
    failed: list[str] = field(default_factory=list)


def _lookback(cfg: ConditionConfig) -> timedelta:
    return MINUTE * (2 * cfg.evaluation.warmup_skip_min + cfg.evaluation.median_window_min + 15)


def trackers(cfg: AnalyticsConfig) -> list[tuple[str, str, str]]:
    """(urządzenie, śledzenie, jednostka znacznika: minute / day) – wszystko, co liczy przebieg."""
    out = []
    for dev in sorted(cfg.condition):
        out += [(dev, "pump_minutes", "minute")] + [(dev, k, "minute") for k in MINUTE_KINDS] + [(dev, "trend", "day")]
    if cfg.plc:
        out.append((cfg.plc[0], "plc_offline", "minute"))
    for dev in sorted(cfg.devices):
        out.append((dev, "meter_errors", "day"))
        if cfg.devices[dev].idle_waste_after_min is not None:
            out.append((dev, "idle_waste", "minute"))
    return out


class ConditionRunner:
    """Stan procesu: modele IF. `run()` – jeden przebieg (pętla albo przebieg wsteczny)."""

    def __init__(self, store: ConditionStore, cfg: AnalyticsConfig):
        self.store, self.cfg = store, cfg
        # model albo brak modelu z chwilą kolejnej próby nauki (brak danych: + RETRAIN; okno nauki trwa: koniec okna)
        self.models: dict[str, tuple[anomaly.Model | anomaly.Unavailable, datetime]] = {}
        self.plc_first: datetime | None = None

    # --- przebieg -----------------------------------------------------------------------------------------------------------
    def run(self, now: datetime, progress=None, source: str | None = None) -> ConditionStats:
        """Ocena do `now − 2 min`. `source` – wymuszone pochodzenie (przebieg wsteczny: replay). Błąd jednego urządzenia nie
        zatrzymuje pozostałych; utrata blokady (Stopped) – tak."""
        end = (now - SETTLE).replace(second=0, microsecond=0)
        stats = ConditionStats()
        jobs = [(dev_id, lambda d=dev_id, c=c: self._pump(d, c, now, end, stats, progress, source))
                for dev_id, c in sorted(self.cfg.condition.items())]
        if self.cfg.plc:
            jobs.append((self.cfg.plc[0], lambda: self._plc(now, end, stats, progress, source)))
        for dev_id in sorted(self.cfg.devices):
            jobs.append((f"{dev_id}:meter", lambda d=dev_id: self._meter(d, now, end, stats, source)))
            if self.cfg.devices[dev_id].idle_waste_after_min is not None:
                jobs.append((f"{dev_id}:idle", lambda d=dev_id: self._idle(d, now, end, stats, source)))
        for name, job in jobs:
            self.store.check_lock()
            try:
                job()
            except Stopped:
                raise
            except Exception:
                LOG.exception("ocena stanu %s: przebieg nieudany", name)
                stats.failed.append(name)
                self.store.close()                                     # połączenie danych; blokada ma własne
        return stats

    def _source(self, forced: str | None, chunk_end: datetime, now: datetime) -> str:
        return forced or ("replay" if chunk_end <= now - LIVE_LAG else "live")

    def _save(self, device_id: str, kind: str, track: Track, stats: ConditionStats) -> None:
        stats.events += len(track.changed)
        self.store.save_track(device_id, kind, track, self.cfg.condition_version)

    def _step(self, progress) -> None:
        self.store.check_lock()
        if progress is not None and progress() is False:
            raise Stopped()

    # --- pompa: progi, IF, trend --------------------------------------------------------------------------------------------
    def model(self, device_id: str, c: ConditionConfig, now: datetime) -> anomaly.Model | anomaly.Unavailable:
        cached = self.models.get(device_id)
        if cached is not None and (isinstance(cached[0], anomaly.Model) or now < cached[1]):
            return cached[0]
        zone = self.cfg.site.timezone
        sk = anomaly.sklearn_version()
        version = anomaly.model_version(c, zone, sk)
        a, b = anomaly.train_window(c.anomaly, zone)
        if b > now:
            # K7-U3 (D12 [b]): okno nauki jeszcze trwa (np. po wymianie łożyska nowe `train_from`) – bez nauki do jego końca
            # (inaczej przy pokryciu ≥ 90 % model uczyłby się z niepełnego okna, przegląd k7a W1); Informacja z datami,
            # ponowna próba dokładnie po końcu okna (W2), nie po RETRAIN
            m: anomaly.Model | anomaly.Unavailable = anomaly.Unavailable(version, 0, 0, "window_open")
        else:
            rows = self.store.pump_minutes(device_id, a - _lookback(c), b)
            ev = [m for m in evaluation_minutes(rows, c) if a <= m.bucket < b]
            used = sum(1 for m in ev if m.medians is not None)
            expected = anomaly.expected_minutes(rows, used, a, b, required_features(c))
            m = anomaly.train(ev, c.anomaly, version, expected)
        track = self.store.load_track(device_id, "model_unavailable")
        track.changed = []
        with self.store.transaction():
            if isinstance(m, anomaly.Model):
                self.store.save_model(device_id, m, c, sk, self.cfg.condition_version)
                LOG.info("%s: model IF %s – %d minut nauki z %d oczekiwanych, próg %.4f", device_id, version, m.train_minutes,
                         m.expected_minutes, m.threshold)
                if track.open is not None:                             # D7 review k3: brak modelu kończy się po udanej nauce
                    ev_open = track.open
                    ev_open.closed_at, ev_open.updated_at = max(now, ev_open.opened_at), max(now, ev_open.updated_at)
                    ev_open.details["close_reason"] = "model_trained"
                    track.open = None
                    track.touch(ev_open)
            else:
                window = (c.anomaly.train_from, c.anomaly.train_to) if m.reason == "window_open" else None
                if window:
                    LOG.info("%s: okno nauki modelu IF %s – %s jeszcze trwa – ocena IF wyłączona do jego końca, progi i trend "
                             "działają", device_id, window[0], window[1] - timedelta(days=1))
                else:
                    LOG.warning("%s: brak danych do nauki modelu IF (%d z %d oczekiwanych minut) – ocena IF wyłączona, progi i "
                                "trend działają", device_id, m.train_minutes, m.expected_minutes)
                now_key = (m.reason, window[0].isoformat() if window else None)
                old_key = (track.open.details.get("reason", "coverage"), track.open.details.get("train_from")) if track.open else None
                if track.open is not None and old_key != now_key:
                    # przyczyna się zmieniła (np. okno nauki minęło, a minut za mało) albo nowe okno nauki (kolejna wymiana,
                    # przegląd k7a C3) – stare zdarzenie zamknięte, nowe z nową treścią
                    ev_old = track.open
                    ev_old.closed_at, ev_old.updated_at = max(now, ev_old.opened_at), max(now, ev_old.updated_at)
                    ev_old.details["close_reason"] = "reason_changed"
                    track.open = None
                    track.touch(ev_old)
                if track.open is None:                                # jedno zdarzenie na brak modelu, nie przy każdym starcie
                    e = model_unavailable_event(device_id, now, m.train_minutes, m.expected_minutes,
                                                c.anomaly.min_train_coverage, version, "live", window)
                    e.details.setdefault("transitions", [])
                    track.open = e
                    track.touch(e)
            self.store.save_track(device_id, "model_unavailable", track, self.cfg.condition_version)
        retry = b + MINUTE if isinstance(m, anomaly.Unavailable) and m.reason == "window_open" else now + RETRAIN
        self.models[device_id] = (m, retry)
        return m

    def _pump(self, device_id: str, c: ConditionConfig, now: datetime, end: datetime, stats: ConditionStats, progress,
              forced: str | None) -> None:
        zone = self.cfg.site.timezone
        last = self.store.load_state_last(device_id, "pump_minutes")
        if last is None:
            first = self.store.first_pump_bucket(device_id)           # D4 review k4: tylko bez stanu
            if first is None:
                return
            begin = first
        else:
            begin = last + MINUTE
        newest = self.store.last_pump_bucket(device_id, begin)        # W3 review k4: nie dalej niż dane obecne w bazie
        if newest is None:
            return
        end = min(end, newest + MINUTE)
        begin = begin.astimezone(timezone.utc)
        if begin >= end:
            return
        model = self.model(device_id, c, now)
        tracks = {k: self.store.load_track(device_id, k) for k in MINUTE_KINDS + ("trend",)}
        cut = (now - LIVE_LAG).replace(second=0, microsecond=0)        # granica replay / live w porcji (pochodzenie minut)
        lo = begin
        while lo < end:
            self._step(None)
            day = lo.astimezone(zone).date()
            d0, d1 = ConditionStore.day_start(day, zone), ConditionStore.next_day_start(day, zone)
            hi = min(d1, end)
            if forced is None and lo < cut < hi:
                hi = cut
            src = self._source(forced, hi, now)
            rows = self.store.pump_minutes(device_id, lo - _lookback(c), hi)
            new = [m for m in evaluation_minutes(rows, c) if m.bucket >= lo]
            with self.store.transaction():
                for kind in ("vibration", "temperature"):
                    track_threshold(tracks[kind], new, kind, c, src)
                    self._save(device_id, kind, tracks[kind], stats)
                if isinstance(model, anomaly.Model):
                    scores = anomaly.score(model, new)
                    self.store.write_scores(device_id, model, scores, src)
                    stats.scores += len(scores)
                    track_anomaly(tracks["anomaly"], scores, device_id, c, model.threshold, model.version, src)
                    self._save(device_id, "anomaly", tracks["anomaly"], stats)
                if hi == d1:                                          # doba zamknięta: trend
                    self._trend(device_id, c, day, d0, d1, tracks, src, stats)
                self.store.save_state(device_id, "pump_minutes", hi - MINUTE)
            stats.minutes += int((hi - lo) / MINUTE)
            self._step(progress)
            lo = hi

    def _trend(self, device_id: str, c: ConditionConfig, day: date, d0: datetime, d1: datetime, tracks: dict, src: str,
               stats: ConditionStats) -> None:
        t = tracks["trend"]
        if t.last is not None and day <= t.last:
            return
        zone = self.cfg.site.timezone
        rows = self.store.pump_minutes(device_id, d0 - _lookback(c), d1)
        today = daily_medians([m for m in evaluation_minutes(rows, c) if m.bucket >= d0], zone).get(day)
        days = self.store.trend_medians(device_id, day - timedelta(days=4 * c.trend.window_days), day - timedelta(days=1))
        if today is not None:
            days[day] = today
        # `trend_from` tylko dla dób nowego łożyska: przebieg wsteczny dób sprzed wymiany liczy je jak wtedy (przegląd k7a C1)
        since = c.trend_from if c.trend_from is not None and day >= c.trend_from else None
        result = fit_trend(days, day, c.vibration.crit, c.trend, since)
        self.store.write_trend(device_id, result, src, self.cfg.condition_version)
        track_trend(t, [(result, d1)], c, critical_since(tracks["vibration"]), src)
        self._save(device_id, "trend", t, stats)
        stats.days += 1

    # --- diagnostyka danych (D10) -------------------------------------------------------------------------------------------
    def _plc(self, now: datetime, end: datetime, stats: ConditionStats, progress, forced) -> None:
        """Brak wierszy liczony w czasie rzeczywistym (K1R-U3 `no_rows`): jeśli ingest albo baza stały, a zaległe dane przyszły
        później, zdarzenie zostaje jako zapis „brak danych w bazie w tym czasie” (znane ograniczenie, raport k4)."""
        plc, metric = self.cfg.plc
        if self.plc_first is None:                                    # pierwsza próbka stanu łącza – raz na proces
            first = self.store.first_metric_time(plc, metric)
            if first is None:
                return
            self.plc_first = first.astimezone(timezone.utc).replace(second=0, microsecond=0)
        track = self.store.load_track(plc, "plc_offline")
        # także po przebiegu wstecznym od daty sprzed pierwszej próbki: wcześniej nie było czego oceniać (nie „brak danych”)
        begin = self.plc_first if track.last is None else max(self.plc_first, track.last + MINUTE)
        zone = self.cfg.site.timezone
        while begin < end:
            self._step(None)
            hi = min(ConditionStore.next_day_start(begin.astimezone(zone).date(), zone), end)
            with self.store.transaction():
                track_plc(track, self.store.link_minutes(plc, metric, begin, hi), plc, self.cfg.site.data_diagnostics,
                          self._source(forced, hi, now))
                self._save(plc, "plc_offline", track, stats)
            begin = hi
            self._step(progress)

    def _meter(self, device_id: str, now: datetime, end: datetime, stats: ConditionStats, forced) -> None:
        zone = self.cfg.site.timezone
        track = self.store.load_track(device_id, "meter_errors")
        if track.last is None:
            since = self.store.first_energy_day(device_id)
            if since is None:
                return
        else:
            since = track.last + timedelta(days=1)
        days = []
        for d, err, secs in self.store.meter_days(device_id, since, end.astimezone(zone).date()):
            d0, d1 = ConditionStore.day_start(d, zone), ConditionStore.next_day_start(d, zone)
            days.append(MeterDay(d, err, float(secs), d0, min(d1, end), d1 <= end))
        if not days:
            return
        with self.store.transaction():
            track_meter(track, days, device_id, self.cfg.site.data_diagnostics, self._source(forced, days[-1].observed_at, now))
            self._save(device_id, "meter_errors", track, stats)

    def _idle(self, device_id: str, now: datetime, end: datetime, stats: ConditionStats, forced) -> None:
        # flaga idle_waste minuty ustala się, gdy ciąg przekroczy idle_waste_after_min albo się skończy – czytamy z opóźnieniem,
        # i tylko minuty już policzone przez energię (W3 review k4: awaria energii nie „przetwarza” minut bez wierszy)
        lag = MINUTE * (self.cfg.devices[device_id].idle_waste_after_min + 5)
        computed = self.store.last_state_bucket(device_id)
        if computed is None:
            return
        stop = min(end - lag, computed + MINUTE - lag)
        track = self.store.load_track(device_id, "idle_waste")
        if track.last is None:
            first = self.store.first_state_bucket(device_id)
            if first is None:
                return
            begin = first.astimezone(timezone.utc)
        else:
            begin = track.last + MINUTE
        zone = self.cfg.site.timezone
        while begin < stop:
            self._step(None)
            hi = min(ConditionStore.next_day_start(begin.astimezone(zone).date(), zone), stop)
            with self.store.transaction():
                track_idle_waste(track, self.store.idle_minutes(device_id, begin, hi), device_id,
                                 self.cfg.site.data_diagnostics, self._source(forced, hi, now))
                if track.last is None or track.last < hi - MINUTE:
                    track.last = hi - MINUTE                          # minuty bez danych w siatce – przetworzone
                self._save(device_id, "idle_waste", track, stats)
            begin = hi


def replay(store: ConditionStore, cfg: AnalyticsConfig, start: datetime, now: datetime, overwrite_live: bool,
           progress=None) -> tuple[dict, ConditionStats]:
    """`condition-replay --from`: pod blokadą (pętla w tym czasie pomija ocenę) – sprawdzenie K2R-U1, usunięcie zakresu
    i ustawienie znaczników wszystkich śledzeń na chwilę przed `start` (B1 review k4: przerwany przebieg nie każe pętli liczyć
    historii od początku), potem przeliczenie od `start` do teraz z `source = replay`."""
    if not store.try_lock():
        raise RuntimeError("ocena stanu jest w toku (pętla albo inny przebieg wsteczny) – spróbuj za chwilę")
    try:
        local_from = start.astimezone(cfg.site.timezone).date()
        with store.transaction():
            counts = store.replay_check(start, local_from, overwrite_live)
            store.replay_delete(start, local_from)
            known = store.existing_devices([d for d, _, _ in trackers(cfg)])    # stan tylko dla urządzeń w `devices` (FK)
            for device_id, tracker, unit in trackers(cfg):
                if device_id not in known:
                    continue
                store.save_state(device_id, tracker, (start - MINUTE) if unit == "minute" else local_from - timedelta(days=1))
        if counts.get("live"):
            LOG.warning("przebieg wsteczny nadpisuje %d wierszy policzonych na żywo (--overwrite-live)", counts["live"])
        LOG.info("przebieg wsteczny od %s: usunięto %s", start, {k: v for k, v in counts.items() if k != "live"})
        stats = ConditionRunner(store, cfg).run(now, progress, source="replay")
        return counts, stats
    finally:
        store.unlock()


def loop_pass(runner: ConditionRunner, now: datetime, progress=None) -> ConditionStats | None:
    """Przebieg pętli: pomija ocenę, gdy trwa przebieg wsteczny (blokada zajęta)."""
    if not runner.store.try_lock():
        LOG.info("ocena stanu pominięta – trwa przebieg wsteczny")
        return None
    try:
        return runner.run(now, progress)
    finally:
        runner.store.unlock()


__all__ = ["ConditionRunner", "ConditionStats", "EVERY", "loop_pass", "replay", "trackers"]
