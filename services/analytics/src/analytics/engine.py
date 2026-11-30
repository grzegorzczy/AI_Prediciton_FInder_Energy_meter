"""Przebieg obliczeń (D3): okno minut na urządzenie -> wiersze minut -> upsert -> doby, których minuty się zmieniły.

Pętla co 60 s liczy minuty starsze niż 2 min z ponownym przeliczeniem ostatnich 2 h (spóźnione dane z kolejki brokera).
Pierwszy start liczy całą historię od pierwszej minuty urządzenia w energy_1m. `recompute` – jawny zakres po zmianie progów lub
stawek. Porcje: doba lokalna × urządzenie (K0-U4: przewidywalna pamięć, krótkie transakcje). Błąd jednego urządzenia nie
zatrzymuje pozostałych (W1 review k3).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from .compute import MINUTE, compute_device, day_bounds, floor_minute, grid
from .config import AnalyticsConfig

LOG = logging.getLogger("analytics.engine")

SETTLE = timedelta(minutes=2)          # minuty młodsze niż 2 min mogą jeszcze dostać próbki – liczymy je w kolejnym przebiegu
RECHECK = timedelta(hours=2)           # ponowne przeliczenie: kolejka brokera ok. 64 min (D3)
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class Stopped(Exception):
    """Przerwanie długiego przebiegu sygnałem zatrzymania (M5 review k3): porcje zapisane do tej chwili zostają."""


@dataclass
class RunStats:
    minutes: int = 0
    days: int = 0
    devices: int = 0
    skipped: int = 0
    failed: list[str] = field(default_factory=list)


_WARNED_SKIP: set[str] = set()


def local_days(start: datetime, end: datetime, cfg: AnalyticsConfig) -> list[date]:
    """Doby lokalne pokrywające [start, end)."""
    zone = cfg.site.timezone
    day, last = start.astimezone(zone).date(), (end - MINUTE).astimezone(zone).date()
    out = []
    while day <= last:
        out.append(day)
        day += timedelta(days=1)
    return out


def compute_range(store, cfg: AnalyticsConfig, start: datetime, end: datetime, devices: list[str] | None = None,
                  progress=None, data_end: datetime | None = None) -> RunStats:
    """Przelicza minuty [start, end) (obcięte do pierwszej minuty urządzenia) porcjami doba × urządzenie, potem doby.
    `progress()` po każdej porcji (health); zwraca False = przerwij (Stopped). `data_end` – koniec danych ustalonych
    (minuty do niego można czytać z zapasem w przód; domyślnie `end`)."""
    stats = RunStats()
    ids = devices or sorted(cfg.devices)
    meta = store.device_meta(ids)
    data_end = data_end or end
    for device_id in ids:
        dev = cfg.devices[device_id]
        info = meta.get(device_id)
        if info is None or not info["enabled"] or not info["poll_interval_s"]:
            if device_id not in _WARNED_SKIP:                          # M4: raz, nie co 60 s
                LOG.warning("%s: pomijam – brak w devices, wyłączone albo brak poll_interval_s w meta", device_id)
                _WARNED_SKIP.add(device_id)
            stats.skipped += 1
            continue
        _WARNED_SKIP.discard(device_id)
        first = store.first_bucket(device_id)
        if first is None:
            continue                                                   # urządzenie jeszcze bez żadnej próbki
        first = floor_minute(first)
        dev_start = max(floor_minute(start), first)
        if dev_start >= end:
            continue
        stats.devices += 1
        # ciąg biegu jałowego przecinający granicę porcji (D7): czytamy z zapasem wstecz i w przód, zapisujemy tylko porcję
        margin = MINUTE * ((dev.idle_waste_after_min or 0) + 1)
        for day in local_days(dev_start, end, cfg):
            d0, d1 = day_bounds(day, cfg.site.timezone)
            write_from, write_to = max(d0, dev_start), min(d1, end)
            read_from, read_to = max(write_from - margin, first), min(write_to + margin, data_end)
            # K3R-U1: odczyt, minuty i doba w jednej transakcji pod blokadą doba × urządzenie (pętla i recompute nie mieszają zapisów)
            with store.day_lock(device_id, day):
                inputs = store.minute_inputs(device_id, read_from, read_to)
                rows = compute_device(inputs, grid(read_from, read_to), dev, cfg.site, info["poll_interval_s"], cfg.fingerprint)
                rows = [r for r in rows if write_from <= r["bucket"] < write_to]
                store.write_minutes(rows)
                store.write_day(device_id, day, cfg, closed=d1 <= data_end)   # W2: szacunek tylko dla doby zamkniętej
            stats.minutes += len(rows)
            stats.days += 1
            if progress is not None and progress() is False:
                raise Stopped()
    return stats


def settled_end(now: datetime) -> datetime:
    return floor_minute(now - SETTLE)


def run_once(store, cfg: AnalyticsConfig, now: datetime | None = None, progress=None) -> RunStats:
    """Przebieg pętli: dla każdego urządzenia od (ostatnia policzona minuta − 2 h) albo od początku historii do teraz − 2 min.
    Wyjątek przy jednym urządzeniu: log, urządzenie w `failed`, pozostałe liczone dalej (W1)."""
    now = now or datetime.now(timezone.utc)
    end = settled_end(now)
    total = RunStats()
    for device_id in sorted(cfg.devices):
        try:
            last = store.last_computed(device_id)
            start = (last + MINUTE - RECHECK) if last is not None else EPOCH
            part = compute_range(store, cfg, start, end, [device_id], progress)
        except Stopped:
            raise
        except Exception:
            LOG.exception("%s: przebieg nieudany", device_id)
            total.failed.append(device_id)
            store.close()                                              # świeże połączenie dla kolejnego urządzenia
            continue
        total.minutes += part.minutes
        total.days += part.days
        total.devices += part.devices
        total.skipped += part.skipped
    return total
